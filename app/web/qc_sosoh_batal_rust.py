"""Cancel only the existing sample's metadata; ambiguous dispatch never falls back."""
import hashlib,hmac,json,time
from types import SimpleNamespace
import httpx
from fastapi import HTTPException
from app.web import jeda_kondisi_rust as shared
async def _input(request,user,req):
    context=await shared._input(request,user,SimpleNamespace(proses='penyosohan:',sebab='',sebab_lain=None,catatan='',dasar='qc',kunci_kiriman='qc'),{'waktu_kejadian':None,'alasan_terlambat':''})
    return dict(auth=context['auth'],sampel_id=req.sampel_id,alasan=req.alasan)
def _headers(payload,actor,status=False):
    from hmu_identitas.ruang_data import klaim_sesi
    purpose='status-v1' if status else 'simpan-v1'
    proof=shared._b64(json.dumps({**klaim_sesi(),'actor':actor,'exp':int(time.time())+2,'path':'/qc-sosoh/batal#'+purpose+':'+hashlib.sha256(payload.encode()).hexdigest(),'contract':1,'ability':'qc-sosoh-batal:status' if status else 'qc-sosoh-batal:simpan'},separators=(',',':')).encode())
    return {'x-reader-proof':proof,'x-reader-signature':shared._b64(hmac.new(shared._KUNCI,proof.encode(),hashlib.sha256).digest())}
async def _rpc(data,status=False):
    payload=shared._b64(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode())
    try:
        r=await shared._KLIEN.post('/api/v1/qc-sosoh/'+('status-batal' if status else 'batal'),json={'payload':payload},headers=_headers(payload,data['auth']['actor'],status),follow_redirects=False);value=r.json()
        if r.status_code in (400,403,409) and isinstance(value,dict) and set(value)=={'detail'} and isinstance(value['detail'],str):raise HTTPException(r.status_code,value['detail'])
        if r.status_code!=200 or not isinstance(value,dict):raise shared._uncertain()
        return value
    except (httpx.HTTPError,ValueError,TypeError):raise shared._uncertain()
def hasil(value,req):
    if set(value)!={'sampel_id'} or value['sampel_id']!=req.sampel_id:raise shared._uncertain()
    return dict(ok=True,pesan=f"Sampel #{req.sampel_id} dibatalkan. Riwayat tetap tersimpan; estimasi mengikuti sampel yang aktif.")
async def simpan(request,user,req):
    if not shared.siap_qc_sosoh_batal() or req.sampel_id>2147483647:return None
    return hasil(await _rpc(await _input(request,user,req)),req)
async def status(request,user,req):
    data=await _input(request,user,req)
    if shared.siap_qc_sosoh_batal() and req.sampel_id<=2147483647:
        value=await _rpc(data,True)
        if value.get('state')=='absent' and set(value)=={'state'}:return value
        if value.get('state')=='saved' and set(value)=={'state','hasil'} and isinstance(value['hasil'],dict):return dict(state='saved',hasil=hasil(value['hasil'],req))
        raise shared._uncertain()
    from sqlalchemy import select
    from app.database import SessionLocal
    from app.models import SampelQcSosoh
    reason=req.alasan.strip()
    if not reason:raise HTTPException(400,'Isi alasan pembatalan, maksimal 500 karakter.')
    async with SessionLocal() as db:
        q=await db.scalar(select(SampelQcSosoh).where(SampelQcSosoh.id==req.sampel_id).with_for_update(read=True))
        if q is None:raise HTTPException(400,'Sampel tidak ditemukan atau sudah dibatalkan.')
        if not q.dibatalkan_pada:return dict(state='absent')
        if q.dibatalkan_oleh_id!=user.id or q.alasan_batal!=reason:raise HTTPException(409,'Sampel sudah dibatalkan dengan pencatat atau alasan berbeda. Periksa riwayat QC.')
        return dict(state='saved',hasil=hasil(dict(sampel_id=q.id),req))
