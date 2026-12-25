"""Penerimaan tanpa tiket sebagai baris daftar Diterima. Hanya membaca.

Identitasnya PERISTIWA. Di daftar ia berdampingan dengan tiket, jadi nomornya
dipakai NEGATIF (`id = -peristiwa_id`): nomor peristiwa dan nomor tiket berasal
dari dua urutan berbeda dan bisa sama.

Batch WARISAN tanpa tiket dan tanpa peristiwa tidak ikut: asalnya tidak
diketahui, jadi tidak boleh disebut penerimaan manual.
"""
from sqlalchemy import select, text

from app.models import ByproductStock, FinishedGoodsStock, Peristiwa, PkPurchaseBatch, PurchaseBatch
from app.services.penerimaan_produk import PRODUK_MANUAL

#: Pengganti status tiket pada baris daftar.
TANPA_TIKET = 'Tanpa tiket'
KOLOM = ('id,kode,nomor_polisi,jenis_kode,jenis_nama,jenis,nama,kepemilikan,'
         'gudang,cari,pelanggan_cocok')


def _sumber(g1, g2, terbatas):
    from app.services.barang_masuk_daftar import sql_lokasi

    def batch(tabel, jenis, nama, lokasi):
        return f'''SELECT peristiwa_id AS eid,kode_batch AS kode,no_polisi_truk AS plat,
 {jenis} AS jenis,{nama} AS barang,supplier_id,NULL::text AS sebutan,jasa_id,
 {lokasi} AS warehouse_id,waktu_pembelian AS waktu FROM {tabel}
 WHERE peristiwa_id IS NOT NULL AND timbangan_transaksi_id IS NULL AND dibatalkan_pada IS NULL'''
    sumber = []
    if g1:
        sumber.append(batch('purchase_batches', "'gabah_'||kondisi_gabah", "'Gabah '||kondisi_gabah",
                            sql_lokasi('purchase_batches', 'g1')))
    if g2:
        sumber += [batch('pk_purchase_batches', "'pk'", "concat_ws(' ','PK',upper(jenis_pk))",
                         sql_lokasi('pk_purchase_batches', 'g2')),
                   f'''SELECT e.id,'MANUAL-'||e.id,e.muatan->>'no_polisi',
 CASE WHEN e.muatan->>'jenis'='beras' THEN 'beras' ELSE 'broken' END,e.muatan->>'nama_barang',
 (e.muatan->>'supplier_id')::integer,e.muatan->>'nama_supplier',(e.muatan->>'jasa_id')::integer,
 (e.muatan->>'warehouse_id')::integer,e.waktu FROM peristiwa e WHERE e.jenis='{PRODUK_MANUAL}'
 AND NOT EXISTS(SELECT 1 FROM peristiwa batal WHERE batal.membatalkan_id=e.id)''']
    if not sumber:
        return None
    s = ' UNION ALL '.join(sumber)
    return f'SELECT * FROM ({s}) semua WHERE warehouse_id=:lokasi_id' if terbatas else s


def sql(g1, g2, terbatas=False):
    """CTE `manual`: kolom `KOLOM` yang sama dengan `dasar`, plus eid & waktu."""
    sumber = _sumber(g1, g2, terbatas)
    if sumber is None:
        return None
    return f'''manual AS (SELECT -m.eid AS id,m.kode,m.plat AS nomor_polisi,m.jenis AS jenis_kode,
 m.barang AS jenis_nama,m.jenis,
 CASE WHEN m.jasa_id IS NOT NULL THEN coalesce(nullif(btrim(p.nama_pelanggan),''),'Pelanggan belum tercatat')
 ELSE coalesce(nullif(s.nama_supplier,''),nullif(m.sebutan,''),'?') END AS nama,
 CASE WHEN m.jasa_id IS NOT NULL THEN 'jasa' ELSE 'pabrik' END AS kepemilikan,
 coalesce(w.kode_fungsi,'wh:'||w.id,CASE WHEN m.jenis LIKE 'gabah_%' THEN 'g1' ELSE 'g2' END) AS gudang,
 concat_ws(' ',m.kode,s.nama_supplier,p.nama_pelanggan,m.sebutan,m.plat,m.barang,pesanan.kode,'manual tanpa tiket') AS cari,
 (pesanan.pelanggan_id IS NOT NULL AND pesanan.pelanggan_id=:pid) AS pelanggan_cocok,
 m.eid,m.waktu,m.jasa_id,m.warehouse_id
 FROM ({sumber}) m LEFT JOIN suppliers s ON s.id=m.supplier_id
 LEFT JOIN jasa pesanan ON pesanan.id=m.jasa_id LEFT JOIN pelanggan p ON p.id=pesanan.pelanggan_id
 LEFT JOIN warehouses w ON w.id=m.warehouse_id)'''


def gabung(dasar, manual):
    """`dasar` (tiket) + `manual` → CTE `gabungan`."""
    return (f'{dasar}, {manual}, gabungan AS (SELECT {KOLOM},0::bigint AS eid FROM dasar '
            f'UNION ALL SELECT {KOLOM},eid FROM manual)')


