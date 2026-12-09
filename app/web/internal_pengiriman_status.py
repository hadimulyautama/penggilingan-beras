"""Adapter auth lama → use case Laravel Rust milik PadiFlow, hanya GET.

Token layanan bukan hak manusia. Tidak mengaitkan tiket, membaca ulang muatan,
atau menafsirkan gangguan sebagai status belum/terverifikasi.
"""
import base64, hashlib, hmac, json, os, time
from datetime import datetime, timezone
from types import SimpleNamespace
from fastapi import APIRouter, Request, Header, HTTPException, Path
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from hmu_identitas.ruang_data import RuangDataTidakCocok
import httpx
from app.database import SessionLocal
from app.web import pelanggan_rust as reader
from app.web.internal import _pastikan_token, perusahaan_integrasi, _hak_operator_produk

router=APIRouter(tags=['Status pengiriman v1'])
def gagal(status, code):
    return JSONResponse({'code':code,'message':'Status pengiriman belum dapat dibaca.'},status_code=status,headers={'Cache-Control':'private, no-store'})

async def aktor(request, token, ident, versi, lihat):
    from hmu_identitas.ruang_data import RuangData
    from hmu_identitas.model import Akun
    from hmu_identitas import pintu, peran as P
    from app.models import User, Warehouse
    from app.peran import can_see_financials
    from app.web.api import _is_g2_operator
    _pastikan_token(token)
    ruang=RuangData.lingkungan(wajib=True)
    # Endpoint baru tidak menerima pengecualian header integrasi legacy.
    if (request.headers.get('x-hmu-company')!=str(ruang.company_id)
            or request.headers.get('x-hmu-ruang')!=ruang.ruang_id):
        raise HTTPException(403,'Ruang perusahaan tidak cocok.')
    await perusahaan_integrasi(request)
    async with SessionLocal() as db:
        if db.get_bind().dialect.name=='postgresql':await db.execute(text('SET TRANSACTION READ ONLY'))
        akun=await db.get(Akun,ident)
        user=await db.get(User,akun.user_id) if akun else None
        if not akun or akun.status!='aktif' or akun.token_version!=versi or not user or user.status!='aktif':raise HTTPException(403,'Akun atau sesi tidak aktif.')
        await _hak_operator_produk(db,user)
        if not pintu.boleh_masuk(user.role,pintu.PRODUKSI):raise HTTPException(403,'Tidak memiliki akses PadiFlow.')
        efektif=SimpleNamespace(role=P.peran_efektif(user.role,lihat),default_warehouse_id=user.default_warehouse_id)
        _,gudang=P.urai(lihat)
        if P.operator_saja(efektif.role) and gudang and P.boleh_ganti_gudang(user.role):
            efektif.default_warehouse_id=await db.scalar(select(Warehouse.id).where(Warehouse.kode_fungsi==gudang,Warehouse.aktif.is_(True)))
        actor_id=user.id
    # Helper gudang kanonis membuka sesinya sendiri. Lepaskan koneksi auth
    # sebelum memanggilnya agar pool terbatas tidak menunggu dirinya sendiri.
    if not (can_see_financials(efektif) or await _is_g2_operator(efektif)):
        raise HTTPException(403,'Di luar cakupan Pengiriman PadiFlow.')
    return actor_id,ruang.klaim()

def decode(data, ident):
    if not isinstance(data,dict) or set(data)!={'contract','tiket_id','kode','alasan','perintah'}:raise ValueError()
    if type(data['contract']) is not int or data['contract']!=1 or type(data['tiket_id']) is not int or data['tiket_id']!=ident:raise ValueError()
    kode=data['kode'];reason=data['alasan'];rows=data['perintah']
    if kode not in ('belum','menunggu','terverifikasi','tidak_pasti') or reason not in (None,'skema_belum_siap','batas_baca','tautan_ambigu','status_tidak_dikenal'):raise ValueError()
    if not isinstance(rows,list) or len(rows)>1000:raise ValueError()
    if kode in ('belum','tidak_pasti') and rows:raise ValueError()
    if (kode=='tidak_pasti')!=(reason is not None):raise ValueError()
    if kode in ('menunggu','terverifikasi') and not rows:raise ValueError()
    previous=0
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'id','kode','status','href'}:raise ValueError()
        if type(row['id']) is not int or not previous<row['id']<=2147483647 or not isinstance(row['kode'],str):raise ValueError()
        previous=row['id']
        if row['status'] not in ('perintah','dimuat','selesai') or row['href']!=f"/barang-keluar/{row['id']}":raise ValueError()
    if kode=='terverifikasi' and any(r['status']!='selesai' for r in rows):raise ValueError()
    if kode=='menunggu' and all(r['status']=='selesai' for r in rows):raise ValueError()
    return data

@router.get('/internal/pengiriman/v1/tiket/{tid}/status')
async def status(request:Request,tid:int=Path(ge=1,le=2147483647),
        x_operator_akun:int=Header(alias='X-Operator-Akun',gt=0,le=2147483647),
        x_operator_versi:int=Header(alias='X-Operator-Versi',gt=0,le=2147483647),
        x_internal_token:str|None=Header(default=None),x_produksi_lihat:str|None=Header(default=None)):
    try:actor,claims=await aktor(request,x_internal_token,x_operator_akun,x_operator_versi,x_produksi_lihat)
    except HTTPException as exc:return gagal(exc.status_code,'FORBIDDEN' if exc.status_code!=404 else 'NOT_ENABLED')
    except RuangDataTidakCocok:return gagal(503,'READ_UNAVAILABLE')
    except (ValueError,RuntimeError):return gagal(403,'FORBIDDEN')
    except SQLAlchemyError:return gagal(503,'READ_UNAVAILABLE')
    # Auth DB ditutup sebelum RPC; tidak membawa transaksi/lock selama jaringan.
    if os.getenv('PADIFLOW_RUST_PENGIRIMAN_STATUS','0')!='1':return gagal(503,'NOT_ENABLED')
    if reader._KLIEN is None or reader._KUNCI is None or reader._PROSES is None or reader._PROSES.returncode is not None:return gagal(503,'READ_UNAVAILABLE')
    path=f'/internal/pengiriman/v1/tiket/{tid}/status'
    proof={**claims,'actor':actor,'exp':int(time.time())+2,'path':path,'contract':1,'ability':'pengiriman-status:baca'}
    encoded=base64.urlsafe_b64encode(json.dumps(proof,separators=(',',':')).encode()).decode().rstrip('=')
    sig=base64.urlsafe_b64encode(hmac.new(reader._KUNCI,encoded.encode(),hashlib.sha256).digest()).decode().rstrip('=')
    try:
        response=await reader._KLIEN.get('/api/v1/pengiriman-status',headers={'x-reader-proof':encoded,'x-reader-signature':sig,'x-status-tiket':str(tid)})
        if response.status_code!=200 or len(response.content)>1024*1024:return gagal(503,'READ_UNAVAILABLE')
        data=decode(response.json(),tid)
    except (httpx.HTTPError,ValueError,TypeError,KeyError):return gagal(503,'READ_UNAVAILABLE')
    return JSONResponse({**data,'checked_at':datetime.now(timezone.utc).isoformat()},headers={'Cache-Control':'private, no-store'})
