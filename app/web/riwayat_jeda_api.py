"""Authenticated REST transport only; domain reads and completed guard remain Rust."""
import os
from fastapi import APIRouter,Request,HTTPException
from fastapi.responses import JSONResponse
from app.web.security import butuh_akun,ButuhLogin,AksesDitolak
from app.web import riwayat_jeda_rust
router=APIRouter()
def answer(data,status=200):
    return JSONResponse(data,status_code=status,headers={"cache-control":"private, no-store","x-padiflow-jeda-reader":"laravel-rust/0.2.0","x-padiflow-contract":"riwayat-jeda-v1"})
@router.get("/api/padiflow/v1/riwayat/giling/{process_id}/jeda")
async def jeda_giling(process_id:int,request:Request):
    try:
        akun=await butuh_akun(request)
        from app.web.portal.scope import is_customer_read
        from app.web.api import _is_jenis_operator
        if is_customer_read(request) or not await _is_jenis_operator(akun.user,"penggilingan"):
            raise HTTPException(403,"Riwayat jeda tidak tersedia untuk konteks ini.")
        if os.environ.get("PADIFLOW_RIWAYAT_JEDA_REST","0")!="1":raise HTTPException(503,"Riwayat jeda belum dapat dibaca.")
        return answer(await riwayat_jeda_rust.baca(request,akun,process_id,rest=True))
    except ButuhLogin:return answer({"detail":"Sesi diperlukan."},401)
    except AksesDitolak:return answer({"detail":"Akses tidak tersedia."},403)
    except HTTPException as e:return answer({"detail":str(e.detail)},e.status_code)

@router.get("/api/padiflow/v1/riwayat/sosoh/{process_id}/jeda")
async def jeda_sosoh(process_id:int,request:Request):
    try:
        akun=await butuh_akun(request)
        from app.web.portal.scope import is_customer_read
        from app.web.api import _is_jenis_operator
        if is_customer_read(request) or not await _is_jenis_operator(akun.user,"penyosohan"):
            raise HTTPException(403,"Riwayat jeda tidak tersedia untuk konteks ini.")
        if os.environ.get("PADIFLOW_RIWAYAT_JEDA_SOSOH_REST","0")!="1":raise HTTPException(503,"Riwayat jeda belum dapat dibaca.")
        return answer(await riwayat_jeda_rust.baca(request,akun,process_id,jenis="penyosohan",rest=True))
    except ButuhLogin:return answer({"detail":"Sesi diperlukan."},401)
    except AksesDitolak:return answer({"detail":"Akses tidak tersedia."},403)
    except HTTPException as e:return answer({"detail":str(e.detail)},e.status_code)

@router.get("/api/padiflow/v1/riwayat/pengeringan/{process_id}/jeda")
async def jeda_pengeringan(process_id:int,request:Request):
    try:
        akun=await butuh_akun(request)
        from app.web.portal.scope import is_customer_read
        from app.web.api import _is_jenis_operator
        if is_customer_read(request) or not await _is_jenis_operator(akun.user,"pengeringan"):
            raise HTTPException(403,"Riwayat jeda tidak tersedia untuk konteks ini.")
        if os.environ.get("PADIFLOW_RIWAYAT_JEDA_PENGERINGAN_REST","0")!="1":raise HTTPException(503,"Riwayat jeda belum dapat dibaca.")
        return answer(await riwayat_jeda_rust.baca(request,akun,process_id,jenis="pengeringan",rest=True))
    except ButuhLogin:return answer({"detail":"Sesi diperlukan."},401)
    except AksesDitolak:return answer({"detail":"Akses tidak tersedia."},403)
    except HTTPException as e:return answer({"detail":str(e.detail)},e.status_code)
