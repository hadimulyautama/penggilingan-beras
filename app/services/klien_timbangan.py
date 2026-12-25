"""Pemanggil API tiket TeraFlow. Hanya mengirim dan mengurai; tak memutuskan apa pun.

Kontraknya `contracts/openapi/tiket-internal-v1.json` di repo TeraFlow.
"""
from __future__ import annotations

import httpx

from app.config import settings
from hmu_identitas.ruang_data import header_integrasi


class TimbanganTakTerjangkau(Exception):
    """Tidak ada jawaban yang bisa dipegang. Permintaannya MUNGKIN sudah sampai."""


class DitolakTimbangan(Exception):
    """TeraFlow menjawab dengan aturan. `kode` untuk mesin, `pesan` untuk petugas."""

    def __init__(self, kode: str, pesan: str, rincian: dict):
        super().__init__(pesan)
        self.kode, self.pesan, self.rincian = kode, pesan, rincian


def belum_disetel() -> list[str]:
    """NAMA variabel yang masih kosong; nilainya tidak pernah disebut."""
    return [n for n, v in (("TERAFLOW_API_URL", settings.teraflow_api_url),
                           ("TERAFLOW_INTERNAL_TOKEN", settings.teraflow_internal_token)) if not v]


def terkonfigurasi() -> bool:
    return not belum_disetel()


def _klien() -> httpx.AsyncClient:
    """Satu tempat membuat klien, supaya uji bisa menggantinya."""
    return httpx.AsyncClient(base_url=settings.teraflow_api_url.rstrip("/"), timeout=settings.teraflow_api_timeout,
                             follow_redirects=False, trust_env=False)


async def minta(metode: str, alamat: str, isi: dict | None = None) -> dict:
    if not terkonfigurasi():
        raise TimbanganTakTerjangkau("Alamat atau token TeraFlow belum disetel.")
    try:
        async with _klien() as c:
            r = await c.request(metode, "/internal/v1" + alamat, json=isi,
                                headers={"X-Internal-Token": settings.teraflow_internal_token, **header_integrasi()})
        data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise TimbanganTakTerjangkau(type(e).__name__) from e
    if r.status_code == 200 and isinstance(data, dict) and data.get("kontrak") == 1:
        return data
    # Hanya penolakan BERKODE yang berarti "tidak". Galat lain (token salah,
    # API mati, server jatuh) bukan putusan atas tiketnya.
    if r.status_code in (404, 409) and isinstance(data, dict) and data.get("kode") and data.get("pesan"):
        raise DitolakTimbangan(str(data["kode"]), str(data["pesan"]), data)
    raise TimbanganTakTerjangkau(f"HTTP {r.status_code}")


async def baca(tid: int) -> dict:
    return await minta("GET", f"/tiket/{tid}")


async def ajukan(tid: int, *, kunci: str, pemakai: str, versi: int, pelaku: dict | None = None) -> dict:
    return await minta("POST", f"/tiket/{tid}/klaim", {"kunci": kunci, "pemakai": pemakai, "versi": versi,
                                                      **({"pelaku": pelaku} if pelaku else {})})


async def laporkan(baris: list[dict], hidup: int | None = None) -> dict:
    """Pemakaian tiket apa adanya, paling banyak 200 sekali kirim. Aman diulang."""
    return await minta("POST", "/pemakaian", {"baris": baris, "hidup": hidup})


async def daftar_hidup(sesudah: str = "") -> list[dict]:
    return (await minta("GET", "/pemakaian?sesudah=" + sesudah))["klaim"]


async def sambungan() -> dict:
    return await minta("GET", "/sambungan")


# ── Salinan (`app/services/salinan`) ─────────────────────────────────────

async def perubahan(sesudah: list) -> dict:
    return await minta("POST", "/salinan/perubahan", {"sesudah": sesudah})


async def ringkasan_salinan() -> dict:
    return (await minta("GET", "/salinan/ringkasan"))["tabel"]


async def perintah_akun(isi: dict) -> dict:
    return await minta("POST", "/akun/perintah", isi)
