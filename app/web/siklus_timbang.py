"""Adapter HTTP siklus PadiFlow; identitas/peran tidak berasal dari body."""
from uuid import UUID
from decimal import Decimal
from fastapi import APIRouter,Depends,Header,HTTPException,Request as HttpRequest
from fastapi.responses import JSONResponse
from pydantic import BaseModel,ConfigDict,Field,StrictBool
from sqlalchemy.exc import IntegrityError,DBAPIError
from app.database import SessionLocal
from app.web.deps import pengguna_aksi
from app.web.security import butuh_akun
from app.services import siklus_timbang as svc

web_router=APIRouter()
internal_router=APIRouter()

class Request(BaseModel):
    model_config=ConfigDict(extra='forbid')
    kunci:UUID
class Mulai(Request):
    perintah_id:int=Field(gt=0)
    baru:StrictBool=False
    siklus_sebelumnya:UUID|None=None
class Item(BaseModel):
    model_config=ConfigDict(extra='forbid')
    item_id:int=Field(gt=0)
    berat_kg:Decimal=Field(gt=0,le=1000000,allow_inf_nan=False,decimal_places=3)
    jumlah_karung:int=Field(gt=0,strict=True)
class Muatan(Request):
    versi_sumber:int=Field(ge=0,strict=True)
    preview_simpan:str=Field(pattern=r'^[a-f0-9]{64}$')
    muatan:list[Item]=Field(min_length=1,max_length=12)
class Tautan(Request):
    versi_sumber:int=Field(ge=0,strict=True)
    tiket_id:int=Field(gt=0,strict=True)
class Sinkron(Tautan):
    sidik_sumber:str=Field(pattern=r'^[a-f0-9]{64}$')
    versi_tiket:str=Field(pattern=r'^[a-f0-9]{64}$')

async def run(fn):
    try:
        async with SessionLocal() as db:result=await fn(db)
    except svc.Dilarang as exc:raise HTTPException(403,str(exc)) from exc
    except svc.Konflik as exc:raise HTTPException(409,str(exc)) from exc
    except IntegrityError as exc:raise HTTPException(409,'Binding atau kunci siklus sudah digunakan. Periksa keadaan terbaru.') from exc
    except DBAPIError as exc:
        if getattr(exc.orig,'sqlstate',None)=='55P03':raise HTTPException(409,'Verifikasi tertunda: tiket sedang digunakan. Coba ulang dengan kunci yang sama.') from exc
        raise
    return JSONResponse(result,headers={'Cache-Control':'private, no-store'})

@web_router.post('/actions/siklus-timbang/mulai')
async def mulai(req:Mulai,user=Depends(pengguna_aksi)):
    from app.services.siklus_operator import aktif
    return await run(lambda db:svc.mulai(db,user,req.model_dump(mode='json'),izinkan_baru=aktif()))
@web_router.get('/actions/siklus-timbang/{cid}')
async def baca(cid:UUID,user=Depends(pengguna_aksi)):
    return await run(lambda db:svc.baca(db,user,cid))
@web_router.post('/actions/siklus-timbang/{cid}/konfirmasi-muatan')
async def muatan(cid:UUID,req:Muatan,user=Depends(pengguna_aksi)):
    return await run(lambda db:svc.konfirmasi_muatan(db,user,cid,req.model_dump(mode='json')))
@web_router.post('/actions/siklus-timbang/{cid}/tautkan-tiket')
async def tautkan(cid:UUID,req:Tautan,user=Depends(pengguna_aksi)):
    return await run(lambda db:svc.tautkan(db,user,cid,req.model_dump(mode='json')))

async def actor(db,token,aid,version):
    from app.web import internal
    from hmu_identitas.model import Akun
    from hmu_core import User
    internal._pastikan_token(token)
    akun=await db.get(Akun,aid);user=await db.get(User,akun.user_id) if akun else None
    if not akun or not user or akun.status!='aktif' or user.status!='aktif' or akun.token_version!=version:
        raise HTTPException(403,'Aktor atau versi sesi tidak aktif.')
    await internal._hak_operator_produk(db,user)
    return user

@internal_router.get('/pengiriman/v2/siklus/{cid}/muatan')
async def sumber(cid:UUID,x_internal_token:str|None=Header(default=None),
        x_operator_akun:int=Header(gt=0),x_operator_versi:int=Header(gt=0)):
    async def call(db):
        user=await actor(db,x_internal_token,x_operator_akun,x_operator_versi)
        result=await svc.baca(db,user,cid,internal_actor=True)
        result.pop('preview_simpan',None)
        return result
    return await run(call)

