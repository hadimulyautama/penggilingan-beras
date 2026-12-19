"""One selected QC writer and durable replay; never Native fallback after RPC."""
from __future__ import annotations
import hashlib,hmac,json,math,re,time
from pathlib import Path
from types import SimpleNamespace
import httpx
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select,text
from app.database import SessionLocal
from app.models import PkPurchaseBatch,QcPkLuarKiriman
from app.web import jeda_kondisi_rust as shared
from app.web.qc_pk_luar_write_contract import SOURCE,SOURCES
ROOT=Path(__file__).resolve().parents[2]
def source_ok():
    try:return all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in SOURCES.items())
    except OSError:return False
def command(req):
    from app.services.mutu_pk import wajib_kualitatif
    try:q=wajib_kualitatif(butir_kuning=req.butir_kuning,gabah=req.gabah,merang=req.merang)
    except ValueError as e:raise HTTPException(400,str(e))
    note=req.catatan_lab.strip() if req.catatan_lab else None
    if note and len(note)>255:raise HTTPException(400,'Catatan lab maksimal 255 karakter.')
    return dict(version=1,kode=req.kode_batch,angka=[repr(v) if v is not None else None for v in (req.kadar_air,req.broken,req.penyusutan)],kualitatif=[q[k] for k in ('butir_kuning','gabah','merang')],catatan=note)
def encoded(c):return json.dumps(c,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def key(req):
    k=req.kunci_kiriman
    if not isinstance(k,str) or re.fullmatch(r'[A-Za-z0-9_-]{1,64}',k) is None:raise HTTPException(400,'Kunci kiriman QC tidak valid.')
    return k
def hasil(v):
    if not isinstance(v,dict) or set(v)!={'kode','jumlah','angka','kualitatif'} or not isinstance(v['kode'],str) or type(v['jumlah']) is not int or v['jumlah']<1 or not isinstance(v['angka'],list) or len(v['angka'])!=3 or not isinstance(v['kualitatif'],list) or len(v['kualitatif'])!=3:raise shared._uncertain()
    values=[]
    for x in v['angka']:
        if x is None:values.append(None);continue
        if not isinstance(x,str):raise shared._uncertain()
        try:n=float(x)
        except ValueError:raise shared._uncertain()
        if not math.isfinite(n) or not 0<n<=100:raise shared._uncertain()
        values.append(n)
    if any(q not in ('bersih','sedikit','sedang','banyak','parah') for q in v['kualitatif']):raise shared._uncertain()
    det=', '.join(f'{label} {v:g}%' for label,v in zip(('KA','broken','susut'),values) if v is not None)
    kual=', '.join(f'{label} {value}' for label,value in zip(('butir kuning','gabah','merang'),v['kualitatif']))
    return dict(ok=True,pesan=f"✓ QC *{v['kode']}* putaran {v['jumlah']} tercatat: {det or '—'} · {kual}.")
def _headers(payload,actor,status):
    from hmu_identitas.ruang_data import klaim_sesi
    purpose='status-v1' if status else 'simpan-v1'
    proof=shared._b64(json.dumps({**klaim_sesi(),'actor':actor,'exp':int(time.time())+2,'path':'/qc-pk-luar/write#'+purpose+':'+hashlib.sha256(payload.encode()).hexdigest(),'contract':1,'ability':'qc-pk-luar-write:status' if status else 'qc-pk-luar-write:simpan'},separators=(',',':')).encode())
    return {'x-reader-proof':proof,'x-reader-signature':shared._b64(hmac.new(shared._KUNCI,proof.encode(),hashlib.sha256).digest())}
async def _rpc(request,user,c,k,status):
    ctx=await shared._input(request,user,SimpleNamespace(proses='penyosohan:',sebab='',sebab_lain=None,catatan='',dasar='',kunci_kiriman=k),{'waktu_kejadian':None,'alasan_terlambat':''})
    data=dict(auth=ctx['auth'],kunci=k,permintaan=encoded(c),source=SOURCE)
    payload=shared._b64(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode())
    try:
        r=await shared._KLIEN.post('/api/v1/qc-pk-luar/'+('status' if status else 'simpan'),json={'payload':payload},headers=_headers(payload,user.id,status),follow_redirects=False);v=r.json()
        if r.status_code in (400,403,409) and isinstance(v,dict) and set(v)=={'detail'} and isinstance(v['detail'],str):raise HTTPException(r.status_code,v['detail'])
        if r.status_code!=200 or not isinstance(v,dict):raise shared._uncertain()
        return v
    except (httpx.HTTPError,ValueError,TypeError):raise shared._uncertain()
async def _native(user,req,c,k,status):
    sidik=hashlib.sha256(encoded(c).encode()).hexdigest()
    async with SessionLocal() as db:
        await db.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:k,6170138))'),dict(k=k))
        old=await db.get(QcPkLuarKiriman,k)
        if old:
            if old.pelaku_id!=user.id or old.sidik!=sidik or old.hasil.get('kode')!=c['kode']:raise HTTPException(409,'Kunci kiriman QC sudah digunakan untuk isi atau pelaku lain.')
            return dict(state='saved',hasil=old.hasil) if status else old.hasil
        if status:return dict(state='absent')
        batch=await db.scalar(select(PkPurchaseBatch).where(PkPurchaseBatch.kode_batch==c['kode']).with_for_update())
        if batch is None:raise HTTPException(400,f"PK luar {c['kode']} tidak ditemukan.")
        from app.penggilingan.gudang2.service import log_pk_qc,Gudang2Error
        try:r=await log_pk_qc(db,user=user,kode=c['kode'],kadar_air=req.kadar_air,broken=req.broken,penyusutan_persen=req.penyusutan,butir_kuning=req.butir_kuning or None,gabah=req.gabah or None,merang=req.merang or None,catatan_lab=req.catatan_lab or None,commit=False)
        except Gudang2Error as e:raise HTTPException(400,str(e))
        out=dict(kode=c['kode'],jumlah=r.qc_count,angka=c['angka'],kualitatif=c['kualitatif'])
        db.add(QcPkLuarKiriman(kunci=k,pk_purchase_batch_id=batch.id,pelaku_id=user.id,sidik=sidik,hasil=out));await db.commit();return out
async def execute(request,user,req,status=False):
    if req.kunci_kiriman is None:
        if status:raise HTTPException(400,'Kunci kiriman QC tidak valid.')
        return None
    c=command(req);k=key(req)
    use_rust=shared.siap_qc_pk_luar() and source_ok() and len(encoded(c).encode())<=32768
    v=await _rpc(request,user,c,k,status) if use_rust else await _native(user,req,c,k,status)
    if status:
        if v=={'state':'absent'}:return v
        if set(v)=={'state','hasil'} and v['state']=='saved':
            saved=v['hasil']
            if not isinstance(saved,dict) or any(saved.get(field)!=c[field] for field in ('kode','angka','kualitatif')):raise shared._uncertain()
            return dict(state='saved',hasil=hasil(saved))
        raise shared._uncertain()
    if v.get('kode')!=c['kode'] or v.get('angka')!=c['angka'] or v.get('kualitatif')!=c['kualitatif']:raise shared._uncertain()
    out=hasil(v)
    return JSONResponse(out,headers={'x-padiflow-writer':'laravel-rust/0.2.0;qc-pk-luar-write-v1'}) if use_rust else out
