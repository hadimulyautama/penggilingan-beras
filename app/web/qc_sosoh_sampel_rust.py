"""Sample identity remains in the existing process/key row; no post-dispatch fallback."""
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import hashlib,hmac,json,time
from types import SimpleNamespace
import httpx
from fastapi import HTTPException
from app.web import jeda_kondisi_rust as shared

def eligible(req):
    return bool(req.kunci_kiriman and len(req.kode_proses)<=1024 and len(req.jenis)<=20)
def _waktu(req):
    from app.database import now_local
    from app.config import settings
    value=req.waktu_sampel or now_local()
    return value if value.tzinfo else value.replace(tzinfo=ZoneInfo(settings.app_timezone))
async def _input(request,user,req):
    context=await shared._input(request,user,SimpleNamespace(proses='penyosohan:',sebab='',sebab_lain=None,catatan='',dasar='qc',kunci_kiriman='qc'),{'waktu_kejadian':None,'alasan_terlambat':''})
    return dict(auth=context['auth'],kode=req.kode_proses,jenis=req.jenis,waktu=_waktu(req).isoformat(),kunci=req.kunci_kiriman)
def _headers(payload,actor,status=False):
    from hmu_identitas.ruang_data import klaim_sesi
    purpose='status-v1' if status else 'simpan-v1'
    proof=shared._b64(json.dumps({**klaim_sesi(),'actor':actor,'exp':int(time.time())+2,'path':'/qc-sosoh/sampel#'+purpose+':'+hashlib.sha256(payload.encode()).hexdigest(),'contract':1,'ability':'qc-sosoh-sampel:status' if status else 'qc-sosoh-sampel:simpan'},separators=(',',':')).encode())
    return {'x-reader-proof':proof,'x-reader-signature':shared._b64(hmac.new(shared._KUNCI,proof.encode(),hashlib.sha256).digest())}
async def _rpc(data,status=False):
    payload=shared._b64(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode())
    try:
        r=await shared._KLIEN.post('/api/v1/qc-sosoh/'+('status-sampel' if status else 'sampel'),json={'payload':payload},headers=_headers(payload,data['auth']['actor'],status),follow_redirects=False)
        value=r.json()
        if r.status_code in (400,403,409) and isinstance(value,dict) and set(value)=={'detail'} and isinstance(value['detail'],str):raise HTTPException(r.status_code,value['detail'])
        if r.status_code!=200 or not isinstance(value,dict):raise shared._uncertain()
        return value
    except (httpx.HTTPError,ValueError,TypeError):raise shared._uncertain()
def hasil(value):
    if set(value)!={'sampel_id','jenis','waktu_sampel','label','baru'} or not isinstance(value['sampel_id'],int) or value['sampel_id']<=0 or not all(isinstance(value[k],str) for k in ('jenis','waktu_sampel','label')) or not isinstance(value['baru'],bool):raise shared._uncertain()
    try:waktu=datetime.fromisoformat(value['waktu_sampel'])
    except (ValueError,TypeError):raise shared._uncertain()
    if waktu.tzinfo is None:raise shared._uncertain()
    if not value['baru']:waktu=waktu.astimezone(timezone.utc)
    return dict(ok=True,sampel_id=value['sampel_id'],jenis=value['jenis'],waktu_sampel=waktu.isoformat(),pesan=f"Sampel #{value['sampel_id']} · {value['label']} tercatat. Hasil QC dapat diisi setelah pemeriksaan selesai.")
async def simpan(request,user,req):
    if not shared.siap_qc_sosoh_sampel() or not eligible(req):return None
    value=await _rpc(await _input(request,user,req))
    if value.get('jenis')!=req.jenis:raise shared._uncertain()
    return hasil(value)
async def status(request,user,req):
    if not req.kunci_kiriman:raise HTTPException(400,'Kunci pengiriman sampel tidak valid.')
    data=await _input(request,user,req)
    if shared.siap_qc_sosoh_sampel() and eligible(req):
        value=await _rpc(data,True)
        if value.get('state')=='absent' and set(value)=={'state'}:return value
        if value.get('state')=='saved' and set(value)=={'state','hasil'} and isinstance(value['hasil'],dict) and value['hasil'].get('jenis')==req.jenis:return dict(state='saved',hasil=hasil(value['hasil']))
        raise shared._uncertain()
    from sqlalchemy import select
    from app.database import SessionLocal
    from app.models import PolishingProcess,SampelQcSosoh
    from app.services import qc_sosoh as svc
    async with SessionLocal() as db:
        proc=await db.scalar(select(PolishingProcess).where(PolishingProcess.kode_proses==req.kode_proses).with_for_update(read=True))
        if proc is None:raise HTTPException(400,'Pilih jenis beras yang diambil sampelnya.')
        q=await db.scalar(select(SampelQcSosoh).where(SampelQcSosoh.polishing_process_id==proc.id,SampelQcSosoh.kunci_kiriman==req.kunci_kiriman))
        if q is None:return dict(state='absent')
        if q.jenis!=req.jenis:raise HTTPException(400,'Kiriman ini sudah digunakan untuk sampel jenis lain.')
        await svc.daftar(db,termasuk_nonaktif=True)
        return dict(state='saved',hasil=hasil(dict(sampel_id=q.id,jenis=q.jenis,waktu_sampel=q.waktu_sampel.isoformat(),label=svc.label_jenis(q.jenis),baru=False)))
