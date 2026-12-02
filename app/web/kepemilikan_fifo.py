"""Normal stock-detail entry, using existing role/CSRF/session controls."""
from fastapi import APIRouter,Depends,Request,Query,HTTPException
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from app.database import SessionLocal
from app.models import Peristiwa
from app.web.deps import pengguna_aksi
from app.web.security import butuh_akun
from app.web.tampilan import render_laci
from app.web.kepemilikan_detail import Rancangan,response,gagal,kembali_detail
from app.services import stok_pindah_fifo as s
from app.services.kepemilikan import InventoryError
router=APIRouter()

@router.get('/stok/pindah/{selection}')
async def halaman(selection:str,request:Request,akun=Depends(butuh_akun)):
    async with SessionLocal() as db:
        try:data=await s.konteks(db,user=akun.user,selection=selection)
        except (PermissionError,InventoryError) as e:raise gagal(e)
    return await render_laci(request,'kepemilikan_sumber.html',sumber=data,layar='stok',
        endpoint_fifo='/api/stok-pindah/'+selection,kembali=kembali_detail(request.query_params.get('kembali_stok')),
        breadcrumb_detail='Pindah kepemilikan',mulai=True)

@router.get('/api/stok-pindah/{selection}')
async def konteks(selection:str,user=Depends(pengguna_aksi)):
    async with SessionLocal() as db:
        try:return response(await s.konteks(db,user=user,selection=selection))
        except (PermissionError,InventoryError) as e:raise gagal(e)

@router.get('/api/stok-pindah/{selection}/pelanggan')
async def pelanggan(selection:str,q:str=Query('',max_length=100),page:int=Query(1,ge=1),user=Depends(pengguna_aksi)):
    async with SessionLocal() as db:
        try:return response(await s.pelanggan(db,user=user,selection=selection,q=q,page=page))
        except (PermissionError,InventoryError) as e:raise gagal(e)

@router.get('/api/stok-pindah/{selection}/status/{key}')
async def status(selection:str,key:str,user=Depends(pengguna_aksi)):
    try:sel=s.unpack(user,selection)
    except (PermissionError,InventoryError) as e:raise gagal(e)
    async with SessionLocal() as db:
        try:await s.s.izin(db,user,[sel['wid']] if sel['wid'] else [])
        except PermissionError as e:raise gagal(e)
        event=await db.scalar(select(Peristiwa).where(Peristiwa.jenis==s.OP,Peristiwa.kunci_kiriman==f'kepemilikan-fifo:{user.id}:{key}'))
        if event and event.muatan['selection']!=sel:raise HTTPException(409,'Kunci permintaan berbeda dengan stok ini.')
        return response(dict(recorded=event is not None,**(event.muatan['result'] if event else {})))

@router.post('/api/stok-pindah/{selection}/{phase}')
async def tulis(selection:str,phase:str,body:Rancangan,user=Depends(pengguna_aksi)):
    if phase not in ('periksa','simpan'):raise HTTPException(404,'Tahap tidak dikenal.')
    async with SessionLocal() as db:
        try:
            result=await (s.periksa if phase=='periksa' else s.simpan)(db,user=user,selection=selection,req=body.model_dump())
            if phase=='simpan':await db.commit()
            else:await db.rollback()
            return response(result)
        except (PermissionError,InventoryError) as e:
            await db.rollback();raise gagal(e)
        except DBAPIError:
            await db.rollback();raise HTTPException(409,'Stok berubah saat menyimpan. Seluruh perpindahan dibatalkan; isian tetap tersimpan untuk diperiksa ulang.')

@router.get('/api/stok-sumber-ringkas/{selection}')
async def daftar_sumber(selection:str,page:int=Query(1,ge=1),user=Depends(pengguna_aksi)):
    try:
        sel=s.unpack(user,selection,purpose='sources')
        from app.services.cakupan_fasilitas import KonteksGudang
        scope=KonteksGudang(role=user.role,default_warehouse_id=user.default_warehouse_id,id=user.id,stock_warehouse_filter=sel['wid']) if sel['wid'] else user
        async with SessionLocal() as db:
            return response(await s.detail.daftar_produk(db,user=scope,jenis=sel['product'],owners=sel['owner'],page=page))
    except (PermissionError,InventoryError) as e:raise gagal(e)
