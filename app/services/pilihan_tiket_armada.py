"""Batas tanggal pilihan baru tiket armada; riwayat dan tautan tetap utuh."""
from datetime import timedelta
from app.database import now_local


UMUR_PILIHAN_TIKET_HARI = 14


def tanggal_awal_pilihan_tiket():
    """Tepat 14 hari masih ditawarkan, memakai tanggal lokal aplikasi."""
    return now_local().date() - timedelta(days=UMUR_PILIHAN_TIKET_HARI)


# Nomor acuan tersimpan pada baris muatan resmi, bukan kecocokan nama/plat.
# Tautan efektif kiriman bersama tetap berada pada induknya.
SQL_SUDAH_DIGANTIKAN = """EXISTS (
    SELECT 1 FROM timbangan_muatan m
    JOIN outgoing_records asal ON asal.kode = m.nomor_acuan
    LEFT JOIN kiriman_keluar kir ON kir.id = asal.kiriman_id
    WHERE m.transaksi_id = t.id AND asal.status <> 'batal'
      AND COALESCE(kir.timbangan_transaksi_id, asal.timbangan_transaksi_id) IS NOT NULL
      AND COALESCE(kir.timbangan_transaksi_id, asal.timbangan_transaksi_id) <> t.id
)"""


async def tiket_yang_digantikan(db, ids):
    """ID tiket dengan sumber eksplisit yang kini memakai tiket lain; baca saja."""
    if not ids:
        return set()
    from sqlalchemy import bindparam, text
    query = text("SELECT t.id FROM timbangan_transaksi t WHERE t.id IN :ids AND "
                 + SQL_SUDAH_DIGANTIKAN).bindparams(bindparam("ids", expanding=True))
    return set(await db.scalars(query, {"ids": list(ids)}))


async def tiket_terikat_siklus(db, ids):
    """Tiket beridentitas siklus resmi tidak boleh diambil writer legacy."""
    if not ids:
        return set()
    from sqlalchemy import select
    from app.models.siklus_timbang import SiklusTimbang
    return set(await db.scalars(select(SiklusTimbang.tiket_id).where(SiklusTimbang.tiket_id.in_(ids))))