@internal_router.post('/pengiriman/v2/siklus/{cid}/konfirmasi')
async def konfirmasi(cid:UUID,req:Sinkron,x_internal_token:str|None=Header(default=None),
        x_operator_akun:int=Header(gt=0),x_operator_versi:int=Header(gt=0)):
    async def call(db):
        user=await actor(db,x_internal_token,x_operator_akun,x_operator_versi)
        return await svc.konfirmasi_sinkron(db,user,cid,req.model_dump(mode='json'))
    return await run(call)


operator_router=APIRouter()

@operator_router.get('/barang-keluar/{rid:int}/siklus-timbang')
async def operator_mulai(rid:int,request:HttpRequest,akun=Depends(butuh_akun)):
    from app.services import siklus_operator
    from app.web.tampilan import render_laci
    from app.config import settings
    from urllib.parse import urlsplit
    if not siklus_operator.aktif():raise HTTPException(404,'Langkah siklus belum aktif.')
    try:
        await svc.izin(akun.user,'baca')
        from app.web.muatan import boleh_catat
        from app.peran import can_see_financials
        may_start=await boleh_catat(akun.user);may_bind=can_see_financials(akun.user)
        bindings=[]
        async with SessionLocal() as db:
            await svc.bk._kunci_saldo_keluar(db)
            rec=await svc.anchor(db,rid)
            members=[r for r in await svc.bk.anggota_kiriman(db,rec) if r.status!='batal']
            from app.models import OutgoingItem
            from app.models.siklus_timbang import SiklusTimbang
            from sqlalchemy import select
            items=list(await db.scalars(select(OutgoingItem).where(OutgoingItem.outgoing_record_id.in_([r.id for r in members]))))
            current=await db.scalar(select(SiklusTimbang).where(SiklusTimbang.company_id==svc.company(),SiklusTimbang.perintah_id.in_([r.id for r in members])).order_by(SiklusTimbang.urutan.desc()).limit(1))
            if any(r.timbangan_transaksi_id is not None or r.jasa_id is not None for r in members):raise svc.Konflik('Tautan atau draf lama tetap diselesaikan manual; tidak dibuat ulang.')
            if not items or any(i.item_type!='finished_goods' or i.jasa_id is not None for i in items):raise svc.Konflik('Jenis pengiriman tetap melalui jalur manual yang berlaku.')
            if sum(Decimal(str(i.berat_perintah_kg or 0)) for i in items)<Decimal(str(svc.bk.MUATAN_KECIL_TANPA_TIKET_KG)):raise svc.Konflik('Muatan kecil tetap melalui alur tanpa tiket yang berlaku.')
            if current is None and (any(r.status!='perintah' for r in members) or any(Decimal(str(i.berat_kg or 0))!=0 for i in items)):
                raise svc.Konflik('Muatan sudah dicatat tanpa ID siklus. Selesaikan draf lama manual; jangan membentuk siklus pengganti.')
            if may_bind:
                cycles=list(await db.scalars(select(SiklusTimbang).where(SiklusTimbang.company_id==svc.company(),SiklusTimbang.perintah_id.in_([r.id for r in members])).order_by(SiklusTimbang.urutan)))
                from sqlalchemy import text
                for row in cycles:
                    # Exact physical UUID only: no plate/name/date matching.
                    tickets=(await db.execute(text("SELECT id,kode FROM timbangan_transaksi WHERE kunci_kiriman=:cid AND arah='KELUAR' AND status_transaksi='AKTIF' ORDER BY id"),{'cid':str(row.id)})).mappings().all()
                    bindings.append(dict(id=str(row.id),version=row.versi,ticket=row.tiket_id,options=[dict(t) for t in tickets]))
            identities=[dict(id=r.id,kode=r.kode,nama=r.nama_pembeli) for r in members]
            company_id=svc.company()
        base=settings.teraflow_web_url.rstrip('/')
        parsed=urlsplit(base)
        if parsed.scheme not in ('https','http') or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise svc.Konflik('Tautan TeraFlow belum dikonfigurasi dengan benar; belum ada siklus yang dibuat.')
    except svc.Dilarang as exc:raise HTTPException(403,str(exc)) from exc
    except svc.Konflik as exc:
        return await render_laci(request,'error.html',pesan=str(exc),status_code=409,pemulihan_url=f'/barang-keluar/{rid}',pemulihan_label='Kembali ke pengiriman')
    return await render_laci(request,'siklus_timbang_mulai.html',perintah_id=rid,penerima=identities,tera_url=base,
        actor_context=f'{company_id}:{akun.id}:{akun.token_version}:{akun.user.id}:{akun.user.role}',ada_siklus=bool(current),boleh_mulai=may_start,boleh_tautkan=may_bind,bindings=bindings,MENU_AKTIF='barang_keluar')
