"""Write-once sample result. Native fallback is only a NOT_SENT decision."""
import hashlib,hmac,json,time
from types import SimpleNamespace
import httpx
from fastapi import HTTPException
from app.web import jeda_kondisi_rust as shared
FIELDS=('kadar_air','broken_persen','md','transparant','whiteness')
def eligible(req):
    if req.sampel_id>2147483647:return False
    return all(v is None or (len(str(v))<=120 and -1000<=v.as_tuple().exponent<=1000 and not (v.is_zero() and v.is_signed())) for v in (getattr(req,k) for k in FIELDS))
async def _input(request,user,req):
    # Reuse the server's existing session/actor parser; never take actor/tenant from request data.
    context=await shared._input(request,user,SimpleNamespace(proses='penyosohan:',sebab='',sebab_lain=None,catatan='',dasar='qc',kunci_kiriman='qc'),{'waktu_kejadian':None,'alasan_terlambat':''})
    return dict(auth=context['auth'],sampel_id=req.sampel_id,angka=[str(getattr(req,k)) if getattr(req,k) is not None else None for k in FIELDS],catatan=req.catatan_lab)
def _headers(payload,actor,status=False):
    from hmu_identitas.ruang_data import klaim_sesi
    purpose='status-v1' if status else 'simpan-v1'
    proof=shared._b64(json.dumps({**klaim_sesi(),'actor':actor,'exp':int(time.time())+2,'path':'/qc-sosoh/hasil#'+purpose+':'+hashlib.sha256(payload.encode()).hexdigest(),'contract':1,'ability':'qc-sosoh-hasil:status' if status else 'qc-sosoh-hasil:simpan'},separators=(',',':')).encode())
    return {'x-reader-proof':proof,'x-reader-signature':shared._b64(hmac.new(shared._KUNCI,proof.encode(),hashlib.sha256).digest())}
async def _rpc(data,status=False):
    payload=shared._b64(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode())
    try:
        r=await shared._KLIEN.post('/api/v1/qc-sosoh/'+('status-hasil' if status else 'hasil'),json={'payload':payload},headers=_headers(payload,data['auth']['actor'],status),follow_redirects=False)
        value=r.json()
        if r.status_code in (400,403,409) and isinstance(value,dict) and set(value)=={'detail'} and isinstance(value['detail'],str):raise HTTPException(r.status_code,value['detail'])
        if r.status_code!=200 or not isinstance(value,dict):raise shared._uncertain()
        return value
    except (httpx.HTTPError,ValueError,TypeError):raise shared._uncertain()
async def simpan(request,user,req):
    if not shared.siap_qc_sosoh_hasil() or not eligible(req):return None
    result=await _rpc(await _input(request,user,req))
    if set(result)!={'sampel_id','jenis'} or result['sampel_id']!=req.sampel_id or not isinstance(result['jenis'],str):raise shared._uncertain()
    return result
async def status(request,user,req):
    data=await _input(request,user,req)
    if shared.siap_qc_sosoh_hasil() and eligible(req):
        result=await _rpc(data,True)
        if result.get('state') not in ('saved','absent'):raise shared._uncertain()
        return result
    from sqlalchemy import select
    from app.database import SessionLocal
    from app.models import SampelQcSosoh
    from app.services import qc_sosoh as svc
    values={k:svc.angka_qc(k,getattr(req,k)) for k in FIELDS};values['catatan_lab']=(req.catatan_lab or '').strip() or None
    async with SessionLocal() as db:
        q=await db.scalar(select(SampelQcSosoh).where(SampelQcSosoh.id==req.sampel_id).with_for_update(read=True).execution_options(populate_existing=True))
        if q is None:raise HTTPException(400,'Sampel QC sosoh tidak ditemukan.')
        if q.dibatalkan_pada:raise HTTPException(400,'Sampel ini sudah dibatalkan; hasil QC tidak dapat ditambahkan.')
        if not q.hasil_pada:return {'state':'absent'}
        if q.pemeriksa_id!=user.id or any(getattr(q,k)!=v for k,v in values.items()):raise HTTPException(409,'Hasil sampel sudah tercatat dengan pemeriksa atau nilai berbeda. Periksa riwayat QC; jangan menimpa hasil.')
        return {'state':'saved','hasil':{'sampel_id':q.id,'jenis':q.jenis}}
