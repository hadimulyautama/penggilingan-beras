"""Tombol "Masuk dengan Console", kembalinya, dan daftar akun untuk pemetaan."""
from __future__ import annotations

import hashlib
import hmac

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy import func, or_, select

from app.config import settings
from app.database import SessionLocal, now_local
from app.models import ProduksiAkun
from app.services import masuk_console as mc
from app.web.auth import layar_masuk, pasang_sesi, tolak_pintu
from app.web.security import _kunci, akun_opsional, tujuan_aman
from app.web.tampilan import redirect
from hmu_core import Perusahaan, User
from hmu_identitas import token as T
from hmu_identitas.ruang_data import RuangData

router = APIRouter(tags=["webapp"])

#: Menghubungkan kembalinya dengan peramban yang memulainya. Lax: harus ikut
#: terbawa saat Console mengantar orangnya kembali.
KUKI = "produksi_masuk_console"
UMUR = 600
PUTUS = "Console belum bisa dihubungi. Coba lagi sebentar, atau masuk dengan nama pengguna dan kata sandi PadiFlow."
BASI = "Waktu masuk lewat Console sudah habis. Tekan Masuk dengan Console sekali lagi."
BELUM = "Akun Console Anda belum terhubung ke PadiFlow, atau aksesnya sudah dicabut. Hubungi Super Admin."


def _kunci_sementara() -> bytes:
    """Kunci tersendiri. Kuki ini diberikan sebelum login; kalau memakai kunci
    sesi, isinya bisa disalin ke kuki sesi dan dibaca sebagai akun nomor 1."""
    return hmac.new(_kunci(), KUKI.encode(), hashlib.sha256).digest()


def _gagal(request: Request, pesan: str, tujuan: str = "/"):
    balasan = layar_masuk(request, tujuan=tujuan, username="", riwayat=[], pesan_err=pesan)
    balasan.delete_cookie(KUKI, path="/masuk/console")
    return balasan


@router.get("/masuk/console")
async def mulai(request: Request):
    if not mc.aktif():
        return redirect("/masuk")
    if await akun_opsional(request) is not None:
        return redirect("/")
    alamat, state, verifier = mc.mulai()
    balasan = redirect(alamat)
    isi = T.buat_token(_kunci_sementara(), akun_id=1, versi=1, umur_detik=UMUR, ekstra={
        "untuk": KUKI, "state": state, "verifier": verifier,
        "tujuan": tujuan_aman(request.query_params.get("next", ""))[:1000]})
    balasan.set_cookie(KUKI, isi, max_age=UMUR, httponly=True, samesite="lax",
                       secure=request.url.scheme == "https", path="/masuk/console")
    balasan.headers["Cache-Control"] = "no-store"
    return balasan


@router.get("/masuk/console/kembali")
async def kembali(request: Request, kode: str = Query("", max_length=100), state: str = Query("", max_length=200)):
    if not mc.aktif():
        return redirect("/masuk")
    d = T.baca_token(_kunci_sementara(), request.cookies.get(KUKI))
    if not d or d.get("untuk") != KUKI or not hmac.compare_digest(str(d.get("state")).encode(), state.encode()):
        return _gagal(request, BASI)
    tujuan = tujuan_aman(d.get("tujuan"))
    try:
        akses = await mc.tukar(kode, d["verifier"])
    except mc.KodeBasi:
        return _gagal(request, BASI, tujuan)
    except mc.ConsoleMenolak:
        return _gagal(request, BELUM, tujuan)
    except mc.ConsolePutus as e:
        mc.log.warning("Masuk lewat Console gagal: %s", e)
        return _gagal(request, PUTUS, tujuan)

    from app.monitoring import catat_login
    async with SessionLocal() as db:
        akun = await db.get(ProduksiAkun, akses.akun_id)
        if akun is None or not akun.aktif:
            catat_login(request, "nonaktif")
            return _gagal(request, "Akun PadiFlow Anda tidak aktif. Hubungi Super Admin.", tujuan)
        sebab = await tolak_pintu(db, akun)
        if sebab:
            catat_login(request, "peran")
            return _gagal(request, sebab, tujuan)
        catat_login(request, "berhasil")
        akun.terakhir_login = now_local()
        wajib_ganti = akun.harus_ganti_sandi
        await db.commit()
        await db.refresh(akun)
    mc.catat_berlaku(akses)
    balasan = redirect("/ganti-sandi" if wajib_ganti else (tujuan or "/"))
    pasang_sesi(balasan, request, akun, console=mc.klaim(akses))
    balasan.delete_cookie(KUKI, path="/masuk/console")
    balasan.headers["Cache-Control"] = "no-store"
    return balasan


# ─────────────── Daftar akun untuk pemetaan di Console ───────────────

def _server_console(response: Response, authorization: str = Header("")) -> None:
    response.headers["Cache-Control"] = "no-store, private"
    if not mc.aktif():
        raise HTTPException(503, {"kode": "konfigurasi"})
    harapan = "Bearer " + settings.console_masuk_secret.get_secret_value()
    if not hmac.compare_digest(harapan.encode(), authorization.encode()):
        raise HTTPException(403, {"kode": "klien"})


def _akun(a: ProduksiAkun) -> dict:
    return {"akun_id": a.id, "username": a.username, "nama": a.nama, "peran": a.peran, "aktif": a.aktif}


async def _perusahaan(db) -> dict | None:
    """Perusahaan yang dilayani server ini; satu server PadiFlow, satu perusahaan."""
    ruang = RuangData.lingkungan()
    p = await db.get(Perusahaan, ruang.company_id) if ruang else None
    return {"id": p.id, "nama": p.nama} if p is not None and p.aktif else None


@router.get("/internal/console/v2/akun", dependencies=[Depends(_server_console)])
async def daftar_akun(cari: str = Query("", max_length=100), halaman: int = Query(1, ge=1, le=100000),
                      ukuran: int = Query(20)):
    if ukuran not in (10, 20, 50, 100):
        raise HTTPException(422, {"kode": "ukuran"})
    pola = "%" + cari.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    saring = or_(ProduksiAkun.username.ilike(pola, escape="\\"), User.nama.ilike(pola, escape="\\"))
    async with SessionLocal() as db:
        jumlah = await db.scalar(select(func.count(ProduksiAkun.id)).join(User, User.id == ProduksiAkun.user_id).where(saring))
        baris = (await db.scalars(select(ProduksiAkun).join(User, User.id == ProduksiAkun.user_id).where(saring)
                                  .order_by(User.nama, ProduksiAkun.id).offset((halaman - 1) * ukuran).limit(ukuran))).all()
        return {"perusahaan": await _perusahaan(db), "akun": [_akun(a) for a in baris], "jumlah": jumlah}


@router.get("/internal/console/v2/akun/{akun_id}", dependencies=[Depends(_server_console)])
async def satu_akun(akun_id: int):
    async with SessionLocal() as db:
        a = await db.get(ProduksiAkun, akun_id) if 0 < akun_id <= T.MAKS_ID else None
        if a is None:
            raise HTTPException(404, {"kode": "tidak_ada"})
        return {"perusahaan": await _perusahaan(db), "akun": _akun(a)}
