"""Mode tampilan dari metadata server; bukan probe jaringan atau izin baru."""
from sqlalchemy import select
from hmu_core import IntegrasiProdukPerusahaan
from hmu_identitas.produk import INTEGRASI, integrasi_lokal, produk_lokal, PADIFLOW
from hmu_identitas.ruang_data import RuangData

async def terintegrasi(db):
    ruang = RuangData.lingkungan(wajib=True)
    await produk_lokal(db, PADIFLOW)
    with db.no_autoflush:
        row = await db.scalar(select(IntegrasiProdukPerusahaan).where(
            IntegrasiProdukPerusahaan.company_id == ruang.company_id,
            IntegrasiProdukPerusahaan.kode == INTEGRASI).execution_options(populate_existing=True))
    if row is None or not row.aktif:
        return False
    await integrasi_lokal(db)
    return True
