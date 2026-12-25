"""Menarik salinan TeraFlow, dan menitipkan perintah akun ke TeraFlow."""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from decimal import Decimal, InvalidOperation

from sqlalchemy import event, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import database
from app.models.salinan import PerintahTeraflow
from app.services import klien_timbangan as tf
from app.services import pelaku_kini
from app.services.salinan import inti
from app.services.salinan.aturan import AWALAN, SUMBER, TERIMA

log = logging.getLogger("salinan")
# Satu baris per panggilan tiap dua detik akan menenggelamkan log lainnya.
logging.getLogger("httpx").setLevel(logging.WARNING)

JEDA, JEDA_COCOK = 2.0, 600.0


async def tarik() -> bool:
    return await inti.tarik(lambda: database.SessionLocal(), AWALAN, SUMBER, TERIMA, tf.perubahan)


async def terpisah(db: AsyncSession) -> bool:
    return await inti.terpisah(db, AWALAN, SUMBER)


async def segarkan() -> None:
    """Pastikan salinan tiket secocok TeraFlow saat ini. Tanpa kerja selama basis datanya satu."""
    async with database.SessionLocal() as db:
        if not await terpisah(db):
            return
    await tarik()


#: Yang menentukan bobot dan boleh tidaknya tiket dipakai.
_POKOK = ("status_tiket", "status_transaksi", "arah", "timbang1_kg", "timbang2_kg", "netto_timbangan_kg", "berat_barang_kg",
          "berat_acuan_kg", "jumlah_karung")


async def segarkan_tiket(tid: int, asli: dict) -> bool:
    """Tarik salinan, lalu pastikan tiket ini sama dengan `asli` yang baru dibaca dari TeraFlow."""
    async with database.SessionLocal() as db:
        if not await terpisah(db):
            return True
    await tarik()
    async with database.SessionLocal() as db:
        # jsonb membandingkan angka menurut nilainya; bobot `asli` datang
        # sebagai teks supaya tak tersentuh pecahan biner.
        sini = await db.scalar(text("SELECT to_jsonb(t)::text FROM timbangan_transaksi t WHERE id = :t"), {"t": tid})
    if sini is None:
        return False
    sini = json.loads(sini, parse_float=str)
    return all(_angka(sini.get(k)) == _angka(asli.get(k)) for k in _POKOK)


def _angka(nilai):
    try:
        return Decimal(str(nilai))
    except InvalidOperation:
        return nilai


async def ringkasan_kesehatan() -> str:
    async with database.SessionLocal() as db:
        return await inti.keadaan(db, AWALAN, SUMBER)


# ── Perintah akun pos timbang ────────────────────────────────────────────

_SASARAN = {"profil": "id = :nilai", "akun": "akun_id = :nilai", "mandiri": "id = :nilai AND akun_id IS NULL",
            "pengguna": "(user_id = :nilai OR akun_id IN (SELECT id FROM produksi_akun WHERE user_id = :nilai))"}


async def titip_akun(db: AsyncSession, sasaran: str, nilai: int, *, putus_sesi: bool = False, aktifkan: bool = False,
                     sandi_hash: str | None = None) -> None:
    """Ubah akun pos timbang dalam transaksi pemanggil.

    Akunnya milik TeraFlow, jadi sesudah basis datanya terpisah ini menjadi
    perintah: disimpan bersama transaksinya, dikirim begitu tersimpan, dan
    diulang pekerja latar sampai diterima. `kunci`-nya membuat kiriman ulang
    tidak memutus sesi dua kali. Selama basis datanya satu, langsung ditulis.
    """
    if not await terpisah(db):
        isi = [*(["token_version = token_version + 1"] if putus_sesi else []),
               *(["status = 'aktif'"] if aktifkan else []), *(["password_hash = :sandi"] if sandi_hash else [])]
        await db.execute(text(f"UPDATE timbangan_akun SET {', '.join(isi)} WHERE {_SASARAN[sasaran]}"),
                         {"nilai": nilai, **({"sandi": sandi_hash} if sandi_hash else {})})
        return
    p = pelaku_kini.baca()
    db.add(PerintahTeraflow(kunci=str(uuid.uuid4()), isi={
        "sasaran": sasaran, "nilai": nilai, "putus_sesi": putus_sesi, "aktifkan": aktifkan,
        "sandi_hash": sandi_hash, "pelaku": (p["nama"] or "")[:120] if p else None}))
    sesudah_simpan(db, kirim_perintah)


_tugas: set[asyncio.Task] = set()


def sesudah_simpan(db: AsyncSession, kerja) -> None:
    """Jalankan `kerja()` di latar begitu transaksi ini tersimpan. Gagalnya hanya dicatat."""
    async def aman():
        try:
            await kerja()
        except Exception:  # noqa: BLE001
            log.exception("Kiriman langsung ke TeraFlow gagal; diulang pekerja latar")

    def jalan(_sesi):
        tugas = asyncio.get_running_loop().create_task(aman())
        _tugas.add(tugas)
        tugas.add_done_callback(_tugas.discard)

    event.listen(db.sync_session, "after_commit", jalan, once=True)


async def kirim_perintah() -> None:
    async with database.SessionLocal() as db:
        daftar = (await db.scalars(select(PerintahTeraflow).where(
            PerintahTeraflow.selesai.is_(None), PerintahTeraflow.coba_lagi <= func.now())
            .order_by(PerintahTeraflow.dibuat).limit(50))).all()
    for p in daftar:
        try:
            await tf.perintah_akun({"kunci": p.kunci, **p.isi})
            # Hash sandi tidak perlu tinggal di sini sesudah sampai.
            nilai = dict(selesai=func.now(), galat=None, isi={**p.isi, "sandi_hash": None})
        except (tf.TimbanganTakTerjangkau, tf.DitolakTimbangan) as e:
            nilai = dict(percobaan=p.percobaan + 1, galat=str(e)[:300],
                         coba_lagi=func.now() + func.make_interval(0, 0, 0, 0, 0, 0, min(300, 5 * 2 ** min(p.percobaan, 6))))
        async with database.SessionLocal() as db:
            await db.execute(update(PerintahTeraflow).where(PerintahTeraflow.kunci == p.kunci).values(**nilai))
            await db.commit()


async def jalankan() -> None:
    dicocokkan, galat = 0.0, None
    while True:
        jeda = JEDA
        try:
            if tf.terkonfigurasi():
                await kirim_perintah()
                if not await tarik():
                    jeda = 10.0  # masih satu basis data: cukup sesekali memeriksa
                elif not dicocokkan or time.monotonic() - dicocokkan > JEDA_COCOK:
                    await inti.cocokkan(lambda: database.SessionLocal(), AWALAN, SUMBER, TERIMA,
                                        await tf.ringkasan_salinan())
                    dicocokkan = time.monotonic()
            galat = None
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            # Sekali per sebab: TeraFlow yang mati semalaman tidak memenuhi log.
            if str(e) != galat:
                log.warning("Salinan dari TeraFlow tertunda: %s", e, exc_info=not isinstance(
                    e, (tf.TimbanganTakTerjangkau, tf.DitolakTimbangan)))
            galat, jeda = str(e), 5.0
        await asyncio.sleep(jeda)
