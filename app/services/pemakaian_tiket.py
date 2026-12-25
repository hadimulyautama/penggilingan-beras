"""Tiket timbang mana yang sedang dipakai catatan PadiFlow, dan untuk apa.

Satu-satunya jawaban di repo ini atas "tiket ini masih dipakai?". Dibaca dari
catatannya sendiri, bukan dari daftar klaim: klaim hanyalah cara
menyampaikannya ke TeraFlow, dan bisa tertinggal.

`dipegang`  = tautannya ada, tetapi barangnya belum bergerak (pengajuan retur,
              perjalanan PK yang belum ditimbang).
`tercatat`  = catatannya jadi.
Catatan yang dibatalkan tidak memakai tiket lagi, jadi tidak muncul.
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# Tiap potongan: tid, pemakai, keadaan, acuan, rincian, pelaku.
# `{T}` diganti penyaring satu tiket; kosong berarti semuanya.
_POTONGAN = ("""
    SELECT b.timbangan_transaksi_id, 'penerimaan', 'tercatat', b.kode_batch, NULL::jsonb, b.input_by
      FROM purchase_batches b WHERE b.timbangan_transaksi_id {T} AND b.dibatalkan_pada IS NULL""", """
    SELECT b.timbangan_transaksi_id, CASE WHEN b.status_batch = 'ditolak' THEN 'penolakan' ELSE 'penerimaan' END,
           'tercatat', b.kode_batch, NULL::jsonb, b.input_by
      FROM pk_purchase_batches b WHERE b.timbangan_transaksi_id {T} AND b.dibatalkan_pada IS NULL""", """
    SELECT o.timbangan_transaksi_id, 'pengiriman', 'tercatat', o.kode, NULL::jsonb, o.input_by
      FROM outgoing_records o WHERE o.timbangan_transaksi_id {T} AND o.kiriman_id IS NULL AND o.status <> 'batal'""",
# Kiriman bersama: beberapa penerima, satu truk, satu tiket, satu pemakaian.
"""
    SELECT k.timbangan_transaksi_id, 'pengiriman', 'tercatat', min(o.kode),
           jsonb_build_object('bersama', true, 'penerima', count(DISTINCT o.pelanggan_id), 'barang', count(i.id)),
           min(o.input_by)
      FROM kiriman_keluar k JOIN outgoing_records o ON o.kiriman_id = k.id AND o.status <> 'batal'
      LEFT JOIN outgoing_items i ON i.outgoing_record_id = o.id
     WHERE k.timbangan_transaksi_id {T} GROUP BY k.id, k.timbangan_transaksi_id""", """
    SELECT s.tiket_id, 'pengiriman', 'tercatat', coalesce(o.kode, 'siklus muat'), NULL::jsonb, s.dibuat_oleh
      FROM pengiriman_siklus_timbang s LEFT JOIN outgoing_records o ON o.id = s.perintah_id
     WHERE s.tiket_id {T}""", """
    SELECT c.timbangan_transaksi_id, 'retur_pelanggan', 'tercatat', c.kode, NULL::jsonb, c.input_by
      FROM customer_returns c WHERE c.timbangan_transaksi_id {T}""",
# `curah`: seluruh muatannya kg, jadi pos timbang tidak meminta jumlah karung.
# `sidik` membuat formulir timbang yang terbuka tahu bila muatannya berubah.
"""
    SELECT r.timbangan_transaksi_id, 'retur_pelanggan', 'dipegang', 'Pengajuan retur #' || r.id,
           jsonb_build_object('pelanggan_id', o.pelanggan_id, 'sidik', md5(r.muatan::text),
             'curah', o.status = 'selesai' AND jsonb_array_length(m.isi) > 0 AND NOT EXISTS (
               SELECT 1 FROM jsonb_array_elements(m.isi) b
                WHERE coalesce(b->>'jumlah_karung', '') <> '0' OR coalesce((b->>'berat_kg')::numeric, 0) <= 0
                   OR coalesce((b->>'tara_per_karung_kg')::numeric, 0) <> 0
                   OR coalesce(b->>'item_type', '') NOT IN ('byproduct_curah', 'fg_curah', 'finished_goods')
                   OR (b->>'item_type' <> 'byproduct_curah' AND coalesce(b->>'bentuk_stok', '') <> 'curah'))),
           r.input_by
      FROM retur_rincian r LEFT JOIN outgoing_records o ON o.id = r.outgoing_record_id
     CROSS JOIN LATERAL (SELECT CASE WHEN jsonb_typeof(r.muatan::jsonb) = 'array' THEN r.muatan::jsonb
                                     ELSE '[]'::jsonb END AS isi) m
     WHERE r.timbangan_transaksi_id {T} AND r.customer_return_id IS NULL
       AND r.status_pemeriksaan IS DISTINCT FROM 'dibatalkan'""", """
    SELECT r.timbangan_transaksi_id, 'retur_supplier',
           CASE r.status WHEN 'selesai_gudang' THEN 'tercatat' ELSE 'dipegang' END, r.kode,
           jsonb_build_object('supplier_id', r.supplier_id, 'curah', coalesce(
             (SELECT bool_and(i.satuan = 'kg' AND i.jumlah > 0 AND i.bobot_kg > 0)
                FROM retur_supplier_items i WHERE i.retur_supplier_id = r.id), false)),
           coalesce(r.tiket_dihubungkan_oleh, r.input_by)
      FROM retur_supplier r WHERE r.timbangan_transaksi_id {T} AND r.status <> 'dibatalkan'""", """
    SELECT t.id, 'transfer_pk', CASE p.status WHEN 'selesai' THEN 'tercatat' ELSE 'dipegang' END,
           'Perjalanan PK #' || p.id, NULL::jsonb, p.dibuat_oleh
      FROM timbangan_transaksi t JOIN pengiriman_pk p ON p.id = t.pengiriman_pk_id
     WHERE t.id {T} AND p.status <> 'dibatalkan'""")

_STOK = {"finished_goods_stock": "stok beras", "byproduct_stock": "stok hasil samping",
         "beras_ke_silo": "pemindahan beras ke silo"}
_PRODUK = """
    SELECT x.source_id, 'penerimaan', 'tercatat', '{label} #' || min(x.id), jsonb_build_object('produk', true),
           min(x.input_by)
      FROM {tabel} x WHERE x.source_type = 'timbangan' AND x.source_id {T} GROUP BY x.source_id"""

#: Bukti terakhir untuk produk yang baris stoknya sudah habis atau masuk silo.
#: Menyisir jejak audit, jadi untuk semua tiket dijalankan jarang.
_ARSIP = """
    SELECT t.id, 'penerimaan', 'tercatat', 'arsip penerimaan produk', jsonb_build_object('produk', true),
           min(a.changed_by)
      FROM activity_logs a JOIN timbangan_transaksi t ON a.old_value = CAST(t.id AS text)
     WHERE a.aksi = 'produk_timbang_masuk' AND a.field_name = 'timbangan_transaksi_id' AND t.id {T} GROUP BY t.id
    UNION ALL
    SELECT t.id, 'penerimaan', 'tercatat', 'arsip penerimaan produk', jsonb_build_object('produk', true),
           min(a.changed_by)
      FROM activity_logs a JOIN timbangan_transaksi t ON split_part(a.new_value, ' · ', 1) = t.kode
     WHERE a.table_name IN ('finished_goods_stock', 'byproduct_stock') AND a.action = 'INSERT' AND t.id {T}
     GROUP BY t.id"""


def susun(*, satu: bool = False, arsip: bool = False) -> str:
    """CTE `pakai`: paling banyak satu baris per tiket, yang `tercatat` lebih dulu."""
    bagian = [*_POTONGAN, *(_PRODUK.replace("{tabel}", t).replace("{label}", n) for t, n in _STOK.items())]
    if satu or arsip:
        bagian.append(_ARSIP)
    saring = "= :tid" if satu else "IS NOT NULL"
    return ("WITH semua(tid, pemakai, keadaan, acuan, rincian, pelaku_id, urut) AS ("
            + " UNION ALL ".join(f"SELECT x.*, {n} FROM ({b.replace('{T}', saring)}) x" for n, b in enumerate(bagian))
            + """), pakai AS (
        SELECT DISTINCT ON (s.tid) s.tid, s.pemakai, s.keadaan, left(coalesce(s.acuan, 'tanpa kode'), 64) AS acuan,
               s.rincian, s.pelaku_id, md5(concat_ws('|', s.pemakai, s.keadaan, s.acuan, s.rincian::text)) AS sidik
          FROM semua s JOIN timbangan_transaksi t ON t.id = s.tid
         ORDER BY s.tid, s.keadaan DESC, s.urut, s.acuan)""")


_SATU = text(susun(satu=True) + " SELECT p.*, u.nama AS pelaku FROM pakai p LEFT JOIN users u ON u.id = p.pelaku_id")


async def baca(db: AsyncSession, tid: int):
    """Pemakaian satu tiket, atau None bila bebas."""
    return (await db.execute(_SATU, {"tid": tid})).first()
