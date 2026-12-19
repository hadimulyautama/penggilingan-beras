"""Complete read-only detail inputs with an all-or-Native Rust estimate."""
import base64,hashlib,hmac,json,os,time
from pathlib import Path
import httpx
from app import models as M
from app.web import pelanggan_rust as reader,qc_rust
from app.web.qc_sosoh_detail_contract import SOURCE,SOURCES
from app.services import qc_sosoh as native

ROOT=Path(__file__).resolve().parents[2]
KEYS={'contract','source','process','catalog','byproducts','samples','outputs','pauses','names','active_ids','waiting','provisional','read_only','isolation'}
def source_ok():
    try:return all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==value for p,value in SOURCES.items())
    except OSError:return False
def b64(raw):return base64.urlsafe_b64encode(raw).decode().rstrip('=')
def _inputs(data,proc):
    if not isinstance(data,dict) or set(data)!=KEYS or type(data['contract']) is not int or data['contract']!=1 or data['source']!=SOURCE or data['read_only'] is not True or data['isolation']!='repeatable read':raise ValueError('QC detail contract')
    parent=qc_rust.model(M.PolishingProcess,data['process'])
    if parent.id!=proc.id or parent.kode_proses!=proc.kode_proses:raise ValueError('QC parent')
    def rows(name,cls,sort=None):
        raw=data[name]
        if not isinstance(raw,list):raise ValueError('QC rows')
        values=[qc_rust.model(cls,r) for r in raw]
        if len({r.id for r in values})!=len(values):raise ValueError('QC duplicate')
        if sort and values!=sorted(values,key=sort):raise ValueError('QC order')
        return values
    catalog=rows('catalog',M.RiceQualityStandard,lambda r:(r.urutan,r.id))
    samples=rows('samples',M.SampelQcSosoh,lambda r:(r.waktu_sampel,r.id))
    outputs=rows('outputs',M.PolishingOutputLog,lambda r:(r.waktu_update,r.id))
    pauses=rows('pauses',M.JedaProses,lambda r:r.id)
    if any(r.polishing_process_id!=parent.id for r in [*samples,*outputs,*pauses]) or any(r.dibatalkan_pada for r in pauses):raise ValueError('QC foreign relation')
    active=[r.id for r in samples if not r.dibatalkan_pada]
    if not isinstance(data['active_ids'],list) or any(type(x) is not int for x in data['active_ids']) or data['active_ids']!=active:raise ValueError('QC active set')
    waiting=sum(r.hasil_pada is None for r in samples if not r.dibatalkan_pada)
    if type(data['waiting']) is not int or data['waiting']!=waiting or type(data['provisional']) is not bool or data['provisional']!=(parent.status!='selesai'):raise ValueError('QC counters')
    names={};allowed={r.pengambil_id for r in samples}|{r.pemeriksa_id for r in samples if r.pemeriksa_id}
    if not isinstance(data['names'],list):raise ValueError('QC people')
    for row in data['names']:
        if not isinstance(row,list) or len(row)!=2 or type(row[0]) is not int or row[0] not in allowed or row[0] in names or row[1] is not None and not isinstance(row[1],str):raise ValueError('QC actor')
        names[row[0]]=row[1]
    byproducts=data['byproducts']
    if not isinstance(byproducts,list) or any(not isinstance(r,dict) for r in byproducts):raise ValueError('QC master')
    # Same request-local context side effects as existing daftar(), no shared cache.
    from app.services import spesifikasi_beras as rice,jenis_hasil_samping as side
    rice._nama.set({r.kode:r.nama for r in catalog});side._katalog.set(byproducts)
    labels={r.kode:r.nama for r in catalog};labels['beras_b']='Beras B'
    return parent,labels,samples,outputs,names,pauses

def decode(data,proc):
    parent,labels,samples,outputs,names,pauses=_inputs(data,proc)
    return native.proyeksi_data(parent,labels,samples,outputs,names,pauses,sampai=parent.waktu_selesai or native.now_local())

async def baca(request,proc,*,db=None):
    from app.web.portal.scope import is_customer_read
    from app.web.qc_bertahap import boleh
    from hmu_identitas.ruang_data import klaim_sesi
    if is_customer_read(request) or os.environ.get('PADIFLOW_RUST_QC_DETAIL','1')!='1' or not source_ok() or not reader._aktif() or reader._KLIEN is None or reader._KUNCI is None or reader._PROSES is None or reader._PROSES.returncode is not None:return None
    account=getattr(request.state,'akun',None);claims=klaim_sesi()
    if account is None or not claims:return None
    if db is not None:
        # Identical Native predicate used by qc_bertahap.boleh for this kind.
        from app.services.cakupan_fasilitas import boleh_jenis
        permitted=await boleh_jenis(db,account.user,'penyosohan')
    else:permitted=await boleh(account.user,'beras-hasil-sosoh')
    if not permitted:return None
    from app.database import SessionLocal
    try:
        # The authorized caller already holds its detail read connection.
        # Reuse it for scope reads instead of waiting for another pool slot.
        if db is not None:
            if db.get_bind().dialect.name!='postgresql':return None
            all_,warehouses=await qc_rust.warehouse_scope(db,account.user)
        else:
            async with SessionLocal() as scope_db:
                if scope_db.get_bind().dialect.name!='postgresql':return None
                all_,warehouses=await qc_rust.warehouse_scope(scope_db,account.user)
        p=dict(id=proc.id,kode=proc.kode_proses,all=all_,warehouses=warehouses,source=SOURCE)
        raw=b64(json.dumps(p,separators=(',',':')).encode())
        path='/qc-sosoh/detail?baca='+hashlib.sha256(raw.encode()).hexdigest()
        proof=b64(json.dumps({**claims,'actor':account.user.id,'exp':int(time.time())+2,'path':path,'contract':1,'ability':'qc-sosoh-detail:baca'},separators=(',',':')).encode())
        sig=b64(hmac.new(reader._KUNCI,proof.encode(),hashlib.sha256).digest())
        response=await reader._KLIEN.get('/api/v1/qc-sosoh-detail',headers={'x-reader-proof':proof,'x-reader-signature':sig,'x-reader-params':raw},follow_redirects=False)
        if response.status_code!=200 or len(response.content)>16*1024*1024:return None
        parent,labels,samples,outputs,names,pauses=_inputs(response.json(),proc)
        from app.web.qc_sosoh_estimasi_rust import project
        return await project(request,claims,account.user.id,parent,labels,samples,outputs,names,pauses,cutoff=parent.waktu_selesai or native.now_local())
    except (httpx.HTTPError,ValueError,TypeError,KeyError,OverflowError,AttributeError,ArithmeticError):return None

async def data_proses(request,db,proc):
    data=await baca(request,proc,db=db)
    request.state.qc_sosoh_detail_reader='laravel-rust' if data is not None else 'native'
    return data if data is not None else await native.data_proses(db,proc)

def tandai(response,request):
    from app.web.portal.scope import is_customer_read
    if not is_customer_read(request):
        response.headers['X-PadiFlow-QC-Detail-Reader']=getattr(request.state,'qc_sosoh_detail_reader','native')
        response.headers['X-PadiFlow-QC-Estimate-Reader']=getattr(request.state,'qc_sosoh_estimate_reader','native')
    return response
