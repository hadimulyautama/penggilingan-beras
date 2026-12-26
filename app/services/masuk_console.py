"""Pertanyaan PadiFlow kepada Console: kata sandinya benar? masih boleh masuk?

Orang tetap masuk di halaman PadiFlow. Console menjawab SIAPA orangnya dan
apakah aksesnya masih berlaku. Akun, peran, dan izin pekerjaan tetap
diputuskan PadiFlow. Akunnya dikenali dari nomor akun yang dipetakan pemilik di
Console, bukan dari nama atau email.

Aturan sesi:
- tiap sesi ditanyakan ulang ke Console paling lama tiap `SEGAR` detik;
- jawaban "tidak" (dinonaktifkan, dilepas, sandinya diganti) memutusnya;
- Console yang tak terjangkau BUKAN jawaban "tidak": sesi yang sudah ada
  berjalan terus supaya pencatatan tak berhenti, dan pemeriksaan akun lokal
  tetap berlaku.

Alur masuknya ada di `masuk_akun`. Kontrak:
`contracts/openapi/console-identity-v2.json` di repo website.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from app.config import settings
from hmu_identitas.ruang_data import RuangData

log = logging.getLogger(__name__)

SEGAR = 300.0
#: Penolakan diingat sebentar saja: akses yang dipulihkan tak perlu menunggu.
INGAT_TOLAK = 15.0
#: Jeda mencoba lagi saat Console tak menjawab, supaya tiap ketukan tak menunggu.
JEDA_PUTUS = 30.0
MAKS_INGATAN = 2048
SKEMA = "hmu.console.app-access.v1"


class ConsolePutus(Exception):
    """Tak ada jawaban yang bisa dipegang dari Console."""


class ConsoleMenolak(Exception):
    """Console menjawab "tidak", dengan `sebab` menurut kontraknya:

    password    kata sandinya salah
    access      kata sandinya benar, aksesnya dicabut
    closed      aksesnya dicabut atau dilepas; kata sandi belum terbukti
    enroll      boleh masuk, Console belum menyimpan kata sandinya
    not_linked  belum pernah dihubungkan ke Console
    owner       sandi pemilik Console tak bisa disetel dari PadiFlow
    """

    def __init__(self, sebab: str):
        super().__init__(sebab)
        self.sebab = sebab


class ConsoleMenahan(Exception):
    """Terlalu banyak percobaan pada akun ini, dari alamat mana pun."""


class SandiTakDiterima(Exception):
    """Console menolak menyimpan kata sandi ini."""


@dataclass(frozen=True)
class Akses:
    subjek: int
    versi: int
    akun_id: int


def _alamat() -> str:
    return settings.console_masuk_url.rstrip("/")


def aktif() -> bool:
    u = urlsplit(_alamat())
    aman = u.scheme == "https" or (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost")
                                   and not settings.lingkungan_produksi)
    return bool(aman and u.hostname and not u.path and not u.query and not u.username
                and len(settings.console_masuk_secret.get_secret_value()) >= 32)


def _klien() -> httpx.AsyncClient:
    """Satu tempat membuat klien, supaya uji bisa menggantinya."""
    return httpx.AsyncClient(base_url=_alamat(), timeout=3.0, follow_redirects=False, trust_env=False)


async def _minta(jalur: str, isi: dict) -> httpx.Response:
    try:
        async with _klien() as c:
            return await c.post(f"/api/console/v2/apps/padiflow/login/{jalur}", json=isi, headers={
                "Authorization": "Bearer " + settings.console_masuk_secret.get_secret_value()})
    except httpx.HTTPError as e:
        raise ConsolePutus(type(e).__name__) from None


def _baca(r: httpx.Response) -> Akses:
    """Jawaban 200 menjadi akses. Bentuk yang tak dikenal berarti tak ada jawaban."""
    try:
        d = r.json()
        if d["schema"] != SKEMA or d["audience"] != "padiflow" or type(d["active"]) is not bool:
            raise ValueError
        if not d["active"]:
            raise ConsoleMenolak(str(d.get("reason") or "closed"))
        akses = Akses(int(d["subject"]), int(d["auth_version"]), int(d["external_subject"]))
        perusahaan = {str(p["external_company_id"]) for p in d["companies"]}
    except (ValueError, KeyError, TypeError):
        raise ConsolePutus("jawaban tak dikenal") from None
    ruang = RuangData.lingkungan()
    if ruang is not None and str(ruang.company_id) not in perusahaan:
        raise ConsoleMenolak("closed")
    return akses


async def _tanya(jalur: str, akun_id: int, **isi) -> Akses:
    r = await _minta(jalur, {"external_subject": str(akun_id), **isi})
    if r.status_code == 429:
        raise ConsoleMenahan
    if r.status_code != 200:
        raise ConsolePutus(f"HTTP {r.status_code}")
    akses = _baca(r)
    if akses.akun_id != akun_id:
        raise ConsolePutus("akun lain")
    return akses


async def periksa_sandi(akun_id: int, sandi: str) -> Akses:
    """Nomor 0 = nama yang tak dikenal; ditanyakan juga supaya waktunya sama."""
    return await _tanya("verify", akun_id, password=sandi)


async def simpan_sandi(akun_id: int, sandi: str, *, lama: str | None = None, ganti: bool = False) -> Akses:
    """Console menyimpan hash-nya sendiri dari sandi yang baru saja diketik.

    `lama` dibuktikan Console. `ganti` menyusul perubahan yang sudah terjadi
    di PadiFlow. Tanpa keduanya, sandi yang sudah ada di Console tak tersentuh.
    """
    isi = {"password": sandi, "replace": ganti}
    if lama is not None:
        isi["current_password"] = lama
    r = await _minta("password", {"external_subject": str(akun_id), **isi})
    if r.status_code == 400:
        raise SandiTakDiterima
    if r.status_code == 403:
        raise ConsoleMenolak("owner")
    if r.status_code == 429:
        raise ConsoleMenahan
    if r.status_code != 200:
        raise ConsolePutus(f"HTTP {r.status_code}")
    return _baca(r)


async def status_akun(akun_id: int) -> Akses:
    return await _tanya("status", akun_id)


async def _status(subjek: int) -> Akses:
    r = await _minta("status", {"subject": subjek})
    if r.status_code != 200:
        raise ConsolePutus(f"HTTP {r.status_code}")
    return _baca(r)


# ─────────────────────── Klaim di dalam token sesi ───────────────────────

def klaim(akses: Akses) -> dict:
    return {"cs": akses.subjek, "cv": akses.versi}


def klaim_dari(token: dict | None) -> dict | None:
    """Klaim Console pada token yang SUDAH diperiksa tanda tangannya."""
    if not token or "cs" not in token:
        return None
    return {"cs": token["cs"], "cv": token.get("cv")}


#: Selama Console diketahui mati, sesi lain tak ikut menunggu jawabannya.
_putus_sampai = 0.0
_ingatan: dict[tuple[int, int, int], tuple[float, bool]] = {}
_sedang: dict[tuple[int, int, int], asyncio.Future] = {}


def bersihkan() -> None:
    global _putus_sampai
    _putus_sampai = 0.0
    _ingatan.clear()
    _sedang.clear()


def _ingat(kunci, sampai: float, boleh: bool) -> bool:
    if len(_ingatan) >= MAKS_INGATAN:
        kini = time.monotonic()
        for k in [k for k, (s, _) in _ingatan.items() if s <= kini]:
            del _ingatan[k]
        if len(_ingatan) >= MAKS_INGATAN:
            _ingatan.clear()
    _ingatan[kunci] = (sampai, boleh)
    return boleh


def catat_berlaku(akses: Akses) -> None:
    """Baru saja dibuktikan saat masuk; tak perlu ditanyakan lagi."""
    _ingat((akses.subjek, akses.versi, akses.akun_id), time.monotonic() + SEGAR, True)


async def _periksa(kunci) -> bool:
    global _putus_sampai
    subjek, versi, akun_id = kunci
    if _putus_sampai > time.monotonic():
        return True
    try:
        if subjek:
            cocok = await _status(subjek) == Akses(subjek, versi, akun_id)
        else:
            await status_akun(akun_id)
            cocok = True
    except ConsoleMenolak as e:
        # Sesi tanpa klaim milik orang yang belum terdaftar di Console sah.
        cocok = not subjek and e.sebab in ("enroll", "not_linked")
    except (ConsolePutus, ConsoleMenahan) as e:
        log.warning("Sesi belum bisa diperiksa ke Console (%s); sesi diteruskan.", e)
        _putus_sampai = time.monotonic() + JEDA_PUTUS
        return True
    return _ingat(kunci, time.monotonic() + (SEGAR if cocok else INGAT_TOLAK), cocok)


async def masih_berlaku(klaim_sesi: dict | None, akun_id: int) -> bool:
    """Bolehkah sesi ini diteruskan?

    Sesi yang masuk saat Console mati, atau sebelum akunnya terdaftar, tak
    membawa klaim. Ia ditanyakan menurut nomor akunnya, supaya pencabutan
    berlaku juga baginya.

    Saklar yang dimatikan tidak memutus siapa pun: sesinya diperlakukan
    seperti saat Console tak terjangkau, dan habis pada umurnya sendiri.
    """
    if not aktif():
        return True
    try:
        kunci = (int(klaim_sesi["cs"]), int(klaim_sesi["cv"]), int(akun_id)) if klaim_sesi else (0, 0, int(akun_id))
    except (KeyError, TypeError, ValueError):
        return False
    ada = _ingatan.get(kunci)
    if ada and ada[0] > time.monotonic():
        return ada[1]
    # Satu halaman memicu banyak permintaan; cukup satu yang bertanya.
    tunggu = _sedang.get(kunci)
    if tunggu is None:
        tunggu = _sedang[kunci] = asyncio.ensure_future(_periksa(kunci))
        tunggu.add_done_callback(lambda _: _sedang.pop(kunci, None))
    return await asyncio.shield(tunggu)
