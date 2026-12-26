"""Masuk dan ganti sandi di PadiFlow, dengan Console sebagai pemeriksa sandi.

Selama peralihan hash lama di PadiFlow masih hidup, untuk tiga keadaan:
- akunnya belum dihubungkan ke Console, atau Console belum menyimpan sandinya
  (sandi yang terbukti benar langsung didaftarkan ke Console);
- Console tak terjangkau;
- sandinya baru berubah di sisi ini: disetel ulang Super Admin, diganti lewat
  TeraFlow, atau dipulihkan lewat tautan. Sandi baru itu yang berlaku dan
  Console menyusul pada login berikutnya.

Keadaan ketiga dikenali dari SIDIK: sidik hash lokal yang terakhir disamakan
dengan Console. Dengan begitu setiap jalan yang mengubah `password_hash`,
termasuk yang ditulis kelak, tertangkap tanpa harus ingat memberi tahu Console.

Sidik hanya ditulis SESUDAH Console menerima sandinya, jadi keberadaannya
adalah bukti bahwa Console mengizinkan sandi akun ini disetel dari PadiFlow.
Penyamaan yang gagal tidak mengubah apa pun. Akun yang sandinya milik Console
(pemilik) bertanda `console:`; sandi lokalnya tak pernah mengalahkan Console,
dan saat Console mati hanya berlaku selama belum diubah siapa pun.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SetelanPabrik
from app.services import masuk_console as mc
from hmu_identitas import masuk as identitas
from hmu_identitas import sandi as S
from hmu_identitas.masuk import PESAN_NONAKTIF, PESAN_SALAH, Tolak
from hmu_identitas.model import Akun

log = logging.getLogger(__name__)

AWALAN = "sandi_console:"
MILIK_CONSOLE = "console:"
CABUT = "Akses Anda ke PadiFlow sudah dicabut. Hubungi Super Admin."
TAHAN = "Terlalu banyak percobaan pada akun ini. Coba lagi 5 menit lagi."
PUTUS = "Console sedang tidak terjangkau, jadi akun ini belum bisa diperiksa. Coba lagi sebentar."
DI_CONSOLE = "Kata sandi akun ini diatur di Console dan tidak bisa disetel ulang dari PadiFlow."
TUNDA = "Kata sandi belum bisa diganti karena Console sedang tidak terjangkau. Coba lagi sebentar."


@dataclass(frozen=True)
class Masuk:
    akun: Akun
    akses: mc.Akses | None = None


def _sidik(hash_lokal: str) -> str:
    return hashlib.sha256(("console:" + hash_lokal).encode()).hexdigest()


async def _baca_sidik(db: AsyncSession, akun_id: int) -> str | None:
    return await db.scalar(select(SetelanPabrik.nilai).where(SetelanPabrik.kunci == f"{AWALAN}{akun_id}"))


async def _tulis_sidik(db: AsyncSession, akun_id: int, nilai: str) -> None:
    q = insert(SetelanPabrik).values(kunci=f"{AWALAN}{akun_id}", nilai=nilai)
    await db.execute(q.on_conflict_do_update(index_elements=["kunci"], set_={"nilai": nilai}))
    await db.commit()


def _dari_padiflow(sidik: str | None) -> bool:
    """Console pernah menerima sandi akun ini dari PadiFlow."""
    return bool(sidik) and not sidik.startswith(MILIK_CONSOLE)


async def _samakan(db: AsyncSession, akun_id: int, sandi: str, hash_lokal: str, *, ganti: bool) -> mc.Akses | None:
    """Daftarkan sandi yang sudah terbukti ke Console. None = belum bisa.

    Sidik ditulis hanya sesudah Console menerima. Bila gagal, sidik lama
    tetap: penyamaan diulang pada login berikutnya, atau, kalau belum pernah
    ada, Console tetap yang menentukan.
    """
    try:
        akses = await mc.simpan_sandi(akun_id, sandi, ganti=ganti)
    except (mc.ConsolePutus, mc.ConsoleMenahan, mc.SandiTakDiterima) as e:
        log.warning("Sandi akun %s belum tersimpan di Console (%s).", akun_id, type(e).__name__)
        return None
    await _tulis_sidik(db, akun_id, _sidik(hash_lokal))
    return akses


async def _kenali(db: AsyncSession, akun_id: int, sandi: str, hash_lokal: str, *, cocok: bool) -> mc.Akses | None:
    """Pertama kali sandi Console terbukti untuk akun tanpa sidik.

    Sandi yang sama di kedua sisi bisa sisa pendaftaran yang terputus. Console
    yang memutuskan: diterima berarti akun biasa, selain itu sandinya milik Console.
    """
    if cocok:
        try:
            # Tak terjawab: belum diketahui, jadi belum ditandai apa pun.
            return await _samakan(db, akun_id, sandi, hash_lokal, ganti=True)
        except mc.ConsoleMenolak:
            pass
    await _tulis_sidik(db, akun_id, MILIK_CONSOLE + _sidik(hash_lokal))
    return None


async def pastikan_boleh_disetel(db: AsyncSession, akun_id: int) -> None:
    """Penjaga setel ulang dan tautan pemulihan, SEBELUM hash lokal berubah."""
    if not mc.aktif() or _dari_padiflow(await _baca_sidik(db, akun_id)):
        return
    try:
        await mc.status_akun(akun_id)
    except mc.ConsoleMenolak:
        return  # Console tak memegang sandinya; aksesnya tetap diperiksa saat masuk
    except (mc.ConsolePutus, mc.ConsoleMenahan):
        raise Tolak(503, PUTUS) from None
    raise Tolak(403, DI_CONSOLE)


# ── Akun bersama yang masuk lewat TeraFlow ────────────────────────────────

async def keadaan_sandi(db: AsyncSession, akun: Akun) -> dict:
    """Sandi mana yang berlaku untuk akun ini, dibaca TeraFlow saat login.

    belum            Console belum pernah menerima sandi dari PadiFlow
    sama             hash di sini sama dengan yang disamakan ke Console
    berubah          hash di sini lebih baru; Console harus menyusul
    console          sandinya milik Console, hash di sini belum berubah
    console_berubah  sandinya milik Console, hash di sini sudah lain
    """
    sidik, kini = await _baca_sidik(db, akun.id), _sidik(akun.password_hash)
    if not sidik:
        keadaan = "belum"
    elif sidik.startswith(MILIK_CONSOLE):
        keadaan = "console" if sidik == MILIK_CONSOLE + kini else "console_berubah"
    else:
        keadaan = "sama" if sidik == kini else "berubah"
    return {"keadaan": keadaan, "sidik": kini}


async def catat_disamakan(db: AsyncSession, akun: Akun, sidik: str) -> bool:
    """Console sudah menerima sandi ini dari TeraFlow. False bila hash-nya sudah lain."""
    if sidik != _sidik(akun.password_hash):
        return False
    lama = await _baca_sidik(db, akun.id)
    await _tulis_sidik(db, akun.id, (MILIK_CONSOLE if lama and lama.startswith(MILIK_CONSOLE) else "") + sidik)
    return True


async def _tanya(akun_id: int, sandi: str):
    try:
        return await mc.periksa_sandi(akun_id, sandi)
    except (mc.ConsoleMenolak, mc.ConsoleMenahan, mc.ConsolePutus) as e:
        return e


async def masuk(db: AsyncSession, username: str, sandi: str) -> Masuk:
    """Akun yang boleh masuk, atau `Tolak`. Alasan penolakan selain "salah"
    hanya keluar sesudah kata sandinya terbukti benar."""
    if not mc.aktif():
        return Masuk(await identitas.periksa_kredensial(db, username, sandi))
    akun = await db.scalar(select(Akun).where(Akun.username == identitas.normal_username(username)))
    akun_id, hash_lokal = (akun.id, akun.password_hash) if akun else (0, S.HASH_TIRUAN)
    sidik = await _baca_sidik(db, akun_id)
    # Keduanya selalu dihitung, juga untuk nama yang tak ada: selisih waktu
    # tak boleh membocorkan daftar nama pengguna (QA P-S-13).
    cocok, jawab = await asyncio.gather(S.cek_sandi_async(sandi, hash_lokal), _tanya(akun_id, sandi))
    if akun is None:
        raise Tolak(401, PESAN_SALAH)
    sebab = jawab.sebab if isinstance(jawab, mc.ConsoleMenolak) else None
    lokal_berlaku = _dari_padiflow(sidik) and sidik != _sidik(hash_lokal)

    if lokal_berlaku:
        terbukti = cocok
    elif isinstance(jawab, mc.ConsoleMenahan):
        raise Tolak(429, TAHAN)
    elif isinstance(jawab, mc.Akses) or sebab == "access":
        terbukti = True
    else:
        terbukti = cocok and sebab != "password"
    if not terbukti:
        raise Tolak(401, PESAN_SALAH)
    if not akun.aktif:
        raise Tolak(403, PESAN_NONAKTIF)
    if sebab in ("access", "closed"):
        raise Tolak(403, CABUT)
    if isinstance(jawab, mc.ConsolePutus):
        # Sandi yang baru disetel di sini belum tentu diizinkan Console.
        asing = sidik.startswith(MILIK_CONSOLE) and sidik != MILIK_CONSOLE + _sidik(hash_lokal) if sidik else akun.harus_ganti_sandi
        if asing:
            raise Tolak(503, PUTUS)
        log.warning("Masuk tanpa Console (%s); dipakai sandi PadiFlow.", jawab)
        return Masuk(akun)

    if isinstance(jawab, mc.Akses) and not lokal_berlaku:
        if akun.harus_ganti_sandi:
            # Yang terbukti sandi Console miliknya, bukan sandi awal.
            akun.harus_ganti_sandi = False
        if sidik is None:
            jawab = await _kenali(db, akun_id, sandi, hash_lokal, cocok=cocok) or jawab
        return Masuk(akun, jawab)
    akses = None
    try:
        if akun.harus_ganti_sandi:
            # Sandi awal dipegang dua orang; yang didaftarkan nanti penggantinya.
            await mc.status_akun(akun_id)
        elif lokal_berlaku or sebab == "enroll":
            akses = await _samakan(db, akun_id, sandi, hash_lokal, ganti=lokal_berlaku)
    except mc.ConsoleMenolak as e:
        if e.sebab == "owner":
            raise Tolak(401, PESAN_SALAH) from None
        if e.sebab in ("access", "closed"):
            raise Tolak(403, CABUT) from None
    except (mc.ConsolePutus, mc.ConsoleMenahan) as e:
        log.warning("Akses akun %s belum bisa diperiksa (%s).", akun_id, e)
    return Masuk(akun, akses)


async def ganti_sandi(db: AsyncSession, akun: Akun, *, lama: str, baru: str) -> mc.Akses | None:
    """Ganti sandi sendiri, di PadiFlow dan Console sekaligus."""
    wajib = akun.harus_ganti_sandi
    if not mc.aktif():
        await identitas.ganti_sandi(db, akun, sandi_lama=lama, sandi_baru=baru, wajib_lama=not wajib)
        return None
    if not baru or len(baru) < S.MIN_PANJANG:
        raise Tolak(400, f"Kata sandi minimal {S.MIN_PANJANG} karakter.")
    baris = await db.get(Akun, akun.id)
    sidik = await _baca_sidik(db, akun.id)
    lokal_berlaku = _dari_padiflow(sidik) and sidik != _sidik(baris.password_hash)
    if not wajib and not lokal_berlaku:
        # Sandi yang berlaku ada di Console, jadi Console yang membuktikan sandi lamanya.
        if baru == lama:
            raise Tolak(400, "Kata sandi baru harus berbeda dari yang lama.")
        try:
            akses = await mc.simpan_sandi(akun.id, baru, lama=lama)
        except mc.ConsoleMenolak as e:
            if e.sebab == "password":
                raise Tolak(400, "Kata sandi lama salah.") from None
            if e.sebab not in ("enroll", "not_linked"):
                raise Tolak(403, CABUT) from None
        except mc.SandiTakDiterima:
            raise Tolak(400, "Kata sandi baru minimal 8 karakter.") from None
        except mc.ConsoleMenahan:
            raise Tolak(429, TAHAN) from None
        except mc.ConsolePutus:
            raise Tolak(503, TUNDA) from None
        else:
            baris.password_hash = await asyncio.to_thread(S.hash_sandi, baru)
            baris.harus_ganti_sandi = False
            baris.token_version = (baris.token_version or 1) + 1
            hash_baru = baris.password_hash
            await db.commit()
            if sidik:  # tanpa sidik, jenis akunnya dikenali pada login berikutnya
                await _tulis_sidik(db, akun.id, ("" if _dari_padiflow(sidik) else MILIK_CONSOLE) + _sidik(hash_baru))
            return akses
    if wajib and not _dari_padiflow(sidik):
        # Izin Console dulu, baru sandi lokal berubah.
        try:
            await mc.status_akun(akun.id)
        except mc.ConsoleMenolak as e:
            if e.sebab not in ("enroll", "not_linked"):
                raise Tolak(403, CABUT) from None
        except (mc.ConsolePutus, mc.ConsoleMenahan):
            raise Tolak(503, TUNDA) from None
        else:
            raise Tolak(403, DI_CONSOLE)
    await identitas.ganti_sandi(db, akun, sandi_lama=lama, sandi_baru=baru, wajib_lama=not wajib)
    baris = await db.get(Akun, akun.id, populate_existing=True)
    try:
        return await _samakan(db, akun.id, baru, baris.password_hash, ganti=_dari_padiflow(sidik))
    except mc.ConsoleMenolak:
        return None  # belum dihubungkan, atau dicabut: diperiksa lagi saat masuk
