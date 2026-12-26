"""Daftar akun PadiFlow untuk pemetaan di Console, antar-server."""
from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from sqlalchemy import func, or_, select

from app.config import settings
from app.database import SessionLocal
from app.models import ProduksiAkun
from app.services import masuk_console as mc
from hmu_core import Perusahaan, User
from hmu_identitas import token as T
from hmu_identitas.ruang_data import RuangData

router = APIRouter(tags=["webapp"])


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
