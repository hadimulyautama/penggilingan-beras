"""Pengeringan resume transport on the existing writer lifecycle; NOT_SENT is explicit."""
from __future__ import annotations
import hashlib,hmac,json,time
import httpx
from fastapi import HTTPException
from app.web import jeda_kondisi_rust as shared

def _headers(payload,actor,status=False):
    from hmu_identitas.ruang_data import klaim_sesi
    purpose='status-v1' if status else 'simpan-v1'
    proof=shared._b64(json.dumps({**klaim_sesi(),'actor':actor,'exp':int(time.time())+2,
        'path':'/jeda-lanjutkan/pengeringan#'+purpose+':'+hashlib.sha256(payload.encode()).hexdigest(),
        'contract':1,'ability':'jeda-lanjutkan:status' if status else 'jeda-lanjutkan:simpan'},separators=(',',':')).encode())
    return {'x-reader-proof':proof,'x-reader-signature':shared._b64(hmac.new(shared._KUNCI,proof.encode(),hashlib.sha256).digest())}

def _kind(req):
    if shared._kind(req)!='pengeringan':raise HTTPException(403,'Akses tidak tersedia.')

async def _rpc(data,status=False):
    payload=shared._b64(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode())
    try:
        response=await shared._KLIEN.post('/api/v1/jeda-lanjutkan/'+('status-pengeringan' if status else 'pengeringan'),json={'payload':payload},headers=_headers(payload,data['auth']['actor'],status),follow_redirects=False)
        value=response.json()
        if response.status_code in (403,409) and set(value)=={'detail'} and isinstance(value['detail'],str):raise HTTPException(response.status_code,value['detail'])
        if response.status_code!=200:raise shared._uncertain()
        return value
    except (httpx.HTTPError,ValueError,TypeError):raise shared._uncertain()

async def _input(request,user,req,timing):
    from types import SimpleNamespace
    canonical=SimpleNamespace(proses=req.proses,sebab='',sebab_lain=None,catatan='',dasar=req.dasar,kunci_kiriman=req.kunci_kiriman)
    return await shared._input(request,user,canonical,timing)

async def simpan(request,user,req,timing):
    _kind(req)
    if not shared.siap_lanjutkan_pengeringan():return None
    data=await _input(request,user,req,timing)
    if len(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode())>32768:return None
    result=await _rpc(data)
    if set(result)!={'ok','pesan','hasil'} or result['ok'] is not True or not isinstance(result['pesan'],str):raise shared._uncertain()
    return {'ok':True,'pesan':result['pesan']}

async def status(request,user,req,timing):
    _kind(req);data=await _input(request,user,req,timing)
    if shared.siap_lanjutkan_pengeringan() and len(json.dumps(data,ensure_ascii=False).encode())<=32768:
        result=await _rpc(data,True)
        if result.get('state') not in ('saved','absent'):raise shared._uncertain()
        return result
    from sqlalchemy import select
    from app.database import SessionLocal
    from app.models import JedaCatatan
    fingerprint=hashlib.sha256(json.dumps(['pengeringan',data['kode'],'lanjutkan','',None,data['waktu'],data['alasan'],''],sort_keys=True).encode()).hexdigest()
    async with SessionLocal() as db:
        event=await db.scalar(select(JedaCatatan).where(JedaCatatan.kunci_kiriman==data['kunci']))
        if event is None:return {'state':'absent'}
        if (event.dicatat_oleh!=user.id or event.sidik_payload!=fingerprint or event.dibatalkan_pada or not event.hasil or event.hasil.get('jenis')!='pengeringan' or event.hasil.get('kode')!=data['kode']):raise HTTPException(409,'Kiriman ini sudah dipakai atau dibatalkan. Buka formulir baru.')
        return {'state':'saved','hasil':event.hasil}
