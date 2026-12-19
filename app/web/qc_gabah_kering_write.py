"""One selected writer, durable replay, never fallback after a Rust dispatch."""
from __future__ import annotations
import hashlib,hmac,json,math,re,time
from types import SimpleNamespace
import httpx
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select,text
from app.database import SessionLocal
from app.models import PurchaseBatch,QcGabahKiriman
from app.web import jeda_kondisi_rust as shared

def command(aksi,p):
    c=dict(aksi=aksi,kode=str(p.get('kode_batch') or '').strip(),air1=None,air2=None,
           biji=None,densiti=None,alasan='',dasar='')
    if aksi=='catat':
        try:a,b=float(p.get('kadar_air_1')),float(p.get('kadar_air_2'))
        except (TypeError,ValueError):raise HTTPException(400,'Dua pembacaan kadar air wajib diisi.')
        if not 0<=a<=100 or not 0<=b<=100:raise HTTPException(400,'Kadar air harus antara 0–100%.')
        # Python repr preserves the exact input float before Numeric(5,2) storage.
        c.update(air1=repr(a),air2=repr(b),biji=p.get('biji_hijau'),densiti=p.get('densiti'))
        from app.penggilingan.gudang1.services.qc_gabah import BIJI_HIJAU,DENSITI
        if not isinstance(c['biji'],str) or c['biji'] not in BIJI_HIJAU:raise HTTPException(400,'Pilih kondisi biji hijau.')
        if not isinstance(c['densiti'],str) or c['densiti'] not in DENSITI:raise HTTPException(400,'Pilih densiti gabah.')
    else:c.update(alasan=str(p.get('alasan') or '').strip(),dasar=str(p.get('dasar') or ''))
    return c

