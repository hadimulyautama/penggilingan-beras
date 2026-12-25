"""Klaim tiket timbang untuk penerimaan: satu truk, satu catatan stok.

Kunci baris tiket di basis data bersama hanya menjaga selama basis datanya
bersama. Klaim menjaga sesudahnya. Kunci baris itu TETAP dipakai di sini:
sesudah dipisah ia mengunci salinan tiket milik PadiFlow, dan tetap
mengurutkan dua petugas PadiFlow yang menekan simpan bersamaan.

Tiga cara (`KLAIM_MASUK`), satu per layanan sehingga satu per perusahaan:

  langsung      seperti selama ini; TeraFlow tidak dipanggil.
  berdampingan  klaim dicoba dan bedanya dicatat, tetapi petugas tidak pernah
                ditahan olehnya.
  api           tanpa klaim yang sah, penerimaan tidak disimpan.

Janji yang dijaga: paling buruk tiketnya TERTAHAN sebentar, tidak pernah
tercatat dua kali. Klaim dilepas hanya sesudah dibuktikan, di bawah kunci
tiket, bahwa tak ada penerimaan yang memakainya.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import timedelta

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import database
from app.config import settings
from app.models.klaim_tiket import (DILEPAS, DIMINTA, DIPEGANG, DITOLAK, HIDUP, MELEPAS, MENCATAT, SELESAI, SELISIH,
                                    KlaimTiket)
from app.services import klien_timbangan as tf

log = logging.getLogger(__name__)

LANGSUNG, BERDAMPINGAN, API = "langsung", "berdampingan", "api"
#: Penerimaan yang gagal sesudah klaim (isian salah, layar ditutup) diberi
#: waktu dicoba lagi dengan klaim yang sama sebelum tiketnya dilepas.
TENGGANG = timedelta(minutes=2)
#: Batas petugas menunggu saat klaim baru dicoba berdampingan.
SABAR = 4.0

PUTUS = ("Pos Timbang belum bisa dihubungi, jadi penerimaan ini BELUM dicatat. Coba lagi sebentar. "
         "Jangan mencatatnya lewat Penerimaan manual: truk ini punya tiket.")
BERUBAH = "Tiket ini sedang diperbarui. Penerimaan belum dicatat; buka lagi tiketnya lalu simpan ulang."


class BelumPasti(Exception):
    """Klaim belum didapat dan sebabnya bukan putusan atas tiket: coba lagi."""


_KUNCI_TIKET = text("SELECT id FROM timbangan_transaksi WHERE id = :tid FOR UPDATE")


async def _pemakai_kini(db: AsyncSession, tid: int):
    from app.penggilingan.gudang1.services.timbang_link import _SQL_PEMAKAI_TIKET
    return (await db.execute(_SQL_PEMAKAI_TIKET, {"tid": tid})).first()


async def _sudah_dicatat(tid: int) -> bool:
    """Rekan keburu menyimpannya. Pemeriksaan lama menyebut siapa dan kapan."""
    async with database.SessionLocal() as db:
        return await _pemakai_kini(db, tid) is not None


async def _hidup(db: AsyncSession, tid: int) -> KlaimTiket | None:
    return await db.scalar(select(KlaimTiket).where(KlaimTiket.tiket_id == tid, KlaimTiket.status.in_(HIDUP))
                           .execution_options(populate_existing=True))


async def _ubah(kunci: str, dari: tuple[str, ...], **nilai) -> bool:
    async with database.SessionLocal() as db:
        n = (await db.execute(update(KlaimTiket).where(KlaimTiket.kunci == kunci, KlaimTiket.status.in_(dari))
                              .values(diubah=func.now(), **nilai))).rowcount
        await db.commit()
        return bool(n)


# ── Sebelum penerimaan disimpan ──────────────────────────────────────────

async def _siapkan(tid: int, pemakai: str) -> str | None:
    """Kunci klaim kali ini: melanjutkan yang ada, atau baru.

    → None bila tiketnya ternyata sudah dicatat orang lain.
    """
    for _ in range(3):
        async with database.SessionLocal() as db:
            ada = await _hidup(db, tid)
            if ada is None:
                kunci = str(uuid.uuid4())
                # Dicatat SEBELUM TeraFlow dipanggil. Bila prosesnya mati di
                # tengah jalan, klaim yang terlanjur dibuat di sana tetap ada
                # yang mengingat untuk melepasnya.
                baru = await db.scalar(insert(KlaimTiket).values(kunci=kunci, tiket_id=tid, pemakai=pemakai,
                                                                 status=DIMINTA)
                                       .on_conflict_do_nothing().returning(KlaimTiket.kunci))
                await db.commit()
                if baru:
                    return baru
                continue
            if ada.status in (DIMINTA, DIPEGANG) and ada.pemakai == pemakai:
                return ada.kunci
        # Sisa pencatatan sebelumnya (dibatalkan, atau tadinya mau ditolak)
        # belum sampai ke TeraFlow. Selesaikan dulu, baru mulai yang baru.
        if not await bereskan(ada.kunci, paksa=True):
            raise BelumPasti(PUTUS)
        if await _sudah_dicatat(tid):
            return None
    raise BelumPasti(BERUBAH)


async def pegang(tid: int, pemakai: str) -> None:
    """Dapatkan klaim, atau jelaskan kenapa tidak.

    → `tf.DitolakTimbangan` bila tiketnya memang tak boleh dipakai,
    `BelumPasti` bila jawabannya belum diketahui. Dipanggil sebelum transaksi
    penerimaan mengunci tiket: TeraFlow mengunci baris yang sama.
    """
    for sisa in (1, 0):
        kunci = await _siapkan(tid, pemakai)
        if kunci is None:
            return
        try:
            versi = (await tf.baca(tid))["versi"]
            jawab = await tf.ajukan(tid, kunci=kunci, pemakai=pemakai, versi=versi)
        except tf.TimbanganTakTerjangkau as e:
            log.warning("Klaim tiket %s belum terjawab: %s", tid, e)
            raise BelumPasti(PUTUS) from e
        except tf.DitolakTimbangan as e:
            if e.kode == "VERSI_BERUBAH" and sisa:
                continue
            if e.kode in ("VERSI_BERUBAH", "TIKET_SIBUK"):
                raise BelumPasti(BERUBAH) from e
            await _ubah(kunci, (DIMINTA, DIPEGANG), status=DITOLAK, galat=e.pesan)
            if e.kode in ("KLAIM_DILEPAS", "KUNCI_DIPAKAI") and sisa:
                continue
            if e.kode == "SUDAH_DIPAKAI" and sisa and await _klaim_yatim(e.rincian.get("klaim") or {}):
                continue
            raise
        if not await _ubah(kunci, (DIMINTA, DIPEGANG), status=DIPEGANG, versi_tiket=jawab["versi"], galat=None) \
                and not await _sudah_dicatat(tid):
            raise BelumPasti(BERUBAH)
        return


async def _klaim_yatim(klaim: dict) -> bool:
    """Lepaskan klaim milik kita sendiri yang sudah kita anggap selesai.

    Bisa terjadi bila permintaan klaim tiba di TeraFlow SESUDAH kita
    menyerah dan melepasnya. Tanpa ini tiketnya tertahan selamanya.
    """
    async with database.SessionLocal() as db:
        k = await db.get(KlaimTiket, str(klaim.get("kunci") or ""))
        if k is None or k.status not in (DILEPAS, DITOLAK):
            return False
    try:
        await tf.lepas(k.kunci, "Klaim tertinggal; tidak ada penerimaan yang memakainya")
    except (tf.TimbanganTakTerjangkau, tf.DitolakTimbangan):
        return False
    return True


async def sebelum(db: AsyncSession, tid: int, pemakai: str) -> str | None:
    """Pintu dari `kunci_tiket_untuk_ditaut`. → galat berdampingan, atau None.

    Dalam mode `api` penolakannya dilempar; `berdampingan` mengembalikannya
    sebagai teks untuk dicatat bila penerimaannya ternyata tetap jadi.
    """
    if settings.klaim_masuk == LANGSUNG:
        return None
    from app.services import mode_timbang
    # Integrasi mati atau tiketnya memang sudah dipakai: pemeriksaan lama di
    # bawah sudah punya jawaban yang lebih jelas daripada TeraFlow.
    if await mode_timbang.mandiri(db) or await _pemakai_kini(db, tid) is not None:
        return None
    if settings.klaim_masuk == API:
        await pegang(tid, pemakai)
        return None
    try:
        await asyncio.wait_for(pegang(tid, pemakai), SABAR)
    except tf.DitolakTimbangan as e:
        return f"{e.kode}: {e.pesan}"
    except (BelumPasti, asyncio.TimeoutError):
        return "TeraFlow tidak terjangkau"
    except Exception as e:  # noqa: BLE001
        log.exception("Klaim berdampingan tiket %s gagal", tid)
        return type(e).__name__
    return None


async def sahkan(db: AsyncSession, tid: int, pemakai: str, galat: str | None) -> None:
    """Dalam transaksi penerimaan, sesudah tiketnya terkunci dan terbukti bebas."""
    if settings.klaim_masuk == LANGSUNG:
        return
    from app.services import mode_timbang
    if await mode_timbang.mandiri(db):
        return
    n = (await db.execute(update(KlaimTiket).where(
        KlaimTiket.tiket_id == tid, KlaimTiket.status == DIPEGANG, KlaimTiket.pemakai == pemakai)
        .values(status=MENCATAT, diubah=func.now(), coba_lagi=func.now()))).rowcount
    if n:
        return
    if settings.klaim_masuk == API:
        # Pekerja latar keburu melepasnya. Menyimpan sekarang berarti
        # menyimpan tanpa klaim.
        raise BelumPasti(BERUBAH)
    if await _hidup(db, tid) is not None:
        return  # permintaannya belum terjawab; pekerja latar yang menuntaskan
    db.add(KlaimTiket(kunci=str(uuid.uuid4()), tiket_id=tid, pemakai=pemakai, status=SELISIH,
                      galat=galat or "Klaim tidak didapat"))
    await db.flush()


async def dibatalkan(db: AsyncSession, tid: int | None) -> None:
    """Dalam transaksi pembatalan penerimaan: tiketnya harus dilepas.

    Tidak melihat mode: klaim yang dibuat kemarin tetap harus dilepas walau
    caranya hari ini sudah dikembalikan ke `langsung`.
    """
    if tid is not None:
        await db.execute(update(KlaimTiket).where(
            KlaimTiket.tiket_id == tid, KlaimTiket.status.in_((MENCATAT, SELESAI)))
            .values(status=MELEPAS, diubah=func.now(), coba_lagi=func.now(), percobaan=0))


# ── Sesudahnya: menyampaikan hasilnya ke TeraFlow ────────────────────────

async def _putuskan(kunci: str, *, paksa: bool) -> tuple[str, str | None, int] | None:
    """Tentukan dari KENYATAAN apakah klaim ini dipastikan atau dilepas."""
    async with database.SessionLocal() as db:
        k = await db.get(KlaimTiket, kunci)
        if k is None:
            return None
        tid = k.tiket_id
        # Tiket dulu, klaim kemudian: urutan yang sama dengan penerimaan.
        await db.execute(_KUNCI_TIKET, {"tid": tid})
        k = await db.scalar(select(KlaimTiket).where(KlaimTiket.kunci == kunci).with_for_update()
                            .execution_options(populate_existing=True))
        if k.status not in HIDUP or (k.status == SELESAI and not paksa):
            return None
        if k.status in (DIMINTA, DIPEGANG) and not paksa:
            tua = await db.scalar(select(KlaimTiket.diubah < func.now() - TENGGANG).where(KlaimTiket.kunci == kunci))
            if not tua:
                return None
        if k.status != MELEPAS:
            pakai = await _pemakai_kini(db, tid)
            if pakai is not None:
                k.acuan = str(pakai.kode_batch or "tanpa kode")[:64]
            k.status = MELEPAS if pakai is None else MENCATAT
        hasil = (k.status, k.acuan, tid)
        k.diubah = func.now()
        await db.commit()
        return hasil


async def bereskan(kunci: str, *, paksa: bool = False) -> bool:
    """Sampaikan satu klaim. → False bila belum terjawab dan perlu diulang."""
    putusan = await _putuskan(kunci, paksa=paksa)
    if putusan is None:
        return True
    status, acuan, tid = putusan
    try:
        if status == MENCATAT:
            await tf.tercatat(kunci, acuan)
        else:
            try:
                await tf.lepas(kunci, "Penerimaan tidak jadi atau dibatalkan di PadiFlow")
            except tf.DitolakTimbangan as e:
                # Permintaan klaimnya dulu tak pernah sampai; tak ada yang dilepas.
                if e.kode != "KLAIM_TIDAK_ADA":
                    raise
    except (tf.TimbanganTakTerjangkau, tf.DitolakTimbangan) as e:
        if isinstance(e, tf.DitolakTimbangan):
            log.error("TeraFlow menolak penyelesaian klaim tiket %s (%s): %s", tid, status, e.kode)
            if status == MENCATAT and e.kode in ("KLAIM_TIDAK_ADA", "KLAIM_DILEPAS"):
                # Mengulang tak akan mengubah jawabannya. Stoknya sah, hanya
                # klaimnya yang tak ada; ditandai supaya terlihat.
                await _ubah(kunci, (status,), status=SELISIH, acuan=acuan, galat=f"{e.kode}: {e.pesan}")
                return True
        # Menjauh pelan-pelan sampai satu jam, supaya gangguan panjang tidak
        # berubah menjadi hujan permintaan.
        await _ubah(kunci, (status,), percobaan=KlaimTiket.percobaan + 1, galat=str(e)[:500],
                    coba_lagi=func.now() + func.make_interval(0, 0, 0, 0, 0, 0, func.least(
                        3600, 10 * func.power(2, func.least(KlaimTiket.percobaan, 9)))))
        return False
    await _ubah(kunci, (status,), status=SELESAI if status == MENCATAT else DILEPAS, acuan=acuan, galat=None,
                percobaan=0)
    return True


async def sekali() -> None:
    async with database.SessionLocal() as db:
        kunci = list((await db.scalars(select(KlaimTiket.kunci).where(
            KlaimTiket.status.in_((DIMINTA, DIPEGANG, MENCATAT, MELEPAS)), KlaimTiket.coba_lagi <= func.now(),
            (KlaimTiket.status.in_((MENCATAT, MELEPAS))) | (KlaimTiket.diubah < func.now() - TENGGANG))
            .order_by(KlaimTiket.coba_lagi).limit(50))).all())
    for k in kunci:
        try:
            await bereskan(k)
        except Exception:
            log.exception("Penyelesaian klaim %s gagal; diulang nanti", k)


async def jalankan() -> None:
    while True:
        try:
            if tf.terkonfigurasi():
                await sekali()
        except Exception:
            log.exception("Pekerja klaim tiket gagal membaca antrean.")
        await asyncio.sleep(10)


async def ringkasan() -> str:
    """Untuk `/health`: jumlah saja, tanpa kode tiket."""
    async with database.SessionLocal() as db:
        n = dict((await db.execute(select(KlaimTiket.status, func.count()).group_by(KlaimTiket.status))).all())
        macet = await db.scalar(select(func.count()).where(KlaimTiket.status.in_((MENCATAT, MELEPAS)),
                                                           KlaimTiket.percobaan >= 5))
    return (f"{settings.klaim_masuk}; selesai={n.get(SELESAI, 0)}; "
            f"tertunda={sum(n.get(s, 0) for s in (DIMINTA, DIPEGANG, MENCATAT, MELEPAS))}; "
            f"macet={macet}; selisih={n.get(SELISIH, 0)}")
