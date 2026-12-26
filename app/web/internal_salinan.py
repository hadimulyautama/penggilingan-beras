"""Pintu salinan dan sandi akun bersama untuk TeraFlow.

Token dan perusahaan diperiksa router induk (`app/web/internal.py`). Tidak
melewati sakelar integrasi: akun dan akses harus tetap sama di kedua aplikasi
walau transaksinya sedang berjalan mandiri.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Path
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update

from app.database import SessionLocal
from app.models import ActivityLog
from app.services import masuk_akun
from app.services.salinan import inti
from app.services.salinan.aturan import AWALAN, KIRIM
from hmu_identitas.masuk import Tolak
from hmu_identitas.model import AKTIF, Akun

TIDAK_DISIMPAN = {"Cache-Control": "private, no-store"}


async def _token(x_internal_token: str | None = Header(default=None)) -> None:
    from app.web.internal import _pastikan_token
    _pastikan_token(x_internal_token)


router = APIRouter(tags=["internal-salinan"], dependencies=[Depends(_token)])


class Halaman(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sesudah: tuple[int, str, str] = (0, "", "{}")


class SandiBaru(BaseModel):
    model_config = ConfigDict(extra="forbid")
    versi: int = Field(ge=1, strict=True)
    hash: str = Field(min_length=20, max_length=255)
    #: Console sudah membuktikan sandi lamanya dan menerima yang baru.
    console: bool = False


class SandiDisamakan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sidik: str = Field(pattern=r"^[0-9a-f]{64}$")


class Sesi(BaseModel):
    model_config = ConfigDict(extra="forbid")
    aksi: Literal["masuk", "keluar"]


@router.post("/salinan/perubahan")
async def perubahan(isian: Halaman):
    async with SessionLocal() as db:
        return JSONResponse(await inti.perubahan(db, AWALAN, KIRIM, list(isian.sesudah)), headers=TIDAK_DISIMPAN)


@router.get("/salinan/ringkasan")
async def ringkasan():
    async with SessionLocal() as db:
        return JSONResponse({"kontrak": inti.KONTRAK, "tabel": await inti.ringkasan(db, KIRIM)}, headers=TIDAK_DISIMPAN)


@router.post("/akun/{akun_id}/sandi")
async def ganti_sandi(isian: SandiBaru, akun_id: int = Path(ge=1, le=2147483647)):
    """Sandi lamanya sudah diperiksa TeraFlow; `versi` memastikan akunnya belum berubah sejak itu."""
    async with SessionLocal() as db:
        if not isian.console:
            try:
                await masuk_akun.pastikan_boleh_disetel(db, akun_id)
            except Tolak as e:
                raise HTTPException(409, e.pesan) from None
        baris = (await db.execute(update(Akun).where(Akun.id == akun_id, Akun.status == AKTIF, Akun.token_version == isian.versi)
                                  .values(password_hash=isian.hash, harus_ganti_sandi=False, token_version=isian.versi + 1)
                                  .returning(Akun.user_id))).first()
        if baris is None:
            raise HTTPException(409, "Akun baru saja berubah. Masuk ulang lalu ganti lagi sandinya.")
        db.add(ActivityLog(table_name="produksi_akun", record_id=akun_id, action="UPDATE", field_name="sandi",
                           new_value="sandi diganti dari TeraFlow", changed_by=baris[0], aksi="ganti_sandi"))
        await db.commit()
        if isian.console:
            akun = await db.get(Akun, akun_id, populate_existing=True)
            keadaan = await masuk_akun.keadaan_sandi(db, akun)
            if keadaan["keadaan"] != "belum":  # yang belum dikenali ditentukan pada login berikutnya
                await masuk_akun.catat_disamakan(db, akun, keadaan["sidik"])
        return JSONResponse({"kontrak": 1, "versi": isian.versi + 1}, headers=TIDAK_DISIMPAN)


async def _akun(db, akun_id: int) -> Akun:
    akun = await db.scalar(select(Akun).where(Akun.id == akun_id))
    if akun is None:
        raise HTTPException(404, "Akun tidak ada.")
    return akun


@router.get("/akun/{akun_id}/sandi-console")
async def keadaan_sandi(akun_id: int = Path(ge=1, le=2147483647)):
    async with SessionLocal() as db:
        return JSONResponse({"kontrak": 1, **await masuk_akun.keadaan_sandi(db, await _akun(db, akun_id))}, headers=TIDAK_DISIMPAN)


@router.post("/akun/{akun_id}/sandi-console")
async def catat_disamakan(isian: SandiDisamakan, akun_id: int = Path(ge=1, le=2147483647)):
    async with SessionLocal() as db:
        if not await masuk_akun.catat_disamakan(db, await _akun(db, akun_id), isian.sidik):
            raise HTTPException(409, "Akun baru saja berubah.")
        return JSONResponse({"kontrak": 1}, headers=TIDAK_DISIMPAN)


@router.post("/akun/{akun_id}/sesi")
async def sesi(isian: Sesi, akun_id: int = Path(ge=1, le=2147483647)):
    """Masuk dan keluar di Pos Timbang. Keluar berarti keluar dari semua perangkat."""
    nilai = {"terakhir_login": func.now()} if isian.aksi == "masuk" else {"token_version": Akun.token_version + 1}
    async with SessionLocal() as db:
        await db.execute(update(Akun).where(Akun.id == akun_id).values(**nilai))
        await db.commit()
        return JSONResponse({"kontrak": 1}, headers=TIDAK_DISIMPAN)