def encoded(c):return json.dumps(c,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def key(p):
    k=p.get('kunci_kiriman')
    if not isinstance(k,str) or re.fullmatch(r'[A-Za-z0-9_-]{1,64}',k) is None:raise HTTPException(400,'Kunci kiriman QC tidak valid.')
    return k

def hasil(v):
    if not isinstance(v,dict) or set(v)!={'aksi','kode','jumlah','rata'} or v['aksi'] not in ('catat','tutup') or not isinstance(v['kode'],str) or type(v['jumlah']) is not int or not 1<=v['jumlah']<=5:raise shared._uncertain()
    if v['aksi']=='catat':
        if not isinstance(v['rata'],str):raise shared._uncertain()
        try:rata=float(v['rata'])
        except ValueError:raise shared._uncertain()
        if not math.isfinite(rata) or not 0<=rata<=100:raise shared._uncertain()
        pesan=f"✓ QC *{v['kode']}* tercatat · pencatatan {v['jumlah']}/5 · rata-rata kadar air {rata:.2f}%"
    else:
        if v['rata'] is not None or v['jumlah']>=5:raise shared._uncertain()
        pesan=f"✓ Proses QC *{v['kode']}* ditutup · {v['jumlah']}/5 pencatatan"
    return dict(ok=True,pesan=pesan)

def _headers(payload,actor,status):
    from hmu_identitas.ruang_data import klaim_sesi
    purpose='status-v1' if status else 'simpan-v1'
    proof=shared._b64(json.dumps({**klaim_sesi(),'actor':actor,'exp':int(time.time())+2,
        'path':'/qc-gabah-kering/write#'+purpose+':'+hashlib.sha256(payload.encode()).hexdigest(),
        'contract':1,'ability':'qc-gabah-kering-write:status' if status else 'qc-gabah-kering-write:simpan'},separators=(',',':')).encode())
    return {'x-reader-proof':proof,'x-reader-signature':shared._b64(hmac.new(shared._KUNCI,proof.encode(),hashlib.sha256).digest())}

async def _rpc(request,user,c,k,status):
    context=await shared._input(request,user,SimpleNamespace(proses='giling:',sebab='',sebab_lain=None,catatan='',dasar='',kunci_kiriman=k),{'waktu_kejadian':None,'alasan_terlambat':''})
    data=dict(auth=context['auth'],kunci=k,permintaan=encoded(c))
    payload=shared._b64(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode())
    try:
        r=await shared._KLIEN.post('/api/v1/qc-gabah-kering/'+('status' if status else 'simpan'),json={'payload':payload},headers=_headers(payload,user.id,status),follow_redirects=False)
        v=r.json()
        if r.status_code in (400,403,409) and isinstance(v,dict) and set(v)=={'detail'} and isinstance(v['detail'],str):raise HTTPException(r.status_code,v['detail'])
        if r.status_code!=200 or not isinstance(v,dict):raise shared._uncertain()
        return v
    except (httpx.HTTPError,ValueError,TypeError):raise shared._uncertain()

async def _native(db,user,batch,c,k,status):
    sidik=hashlib.sha256(encoded(c).encode()).hexdigest()
    old=await db.get(QcGabahKiriman,k)
    if old:
        if (old.purchase_batch_id,old.pelaku_id,old.aksi,old.sidik)!=(batch.id,user.id,c['aksi'],sidik):raise HTTPException(409,'Kunci kiriman QC sudah digunakan untuk isi atau pelaku lain.')
        return dict(state='saved',hasil=old.hasil) if status else old.hasil
    if status:return dict(state='absent')
    from app.penggilingan.gudang1.services.qc_gabah import catat_qc_gabah,tutup_qc_gabah
    if c['aksi']=='catat':
        _,rata,n=await catat_qc_gabah(db,user=user,kode_batch=c['kode'],kadar_air_1=c['air1'],kadar_air_2=c['air2'],biji_hijau=c['biji'],densiti=c['densiti'],commit=False)
    else:
        _,n=await tutup_qc_gabah(db,user=user,kode_batch=c['kode'],alasan=c['alasan'],dasar=c['dasar'],commit=False);rata=None
    v=dict(aksi=c['aksi'],kode=c['kode'],jumlah=n,rata=repr(rata) if rata is not None else None)
    db.add(QcGabahKiriman(kunci=k,purchase_batch_id=batch.id,pelaku_id=user.id,aksi=c['aksi'],sidik=sidik,hasil=v))
    await db.commit()
    return v

async def execute(request,user,aksi,p,status=False):
    # Missing key is the existing legacy contract, selected before any Rust request.
    if 'kunci_kiriman' not in p:
        if status:raise HTTPException(400,'Kunci kiriman QC tidak valid.')
        return None
    c=command(aksi,p);k=key(p)
    async with SessionLocal() as db:
        batch=await db.scalar(select(PurchaseBatch).where(PurchaseBatch.kode_batch==c['kode']))
        if batch is None:raise HTTPException(400,'Truk gabah tidak ditemukan atau sudah dibatalkan.')
        dry=batch.kondisi_gabah=='kering'
        # Basah close stays Native; its shared confirmation keeps durable replay too.
        if not dry and aksi=='catat':return None
        use_rust=dry and shared.siap_qc_gabah_kering() and len(encoded(c).encode())<=32768
        if use_rust:
            v=await _rpc(request,user,c,k,status)
        else:
            await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 6170137))"),dict(k=k))
            batch=await db.scalar(select(PurchaseBatch).where(PurchaseBatch.id==batch.id).with_for_update())
            v=await _native(db,user,batch,c,k,status)
    if status:
        if v=={'state':'absent'}:return v
        if set(v)=={'state','hasil'} and v['state']=='saved':return dict(state='saved',hasil=hasil(v['hasil']))
        raise shared._uncertain()
    if v.get('aksi')!=aksi or v.get('kode')!=c['kode']:raise shared._uncertain()
    answer=hasil(v)
    return JSONResponse(answer,headers={"x-padiflow-writer":"laravel-rust/0.2.0;qc-gabah-kering-write-v1"}) if use_rust else answer
