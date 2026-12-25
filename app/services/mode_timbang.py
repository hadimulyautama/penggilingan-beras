"""Apakah PadiFlow sedang bekerja tanpa Pos Timbang (integrasi dimatikan)?

Penentunya HANYA sakelar integrasi per perusahaan. TeraFlow yang sedang tak
terjangkau atau produknya nonaktif BUKAN mode mandiri: gangguan tidak boleh
diam-diam melonggarkan kewajiban tiket.
"""
from sqlalchemy import select

from hmu_core import IntegrasiProdukPerusahaan
from hmu_identitas.produk import INTEGRASI
from hmu_identitas.ruang_data import RuangData

PESAN_TAUTAN = ("Integrasi Pos Timbang tidak aktif, jadi tiket timbang tidak dapat ditautkan. "
                "Kosongkan pilihan tiket; isi nomor polisi langsung pada pengiriman.")
PESAN_TAUTAN_RETUR = ("Integrasi Pos Timbang tidak aktif, jadi tiket timbang tidak dapat ditautkan. "
                      "Lanjutkan retur berdasarkan jumlah barang yang sebenarnya.")
ALASAN_TANPA_TIKET = "Integrasi Pos Timbang tidak aktif; ditutup berdasarkan jumlah aktual yang dimuat."


async def mandiri(db) -> bool:
    ruang = RuangData.lingkungan()
    if ruang is None:
        return False  # pengembangan tanpa perusahaan tetap memakai aturan lama
    with db.no_autoflush:
        aktif = await db.scalar(select(IntegrasiProdukPerusahaan.aktif).where(
            IntegrasiProdukPerusahaan.company_id == ruang.company_id,
            IntegrasiProdukPerusahaan.kode == INTEGRASI))
    return not aktif
