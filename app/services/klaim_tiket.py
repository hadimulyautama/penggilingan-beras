"""Klaim tiket timbang: satu truk, satu catatan stok, di alur mana pun.

Kunci baris tiket di basis data bersama hanya menjaga selama basis datanya
bersama. Klaim menjaga sesudahnya. Kunci baris itu TETAP dipakai di sini:
sesudah dipisah ia mengunci salinan tiket milik PadiFlow, dan tetap
mengurutkan dua petugas PadiFlow yang menekan simpan bersamaan.

Berlaku untuk Barang Masuk, Barang Keluar, dan Retur. Transfer PK dan siklus
muat tidak mengajukan: tiketnya dibuat TeraFlow khusus untuk perjalanan itu,
jadi tak ada yang bisa memperebutkannya. Pemakaiannya tetap dilaporkan.

Tiga cara (`KLAIM_MASUK`), satu per layanan sehingga satu per perusahaan:

  langsung      klaim tidak diajukan lebih dulu; pemakaiannya dilaporkan
                sesudahnya.
  berdampingan  klaim dicoba dan bedanya dicatat, tetapi petugas tidak pernah
                ditahan olehnya.
  api           tanpa klaim yang sah, catatannya tidak disimpan.

Janji yang dijaga: paling buruk tiketnya TERTAHAN sebentar, tidak pernah
tercatat dua kali. Klaim dilepas hanya sesudah dibuktikan, di bawah kunci
tiket, bahwa tak ada catatan yang memakainya (`pemakaian_tiket`).
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import timedelta

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app import database
from app.config import settings
from app.models.klaim_tiket import (DILEPAS, DIMINTA, DIPEGANG, DITOLAK, HIDUP, MELEPAS, MENCATAT, SELESAI, SELISIH,
                                    KlaimTiket, SambunganTeraflow)
from app.services import klien_timbangan as tf
from app.services import pelaku_kini, pemakaian_tiket

log = logging.getLogger(__name__)

LANGSUNG, BERDAMPINGAN, API = "langsung", "berdampingan", "api"
#: Penerimaan yang gagal sesudah klaim (isian salah, layar ditutup) diberi
#: waktu dicoba lagi dengan klaim yang sama sebelum tiketnya dilepas.
TENGGANG = timedelta(minutes=2)
#: Batas petugas menunggu saat klaim baru dicoba berdampingan.
SABAR = 4.0

MASUK = ("penerimaan", "penolakan")
PUTUS = ("Pos Timbang belum bisa dihubungi, jadi penerimaan ini BELUM dicatat. Coba lagi sebentar. "
         "Jangan mencatatnya lewat Penerimaan manual: truk ini punya tiket.")
PUTUS_LAIN = "Pos Timbang belum bisa dihubungi, jadi perubahan ini BELUM disimpan. Coba lagi sebentar."
BERUBAH = "Tiket ini sedang diperbarui, jadi belum disimpan. Buka lagi tiketnya lalu simpan ulang."

#: Laporan sekali kirim, dan jeda memeriksa ulang seluruh pemakaian.
SEKALI, JEDA, JEDA_ARSIP, JEDA_YATIM = 100, 10.0, 6 * 3600.0, 600.0


class BelumPasti(Exception):
    """Klaim belum didapat dan sebabnya bukan putusan atas tiket: coba lagi."""


_KUNCI_TIKET = text("SELECT id FROM timbangan_transaksi WHERE id = :tid FOR UPDATE")


def _putus(pemakai: str) -> str:
    return PUTUS if pemakai in MASUK else PUTUS_LAIN


async def _sudah_dicatat(tid: int) -> bool:
    """Rekan keburu menyimpannya. Pemeriksaan lama menyebut siapa dan kapan."""
    async with database.SessionLocal() as db:
        return await pemakaian_tiket.baca(db, tid) is not None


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

def _kolom_pelaku() -> dict:
    p = pelaku_kini.baca()
    return {"pelaku_id": p["id"], "pelaku_nama": p["nama"]} if p else {}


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
                                                                 status=DIMINTA, **_kolom_pelaku())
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
            raise BelumPasti(_putus(pemakai))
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
            isi = await tf.baca(tid)
            jawab = await tf.ajukan(tid, kunci=kunci, pemakai=pemakai, versi=isi["versi"], pelaku=pelaku_kini.baca())
        except tf.TimbanganTakTerjangkau as e:
            log.warning("Klaim tiket %s belum terjawab: %s", tid, e)
            raise BelumPasti(_putus(pemakai)) from e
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
        # Sesudah diklaim, tiketnya tak bisa lagi dibatalkan; yang disimpan
        # harus memakai bobotnya yang sekarang, bukan salinan dua detik lalu.
        from app.services.salinan import layanan as salinan
        try:
            cocok = await salinan.segarkan_tiket(tid, isi.get("tiket") or {})
        except Exception as e:
            log.warning("Salinan tiket %s belum disegarkan: %s", tid, e)
            raise BelumPasti(_putus(pemakai)) from e
        if not cocok:
            raise BelumPasti(BERUBAH)
        return


def _baris_lepas(kunci: str, tid: int, pemakai: str) -> dict:
    return {"kunci": kunci, "tiket_id": tid, "pemakai": pemakai, "keadaan": "dilepas",
            "alasan": "Tidak jadi dipakai atau dibatalkan di PadiFlow"}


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
        hasil = await tf.laporkan([_baris_lepas(k.kunci, k.tiket_id, k.pemakai)])
    except (tf.TimbanganTakTerjangkau, tf.DitolakTimbangan):
        return False
    return hasil["hasil"].get(k.kunci) == "ok"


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
    if await mode_timbang.mandiri(db) or await pemakaian_tiket.baca(db, tid) is not None:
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
    """Dalam transaksi catatannya, sesudah tiketnya terkunci dan terbukti bebas."""
    if settings.klaim_masuk == LANGSUNG:
        return
    from app.services import mode_timbang
    if await mode_timbang.mandiri(db):
        return
    n = (await db.execute(update(KlaimTiket).where(
        KlaimTiket.tiket_id == tid, KlaimTiket.status == DIPEGANG, KlaimTiket.pemakai == pemakai)
        .values(status=MENCATAT, diubah=func.now(), coba_lagi=func.now()))).rowcount
    if n:
        _susulkan(db, tid)
        return
    if settings.klaim_masuk == API:
        # Pekerja latar keburu melepasnya. Menyimpan sekarang berarti
        # menyimpan tanpa klaim.
        raise BelumPasti(BERUBAH)
    if await _hidup(db, tid) is not None:
        return  # permintaannya belum terjawab; pekerja latar yang menuntaskan
    db.add(KlaimTiket(kunci=str(uuid.uuid4()), tiket_id=tid, pemakai=pemakai, status=SELISIH,
                      galat=galat or "Klaim tidak didapat", **_kolom_pelaku()))
    await db.flush()


async def ikat(db: AsyncSession, tid: int, pemakai: str, galat: type[Exception] = ValueError) -> None:
    """Pintu Barang Keluar dan Retur, tepat sebelum tiketnya dikunci dan ditautkan.

    Tiket yang sudah tertaut dilewati: menyimpan ulang pengajuan yang sama
    sah, dan pemanggilnya punya pesan sendiri untuk tiket milik catatan lain.
    """
    if settings.klaim_masuk == LANGSUNG or await pemakaian_tiket.baca(db, tid) is not None:
        return
    try:
        sebab = await sebelum(db, tid, pemakai)
        await db.execute(_KUNCI_TIKET, {"tid": tid})
        await sahkan(db, tid, pemakai, sebab)
    except BelumPasti as e:
        raise galat(str(e)) from e
    except tf.DitolakTimbangan as e:
        raise galat(e.pesan) from e


async def suruh(db: AsyncSession, tid: int, pemakai: str, perintah: dict) -> None:
    """Titipkan perubahan tiket milik TeraFlow pada klaimnya, dalam transaksi yang sama."""
    nilai = dict(perintah=perintah, status=MENCATAT, coba_lagi=func.now(), diubah=func.now())
    n = (await db.execute(update(KlaimTiket).where(KlaimTiket.tiket_id == tid, KlaimTiket.status.in_(HIDUP))
                          .values(**nilai))).rowcount
    if not n:
        await db.execute(insert(KlaimTiket).values(kunci=str(uuid.uuid4()), tiket_id=tid, pemakai=pemakai,
                                                   **_kolom_pelaku(), **nilai).on_conflict_do_nothing())
    _susulkan(db, tid)


async def dibatalkan(db: AsyncSession, tid: int | None) -> None:
    """Dalam transaksi pembatalan: tiketnya harus dilepas.

    Tidak melihat mode: klaim yang dibuat kemarin tetap harus dilepas walau
    caranya hari ini sudah dikembalikan ke `langsung`.
    """
    if tid is not None:
        await db.execute(update(KlaimTiket).where(
            KlaimTiket.tiket_id == tid, KlaimTiket.status.in_((MENCATAT, SELESAI)))
            .values(status=MELEPAS, diubah=func.now(), coba_lagi=func.now(), percobaan=0))
        _susulkan(db, tid)


# ── Sesudahnya: menyampaikan kenyataannya ke TeraFlow ────────────────────

async def _putuskan(kunci: str, *, paksa: bool) -> dict | None:
    """Baris laporan satu klaim, ditentukan dari KENYATAAN: masih dipakai atau dilepas."""
    async with database.SessionLocal() as db:
        k = await db.get(KlaimTiket, kunci)
        if k is None:
            return None
        tid = k.tiket_id
        # Tiket dulu, klaim kemudian: urutan yang sama dengan pencatatannya.
        await db.execute(_KUNCI_TIKET, {"tid": tid})
        k = await db.scalar(select(KlaimTiket).where(KlaimTiket.kunci == kunci).with_for_update()
                            .execution_options(populate_existing=True))
        if k.status not in HIDUP or (k.status == SELESAI and not paksa):
            return None
        if k.status in (DIMINTA, DIPEGANG) and not paksa:
            tua = await db.scalar(select(KlaimTiket.diubah < func.now() - TENGGANG).where(KlaimTiket.kunci == kunci))
            if not tua:
                return None
        pakai = None if k.status == MELEPAS else await pemakaian_tiket.baca(db, tid)
        k.status, k.diubah = MELEPAS if pakai is None else MENCATAT, func.now()
        if pakai is None:
            baris = _baris_lepas(kunci, tid, k.pemakai)
        else:
            k.pemakai, k.acuan = pakai.pemakai, pakai.acuan
            if k.pelaku_id is None:
                k.pelaku_id, k.pelaku_nama = pakai.pelaku_id, (pakai.pelaku or "")[:120] or None
            baris = {"kunci": kunci, "tiket_id": tid, "pemakai": pakai.pemakai, "keadaan": pakai.keadaan,
                     "acuan": pakai.acuan, "rincian": {**(pakai.rincian or {}), **(k.perintah or {})}, "_sidik": pakai.sidik,
                     **({"pelaku": {"id": k.pelaku_id, "nama": k.pelaku_nama}} if k.pelaku_id else {})}
        await db.commit()
        return baris


async def _tunda(kunci: str, status: str, sebab: str) -> None:
    # Menjauh pelan-pelan sampai satu jam, supaya gangguan panjang tidak
    # berubah menjadi hujan permintaan.
    await _ubah(kunci, (status,), percobaan=KlaimTiket.percobaan + 1, galat=sebab[:500],
                coba_lagi=func.now() + func.make_interval(0, 0, 0, 0, 0, 0, func.least(
                    3600, 10 * func.power(2, func.least(KlaimTiket.percobaan, 9)))))


async def sampaikan(daftar: list[str], *, paksa: bool = False) -> bool:
    """Laporkan beberapa klaim sekaligus. → False bila ada yang harus diulang."""
    baris = []
    for kunci in daftar:
        try:
            if (b := await _putuskan(kunci, paksa=paksa)) is not None:
                baris.append(b)
        except Exception:
            log.exception("Klaim %s belum bisa dinilai; diulang nanti", kunci)
            await _ubah(kunci, HIDUP, coba_lagi=func.now() + timedelta(minutes=1))
    if not baris:
        return True
    try:
        hasil = (await tf.laporkan([{n: v for n, v in b.items() if n != "_sidik"} for b in baris]))["hasil"]
    except (tf.TimbanganTakTerjangkau, tf.DitolakTimbangan) as e:
        hasil = dict.fromkeys((b["kunci"] for b in baris), str(e) or "tidak terjawab")
    beres = True
    for b in baris:
        kunci, jawab, lepas = b["kunci"], hasil.get(b["kunci"]), b["keadaan"] == "dilepas"
        dari = MELEPAS if lepas else MENCATAT
        if jawab == "ok" or (lepas and jawab == "tiket_tidak_ada"):
            await _ubah(kunci, (dari,), status=DILEPAS if lepas else SELESAI, sidik=b.get("_sidik"), galat=None,
                        percobaan=0)
            continue
        beres = False
        if jawab == "bentrok":
            K.yatim_pada = 0  # mungkin klaim lama yang tak lagi kita kenal
        if jawab != "sibuk":
            log.warning("Laporan klaim tiket %s (%s) belum diterima: %s", b["tiket_id"], dari, jawab)
        await _tunda(kunci, dari, str(jawab))
    return beres


#: Dimatikan uji yang menghitung sendiri kapan laporannya dikirim.
SEGERA = True


def _susulkan(db: AsyncSession, tid: int) -> None:
    """Begitu transaksi ini tersimpan, sampaikan langsung ke TeraFlow.

    Pos timbang tidak perlu menunggu putaran pekerja latar untuk melihat
    pelanggan, barang curah, atau tiket yang baru dilepas. Gagal tidak
    apa-apa: statusnya tetap tertunda dan pekerja latar yang menuntaskan.
    """
    if SEGERA and tf.terkonfigurasi():
        from app.services.salinan.layanan import sesudah_simpan
        sesudah_simpan(db, lambda: _segera(tid))


async def _segera(tid: int) -> None:
    async with database.SessionLocal() as db:
        kunci = list((await db.scalars(select(KlaimTiket.kunci).where(
            KlaimTiket.tiket_id == tid, KlaimTiket.status.in_((MENCATAT, MELEPAS))))).all())
    if kunci:
        await sampaikan(kunci)


async def bereskan(kunci: str, *, paksa: bool = False) -> bool:
    return await sampaikan([kunci], paksa=paksa)


class Keadaan:
    """Ingatan pekerja latar di proses ini; hilang saat dinyalakan ulang, dan itu tak apa."""
    arsip_pada = yatim_pada = 0.0


K = Keadaan()


async def selaraskan(*, arsip: bool = False) -> None:
    """Samakan daftar klaim dengan pemakaian yang sebenarnya.

    Inilah yang membuat tiket lama, tautan yang dilepas, dan pencatatan tanpa
    klaim (cara `langsung`) ikut sampai ke TeraFlow tanpa kait di tiap layar.
    """
    pakai = pemakaian_tiket.susun(arsip=arsip)
    async with database.SessionLocal() as db:
        # Postgres tak punya statistik atas `pakai` dan memilih nested loop.
        await db.execute(text("SET LOCAL enable_nestloop = off"))
        await db.execute(text("SET LOCAL statement_timeout = '30s'"))
        await db.execute(text(pakai + """
            INSERT INTO klaim_tiket (kunci, tiket_id, pemakai, status, acuan)
            SELECT gen_random_uuid()::text, p.tid, p.pemakai, 'mencatat', p.acuan FROM pakai p
             WHERE NOT EXISTS (SELECT 1 FROM klaim_tiket k WHERE k.tiket_id = p.tid
                AND k.status IN ('diminta','dipegang','mencatat','selesai','melepas'))
            ON CONFLICT DO NOTHING"""))
        await db.execute(text(pakai + """
            UPDATE klaim_tiket k SET status = 'mencatat', coba_lagi = now(), percobaan = 0
              FROM pakai p WHERE p.tid = k.tiket_id AND k.status = 'selesai' AND k.sidik IS DISTINCT FROM p.sidik
               AND k.acuan IS DISTINCT FROM 'arsip penerimaan produk'"""))
        # Tautannya hilang. Bukti penerimaan produk bisa tinggal di arsip, jadi
        # yang memutuskan tetap pemeriksaan per tiket di `_putuskan`.
        await db.execute(text(pakai + """
            UPDATE klaim_tiket k SET status = 'mencatat', coba_lagi = now(), percobaan = 0
             WHERE k.status = 'selesai' AND k.acuan IS DISTINCT FROM 'arsip penerimaan produk'
               AND NOT EXISTS (SELECT 1 FROM pakai p WHERE p.tid = k.tiket_id)"""))
        await db.commit()


async def _lepas_yatim() -> None:
    """Klaim yang hidup di TeraFlow tetapi tidak dikenal di sini.

    Daftar TeraFlow dibaca LEBIH DULU: klaim selalu ditulis di sini sebelum
    diajukan, jadi yang ada di sana dan tak ada di sini memang tertinggal.
    """
    sesudah = ""
    while daftar := await tf.daftar_hidup(sesudah):
        sesudah = daftar[-1]["kunci"]
        async with database.SessionLocal() as db:
            kenal = set((await db.scalars(select(KlaimTiket.kunci).where(
                KlaimTiket.kunci.in_([d["kunci"] for d in daftar]), KlaimTiket.status.in_(HIDUP)))).all())
        yatim = [_baris_lepas(d["kunci"], d["tiket_id"], d["pemakai"]) for d in daftar if d["kunci"] not in kenal]
        for i in range(0, len(yatim), SEKALI):
            log.warning("Melepas %d klaim yang tertinggal di TeraFlow", len(yatim[i:i + SEKALI]))
            await tf.laporkan(yatim[i:i + SEKALI])


async def _cocokkan() -> None:
    """Bila semuanya sudah tersampaikan, minta TeraFlow membandingkan jumlahnya.

    Hanya dalam cara `api`: di cara lain pemakaian bisa tercatat sebelum
    TeraFlow tahu, jadi penjaganya belum boleh bersandar pada klaim.
    """
    if settings.klaim_masuk != API:
        return
    async with database.SessionLocal() as db:
        n = dict((await db.execute(select(KlaimTiket.status, func.count()).group_by(KlaimTiket.status))).all())
    if any(n.get(s) for s in (DIMINTA, MENCATAT, MELEPAS)):
        return
    jawab = await tf.laporkan([], hidup=n.get(DIPEGANG, 0) + n.get(SELESAI, 0))
    if not jawab.get("cocok"):
        K.yatim_pada = 0


async def sekali() -> None:
    while True:
        async with database.SessionLocal() as db:
            kunci = list((await db.scalars(select(KlaimTiket.kunci).where(
                KlaimTiket.status.in_((DIMINTA, DIPEGANG, MENCATAT, MELEPAS)), KlaimTiket.coba_lagi <= func.now(),
                (KlaimTiket.status.in_((MENCATAT, MELEPAS))) | (KlaimTiket.diubah < func.now() - TENGGANG))
                .order_by(KlaimTiket.coba_lagi).limit(SEKALI))).all())
        if not kunci or not await sampaikan(kunci) or len(kunci) < SEKALI:
            return


async def putaran() -> None:
    """Satu putaran pekerja latar."""
    kini = time.monotonic()
    try:
        s = await tf.sambungan()
        keadaan = f"ok; penjaga={s['penjaga']}; basis-teraflow={s['basis']}"
    except tf.TimbanganTakTerjangkau as e:
        keadaan = "putus-" + str(e).replace(" ", "-")[:40]
    except Exception as e:  # noqa: BLE001 — jenisnya saja; laporannya tetap jalan
        log.exception("Jawaban sambungan TeraFlow tidak dikenal")
        keadaan = f"galat-{type(e).__name__}"
    async with database.SessionLocal() as db:
        await db.execute(insert(SambunganTeraflow).values(nama="keadaan", nilai=keadaan, waktu=func.now())
                         .on_conflict_do_update(index_elements=["nama"], set_={"nilai": keadaan, "waktu": func.now()}))
        await db.commit()
    arsip = not K.arsip_pada or kini - K.arsip_pada >= JEDA_ARSIP
    await selaraskan(arsip=arsip)
    if arsip:
        K.arsip_pada = kini
    await sekali()
    if not keadaan.startswith("ok"):
        return
    if not K.yatim_pada or kini - K.yatim_pada >= JEDA_YATIM:
        await _lepas_yatim()
        K.yatim_pada = kini
    await _cocokkan()


async def jalankan() -> None:
    while True:
        try:
            if tf.terkonfigurasi():
                await putaran()
        except Exception:
            log.exception("Pekerja klaim tiket gagal; dicoba lagi.")
        await asyncio.sleep(JEDA)


#: Sidik basis data ini, dihitung sama persis dengan `identitas_basis` di
#: TeraFlow. Dua sidik yang berbeda membuktikan basis datanya terpisah.
_BASIS = text("""
    SELECT left(encode(sha256(convert_to(system_identifier::text || '/' ||
           (SELECT oid FROM pg_database WHERE datname = current_database()), 'UTF8')), 'hex'), 12)
      FROM pg_control_system()""")


async def ringkasan() -> str:
    """Untuk `/health`: jumlah saja, tanpa kode tiket."""
    async with database.SessionLocal() as db:
        n = dict((await db.execute(select(KlaimTiket.status, func.count()).group_by(KlaimTiket.status))).all())
        macet = await db.scalar(select(func.count()).where(KlaimTiket.status.in_((MENCATAT, MELEPAS)),
                                                           KlaimTiket.percobaan >= 5))
        basis = await db.scalar(_BASIS)
        s = await db.scalar(select(SambunganTeraflow.nilai).where(
            SambunganTeraflow.nama == "keadaan", SambunganTeraflow.waktu > func.now() - timedelta(minutes=2)))
    return (f"{settings.klaim_masuk}; selesai={n.get(SELESAI, 0)}; "
            f"tertunda={sum(n.get(s, 0) for s in (DIMINTA, DIPEGANG, MENCATAT, MELEPAS))}; "
            f"macet={macet}; selisih={n.get(SELISIH, 0)}; "
            f"basis-padiflow={basis}; sambungan={s or _sebab_diam()}")


def _sebab_diam() -> str:
    # Tanpa ini, variabel yang lupa disetel terlihat sama dengan pekerja rusak.
    kurang = tf.belum_disetel()
    return "belum-disetel-" + "+".join(kurang) if kurang else "pekerja-diam"
