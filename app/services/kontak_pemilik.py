"""Siapa pemilik kontak: PadiFlow, atau modul Kontak di Console.

Tandanya disimpan di basis data ini juga, di sebelah tabel yang dijaganya,
supaya semua proses, pagar tabelnya, dan aplikasi lain yang masih menulis ke
sini melihat jawaban yang sama pada saat yang sama. Variabel lingkungan hanya
MEMINTA kepindahan; yang menyatakan sudah pindah tetap tanda ini.
"""
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from hmu_core import kledo_kontak

KUNCI = "kontak_pemilik"


class KontakTertunda(Exception):
    """Console tidak menjawab, atau menjawab sesuatu yang tidak bisa dipakai."""


def diminta_pindah() -> bool:
    return settings.kontak_pemilik.strip().lower() == "console"


def pilih_dari_daftar() -> bool:
    """Formulir memilih supplier, bukan mengetiknya.

    Perusahaan tanpa Kledo dan tanpa Console belum punya daftar lain, jadi
    penerimaan manualnya tetap boleh menulis nama baru."""
    return diminta_pindah() or kledo_kontak.terkonfigurasi()


async def milik_console(db: AsyncSession) -> bool:
    return await db.scalar(text("SELECT nilai FROM setelan_pabrik WHERE kunci=:k"), {"k": KUNCI}) == "console"


async def pastikan_boleh_membuat(db: AsyncSession, nama: str, sebutan: str) -> None:
    if await milik_console(db):
        raise ValueError(
            f"{sebutan} “{nama}” belum ada di daftar kontak. Tambahkan di Kledo, tekan "
            "Sinkronkan di Pengaturan, lalu ulangi.")
