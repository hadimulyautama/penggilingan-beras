"""Mengisi modul Kontak di Console dari `suppliers` dan `pelanggan`.

PadiFlow masih pemilik kontak. Tiap menit daftarnya dibandingkan dengan isi
Console, lalu yang berbeda saja yang dikirim. Pembanding yang sama menjadi
bukti bahwa keduanya sudah cocok sebelum kepemilikannya pindah: `selisih=0`
pada tajuk `X-PadiFlow-Kontak` di `/health`.

Kontak Kledo yang menjadi supplier sekaligus pelanggan adalah satu orang
dengan dua peran. Baris yang hanya sama namanya tidak digabung, karena bisa
jadi dua orang berbeda.

Kontrak: `contracts/openapi/contacts-v1.json` di repo website.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter
from dataclasses import dataclass

import httpx
from fastapi import HTTPException
from sqlalchemy import select

from app import database
from app.config import settings
from app.services import masuk_console as console
from hmu_core import kledo_kontak
from hmu_core.models import Pelanggan, Supplier
from hmu_identitas.ruang_data import RuangData

log = logging.getLogger("kontak_console")

JEDA = 60.0
#: Sesekali dibaca dari awal, supaya Console yang dipulihkan dari cadangan ikut ketahuan.
JEDA_PENUH = 1800.0
SEKALI_KIRIM = 50
SKEMA = "hmu.console.contacts.v1"
JALUR = "/api/console/v2/apps/padiflow/contacts"


class KontakTertunda(Exception):
    """Console tidak menjawab, atau menjawab sesuatu yang tidak bisa dipakai."""


@dataclass(frozen=True)
class Baris:
    peran: str
    nomor: int
    nama: str
    telepon: str | None
    alamat: str | None
    aktif: bool
    kledo: int | None


@dataclass(frozen=True)
class Kontak:
    peran: frozenset[tuple[str, int, bool]]
    nama: str
    telepon: str | None
    alamat: str | None
    kledo: int | None

    def kiriman(self) -> dict:
        return {"roles": [{"role": p, "number": n, "active": a} for p, n, a in sorted(self.peran)],
                "name": self.nama, "phone": self.telepon, "address": self.alamat, "kledo": self.kledo}


def susun(baris: list[Baris]) -> tuple[list[Kontak], dict[str, int]]:
    """Kontak menurut aturan Console, beserta hal yang perlu diketahui sebelum pindah."""
    kelompok: dict[object, list[Baris]] = {}
    ganda = 0
    # Yang masih dipakai didahulukan: ia yang memegang tautan bila nomor Kledo-nya dobel.
    for b in sorted(baris, key=lambda b: (b.peran != "supplier", not b.aktif, b.nomor)):
        isi = kelompok.setdefault(b.kledo, []) if b.kledo else None
        if isi is not None and any(x.peran == b.peran for x in isi):
            ganda += 1
            isi = None
        if isi is None:
            isi = kelompok.setdefault((b.peran, b.nomor), [])
        isi.append(b)
    hasil, beda = [], 0
    for kunci, isi in kelompok.items():
        isi.sort(key=lambda b: not b.aktif)
        beda += len({b.nama for b in isi}) > 1
        hasil.append(Kontak(
            peran=frozenset((b.peran, b.nomor, b.aktif) for b in isi), nama=isi[0].nama,
            telepon=next((b.telepon for b in isi if b.telepon), None),
            alamat=next((b.alamat for b in isi if b.alamat), None),
            kledo=kunci if isinstance(kunci, int) else None))
    nama = Counter((b.peran, " ".join(b.nama.lower().split())) for b in baris if b.aktif)
    return hasil, {"kledo_ganda": ganda, "beda_nama": beda, "kembar": sum(n > 1 for n in nama.values())}


def dari_console(d: dict) -> Kontak:
    return Kontak(
        peran=frozenset((r["role"], int(r["number"]), bool(r["active"])) for r in d["roles"]), nama=d["name"],
        telepon=d["phone"], alamat=d["address"],
        kledo=next((int(t["number"]) for t in d["links"] if t["system"] == "kledo"), None))


async def _baca_lokal() -> list[Baris]:
    def rapi(v):
        return (v or "").strip() or None

    async with database.SessionLocal() as db:
        return [Baris(peran, r.id, r.nama.strip(), rapi(r.no_telfon), rapi(r.alamat),
                      r.status == "aktif" and r.deleted_at is None, r.kledo_contact_id)
                for peran, m, nama in (("supplier", Supplier, Supplier.nama_supplier),
                                       ("pelanggan", Pelanggan, Pelanggan.nama_pelanggan))
                for r in await db.execute(select(m.id, nama.label("nama"), m.no_telfon, m.alamat, m.status,
                                                 m.deleted_at, m.kledo_contact_id))]


class Penyalin:
    def __init__(self, perusahaan: int):
        self.perusahaan = str(perusahaan)
        self.di_console: dict[int, Kontak] = {}
        self.sampai, self.dibaca_penuh = 0, 0.0

    async def _minta(self, c: httpx.AsyncClient, cara: str, jalur: str, **isi) -> httpx.Response:
        try:
            r = await c.request(cara, jalur, timeout=15.0, headers={
                "Authorization": "Bearer " + settings.console_masuk_secret.get_secret_value()}, **isi)
        except httpx.HTTPError as e:
            raise KontakTertunda(type(e).__name__) from None
        if r.status_code not in (200, 400):
            try:
                sebab = str(r.json()["code"])[:40]
            except (ValueError, KeyError, TypeError):
                sebab = ""
            raise KontakTertunda(f"HTTP {r.status_code} {sebab}".strip())
        return r

    async def tarik(self, c: httpx.AsyncClient) -> str:
        """Perubahan di Console sejak tarikan lalu. Mengembalikan siapa pemiliknya."""
        if time.monotonic() - self.dibaca_penuh > JEDA_PENUH or not self.sampai:
            self.di_console, self.sampai, self.dibaca_penuh = {}, 0, time.monotonic()
        while True:
            r = await self._minta(c, "GET", JALUR, params={"external_company_id": self.perusahaan, "after": self.sampai})
            try:
                d = r.json()
                if d["schema"] != SKEMA:
                    raise ValueError
                self.di_console.update({int(k["id"]): dari_console(k) for k in d["items"]})
                self.sampai = int(d["last_sequence"])
                if not d["has_more"]:
                    return d["writer"]
            except (ValueError, KeyError, TypeError):
                raise KontakTertunda("jawaban tak dikenal") from None

    async def kirim(self, c: httpx.AsyncClient, daftar: list[Kontak]) -> int:
        """Mengembalikan jumlah yang ditolak karena isinya. Satu yang cacat tidak menahan yang lain."""
        r = await self._minta(c, "POST", JALUR + "/copy", json={
            "external_company_id": self.perusahaan, "source": "kledo" if kledo_kontak.terkonfigurasi() else "console",
            "items": [k.kiriman() for k in daftar]})
        if r.status_code == 200:
            return 0
        if len(daftar) == 1:
            return 1
        return sum([await self.kirim(c, [k]) for k in daftar])

    def bandingkan(self, lokal: list[Kontak]) -> tuple[list[Kontak], int]:
        """Yang belum sama di Console, dan nomor di Console yang tak ada di sini."""
        # Kontak tanpa nomor sudah menyerahkan perannya; tak ada tiket yang menunjuknya.
        di_sana = Counter(k for k in self.di_console.values() if k.peran)
        nomor = {(p, n) for k in lokal for p, n, _ in k.peran}
        lebih = sum((p, n) not in nomor for k in di_sana for p, n, _ in k.peran)
        return [k for k in lokal if not di_sana[k]], lebih

    async def putaran(self) -> dict:
        lokal, catatan = susun(await _baca_lokal())
        async with console.klien() as c:
            pemilik = await self.tarik(c)
            beda, lebih = self.bandingkan(lokal)
            ditolak = 0
            if beda and pemilik == "application":
                for i in range(0, len(beda), SEKALI_KIRIM):
                    ditolak += await self.kirim(c, beda[i:i + SEKALI_KIRIM])
                pemilik = await self.tarik(c)
                beda, lebih = self.bandingkan(lokal)
        return {"pemilik": "padiflow" if pemilik == "application" else "console", "kontak": len(lokal),
                "selisih": len(beda) + lebih, "ditolak": ditolak, **catatan}


_hasil: dict = {}
_galat: str | None = None
_selesai = 0.0


def status() -> str:
    """Satu baris untuk `/health`, tanpa nama siapa pun."""
    if not console.aktif():
        return "mati"
    if not _hasil:
        return f"menunggu; galat={_galat or '-'}"
    return "; ".join([f"{k}={v}" for k, v in _hasil.items()]
                     + [f"umur={int(time.monotonic() - _selesai)}s", f"galat={_galat or '-'}"])


async def ringkasan() -> str:
    """Status milik pekerja latar; proses web menanyakannya lewat jalur dalam."""
    if settings.peran_proses != "web":
        return status()
    from app.services.kledo_sinkron import _rpc
    try:
        return (await _rpc("GET", "/kontak/status"))["status"]
    except HTTPException:
        return "tak-terbaca"


async def jalankan() -> None:
    global _hasil, _galat, _selesai
    ruang = RuangData.lingkungan()
    if not console.aktif() or ruang is None or not ruang.company_id:
        log.info("Salinan kontak ke Console tidak aktif.")
        return
    penyalin = Penyalin(ruang.company_id)
    while True:
        try:
            _hasil, _selesai = await penyalin.putaran(), time.monotonic()
            _galat = None
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            sebab = str(e) if isinstance(e, KontakTertunda) else type(e).__name__
            # Sekali per sebab: Console yang mati semalaman tidak memenuhi log.
            if sebab != _galat:
                log.warning("Salinan kontak ke Console tertunda: %s", sebab, exc_info=not isinstance(e, KontakTertunda))
            _galat = sebab
        await asyncio.sleep(JEDA)