#: Urutan daftar tetap nomor tiket terbaru. Baris manual diselipkan tepat di
#: atas tiket terakhir yang sudah ditimbang saat ia dicatat, supaya urutan
#: antartiket yang selama ini dilihat pengguna tidak ikut bergeser.
SQL_URUT = ''', jangkar AS (SELECT eid,max(tid) OVER (ORDER BY waktu,eid ROWS UNBOUNDED PRECEDING) AS tid
 FROM (SELECT id AS tid,0::bigint AS eid,timbang1_waktu AS waktu FROM timbangan_transaksi
 WHERE arah='MASUK' AND timbang1_waktu IS NOT NULL AND EXISTS(SELECT 1 FROM manual)
 UNION ALL SELECT NULL,eid,waktu FROM manual) semua)
 SELECT g.*,CASE WHEN g.eid=0 THEN g.id ELSE coalesce((SELECT j.tid FROM jangkar j WHERE j.eid=g.eid),0) END AS urut
 FROM gabungan g WHERE '''


async def riwayat(db, rows):
    """Baris daftar → bentuk yang sama dengan `barang_masuk.riwayat`."""
    from app.services.barang_masuk import bobot_diterima
    from app.services.cakupan_fasilitas import lokasi_banyak
    from app.services.jasa import nama_pemilik_banyak

    ids = [r.eid for r in rows]
    if not ids:
        return []
    catatan = {}
    for model, jenis in ((PurchaseBatch, 'gabah'), (PkPurchaseBatch, 'pk')):
        batches = (await db.scalars(select(model).where(
            model.peristiwa_id.in_(ids), model.timbangan_transaksi_id.is_(None)))).all()
        lokasi = await lokasi_banyak(db, model, [b.id for b in batches])
        for b in batches:
            catatan[b.peristiwa_id] = dict(
                lokasi.get(b.id, {}), id=b.id, model=jenis, kode=b.kode_batch, jasa_id=b.jasa_id,
                berat=b.berat_total_kg, sumber_berat=b.sumber_berat, status=b.status_batch,
                waktu=b.waktu_pembelian, petugas_id=b.input_by, supplier_id=b.supplier_id)
    # Beratnya dari peristiwa, bukan dari baris stok: baris itu berkurang atau
    # hilang ketika barangnya dipakai, sedangkan yang diterima tetap.
    for e in (await db.scalars(select(Peristiwa).where(
            Peristiwa.id.in_(ids), Peristiwa.jenis == PRODUK_MANUAL))).all():
        m = e.muatan
        model, jenis = ((FinishedGoodsStock, 'beras') if m['jenis'] == 'beras'
                        else (ByproductStock, 'broken'))
        stok_id = await db.scalar(select(model.id).where(
            model.source_type == 'manual', model.source_id == e.id).order_by(model.id).limit(1))
        gudang = (await db.execute(text('SELECT nama_gudang,kode_fungsi FROM warehouses WHERE id=:id'),
                                   {'id': m['warehouse_id']})).first()
        catatan[e.id] = dict(
            id=stok_id, model=jenis, kode=f'MANUAL-{e.id}', jasa_id=m.get('jasa_id'), berat=m['berat_kg'],
            sumber_berat='manual', status='diterima', waktu=e.waktu, petugas_id=e.pelaku_id,
            supplier_id=m.get('supplier_id'), warehouse_id=m['warehouse_id'],
            gudang_nama=gudang.nama_gudang if gudang else 'Lokasi belum tercatat',
            gudang_kode=(gudang.kode_fungsi or f"wh:{m['warehouse_id']}") if gudang else '')
    pemilik = await nama_pemilik_banyak(db, {c['jasa_id'] for c in catatan.values() if c['jasa_id']})
    hasil = []
    for r in rows:
        c = catatan.get(r.eid)
        if c is None:
            continue
        c['pemilik'] = pemilik.get(c['jasa_id'], 'Pemilik belum diketahui') if c['jasa_id'] else 'Milik pabrik'
        berat, ket = bobot_diterima([c])
        hasil.append(dict(id=r.id, eid=r.eid, kode=r.kode, nama=r.nama, jenis=r.jenis, jenis_kode=r.jenis_kode,
                          jenis_nama=r.jenis_nama, nomor_polisi=r.nomor_polisi, status_tiket=TANPA_TIKET,
                          kepemilikan=r.kepemilikan, catatan=[c], berat_diterima=berat, keterangan_berat=ket,
                          manual=True))
    return hasil


async def satu(db, eid, *, g1, g2, user):
    """Satu penerimaan dengan cakupan gudang yang sama dengan daftarnya, atau None."""
    from hmu_identitas import peran as P

    terbatas = not P.admin_keatas(user.role)
    manual = sql(g1, g2, terbatas)
    if manual is None:
        return None
    p = dict(eid=eid, pid=None)
    if terbatas:
        p['lokasi_id'] = user.default_warehouse_id
    rows = (await db.execute(text(f'WITH {manual} SELECT * FROM manual WHERE eid=:eid'), p)).all()
    hasil = await riwayat(db, rows)
    return hasil[0] if hasil else None
