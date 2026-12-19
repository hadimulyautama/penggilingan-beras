"""Transport transisi untuk satu penulis Rust; tidak pernah fallback sesudah kiriman."""
from __future__ import annotations
import asyncio,base64,hashlib,hmac,json,logging,os,secrets,socket,time
from contextlib import suppress
from pathlib import Path
import httpx
from fastapi import HTTPException
log=logging.getLogger(__name__)
_PROSES=_KLIEN=_KUNCI=_INSTANCE=None
_READY=False
_CAPABILITIES=set()
_HALT_CAPABILITIES=set();_RESUME_CAPABILITIES=set();_QC_CAPABILITY=False;_QC_SAMPLE_CAPABILITY=False;_QC_CANCEL_CAPABILITY=False;_QC_GABAH_CAPABILITY=False;_QC_PK_LUAR_CAPABILITY=False
def aktif(jenis='giling'):
    flag={'giling':'PADIFLOW_JEDA_KONDISI_RUST','penyosohan':'PADIFLOW_JEDA_KONDISI_SOSOH_RUST','pengeringan':'PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST'}.get(jenis)
    return bool(flag and os.environ.get(flag,'1')=='1')
def _kind(req):
    jenis=(req.proses or '').partition(':')[0].strip()
    if jenis not in ('giling','penyosohan','pengeringan'):raise HTTPException(403,'Akses tidak tersedia.')
    return jenis
def _b64(value):return base64.urlsafe_b64encode(value).decode().rstrip('=')
def siap(jenis='giling'):return bool(aktif(jenis) and jenis in _CAPABILITIES and _READY and _KLIEN is not None and _PROSES is not None and _PROSES.returncode is None)
def siap_hentikan_giling():
    return bool(os.environ.get("PADIFLOW_JEDA_HENTIKAN_GILING_RUST","1")=="1" and "giling" in _HALT_CAPABILITIES and _READY and _KLIEN is not None and _PROSES is not None and _PROSES.returncode is None)
def siap_lanjutkan_giling():
    return bool(os.environ.get("PADIFLOW_JEDA_LANJUTKAN_GILING_RUST","1")=="1" and "giling" in _RESUME_CAPABILITIES and _READY and _KLIEN is not None and _PROSES is not None and _PROSES.returncode is None)
def siap_hentikan_sosoh():
    return bool(os.environ.get("PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST","1")=="1" and "penyosohan" in _HALT_CAPABILITIES and _READY and _KLIEN is not None and _PROSES is not None and _PROSES.returncode is None)
def siap_lanjutkan_sosoh():
    return bool(os.environ.get("PADIFLOW_JEDA_LANJUTKAN_SOSOH_RUST","1")=="1" and "penyosohan" in _RESUME_CAPABILITIES and _READY and _KLIEN is not None and _PROSES is not None and _PROSES.returncode is None)
def siap_hentikan_pengeringan():
    return bool(os.environ.get("PADIFLOW_JEDA_HENTIKAN_PENGERINGAN_RUST","1")=="1" and "pengeringan" in _HALT_CAPABILITIES and _READY and _KLIEN is not None and _PROSES is not None and _PROSES.returncode is None)
def siap_lanjutkan_pengeringan():
    return bool(os.environ.get("PADIFLOW_JEDA_LANJUTKAN_PENGERINGAN_RUST","1")=="1" and "pengeringan" in _RESUME_CAPABILITIES and _READY and _KLIEN is not None and _PROSES is not None and _PROSES.returncode is None)
def siap_qc_sosoh_hasil():
    return bool(os.environ.get("PADIFLOW_QC_SOSOH_HASIL_RUST","1")=="1" and _QC_CAPABILITY and _READY and _KLIEN is not None and _PROSES is not None and _PROSES.returncode is None)
def siap_qc_sosoh_sampel():
    return bool(os.environ.get("PADIFLOW_QC_SOSOH_SAMPEL_RUST","1")=="1" and _QC_SAMPLE_CAPABILITY and _READY and _KLIEN is not None and _PROSES is not None and _PROSES.returncode is None)
def siap_qc_sosoh_batal():
    return bool(os.environ.get("PADIFLOW_QC_SOSOH_BATAL_RUST","1")=="1" and _QC_CANCEL_CAPABILITY and _READY and _KLIEN is not None and _PROSES is not None and _PROSES.returncode is None)
def siap_qc_gabah_kering():
    return bool(os.environ.get('PADIFLOW_QC_GABAH_KERING_WRITE_RUST','1')=='1' and _QC_GABAH_CAPABILITY and _READY and _KLIEN is not None and _PROSES is not None and _PROSES.returncode is None)
def siap_qc_pk_luar():
    return bool(os.environ.get('PADIFLOW_QC_PK_LUAR_WRITE_RUST','1')=='1' and _QC_PK_LUAR_CAPABILITY and _READY and _KLIEN is not None and _PROSES is not None and _PROSES.returncode is None)
async def mulai():
    global _PROSES,_KLIEN,_KUNCI,_INSTANCE,_READY,_CAPABILITIES,_HALT_CAPABILITIES,_RESUME_CAPABILITIES,_QC_CAPABILITY,_QC_SAMPLE_CAPABILITY,_QC_CANCEL_CAPABILITY,_QC_GABAH_CAPABILITY,_QC_PK_LUAR_CAPABILITY
    if (not any(aktif(k) for k in ('giling','penyosohan','pengeringan')) and os.environ.get('PADIFLOW_JEDA_HENTIKAN_GILING_RUST','1')!='1' and os.environ.get('PADIFLOW_JEDA_LANJUTKAN_GILING_RUST','1')!='1' and os.environ.get('PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST','1')!='1' and os.environ.get('PADIFLOW_JEDA_LANJUTKAN_SOSOH_RUST','1')!='1' and os.environ.get('PADIFLOW_JEDA_HENTIKAN_PENGERINGAN_RUST','1')!='1' and os.environ.get('PADIFLOW_JEDA_LANJUTKAN_PENGERINGAN_RUST','1')!='1' and os.environ.get('PADIFLOW_QC_SOSOH_HASIL_RUST','1')!='1' and os.environ.get('PADIFLOW_QC_SOSOH_SAMPEL_RUST','1')!='1' and os.environ.get('PADIFLOW_QC_SOSOH_BATAL_RUST','1')!='1' and os.environ.get('PADIFLOW_QC_GABAH_KERING_WRITE_RUST','1')!='1' and os.environ.get('PADIFLOW_QC_PK_LUAR_WRITE_RUST','1')!='1') or _PROSES is not None:return
    from app.config import settings
    from app.web.security import _kunci
    from hmu_identitas.ruang_data import klaim_sesi
    binary=Path(os.environ.get('PADIFLOW_JEDA_KONDISI_BIN','/app/bin/padiflow-jeda-kondisi'))
    claims=klaim_sesi()
    if not binary.is_file() or not claims:return
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    secret=hmac.new(_kunci(),b'padiflow:rust:jeda-kondisi:v1',hashlib.sha256).hexdigest()
    _KUNCI=secret.encode();_INSTANCE=secrets.token_hex(16)
    env={**os.environ,'PADIFLOW_RUST_SECRET':secret,'PADIFLOW_RUST_INSTANCE':_INSTANCE,
         'HMU_COMPANY_ID':str(claims['company_id']),'HMU_RUANG_DATA':claims['ruang_id'],
         'DATABASE_URL':settings.database_url,'APP_ENV':'production','APP_DEBUG':'false',
         'APP_KEY':'base64:'+base64.b64encode(hashlib.sha256((secret+':app-key').encode()).digest()).decode(),
         'APP_URL':f'http://127.0.0.1:{port}','TOKIO_WORKER_THREADS':'1','SERVER_SHUTDOWN_TIMEOUT':'2'}
    try:
        _PROSES=await asyncio.create_subprocess_exec(str(binary),'serve','--host','127.0.0.1','--port',str(port),env=env)
        _KLIEN=httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}',trust_env=False,timeout=4,
            limits=httpx.Limits(max_connections=4,max_keepalive_connections=2))
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            if _PROSES.returncode is not None:break
            try:
                r=await _KLIEN.get('/api/jeda-kondisi/readiness',headers={'x-reader-instance':_INSTANCE})
                d=r.json()
                if r.status_code==200 and d.get('instance')==_INSTANCE and d.get('database')=='write-ready' and d.get('contract')=='jeda-kondisi-v1':
                    kinds=d.get('kondisi_jenis',['giling'])
                    if not isinstance(kinds,list) or any(not isinstance(k,str) for k in kinds):raise ValueError('Writer capabilities invalid')
                    _CAPABILITIES=set(kinds) & {'giling','penyosohan','pengeringan'}
                    halts=d.get('hentikan_jenis',[])
                    if not isinstance(halts,list) or any(not isinstance(k,str) for k in halts):raise ValueError('Writer halt capabilities invalid')
                    _HALT_CAPABILITIES=set(halts) & {'giling','penyosohan','pengeringan'}
                    resumes=d.get('lanjutkan_jenis',[])
                    if not isinstance(resumes,list) or any(not isinstance(k,str) for k in resumes):raise ValueError('Writer resume capabilities invalid')
                    _RESUME_CAPABILITIES=set(resumes) & {'giling','penyosohan','pengeringan'}
                    _QC_CAPABILITY=d.get("qc_sosoh_hasil_v1") is True
                    _QC_SAMPLE_CAPABILITY=d.get("qc_sosoh_sampel_v1") is True
                    _QC_CANCEL_CAPABILITY=d.get("qc_sosoh_batal_v1") is True
                    _QC_GABAH_CAPABILITY=d.get("qc_gabah_kering_write_v1") is True
                    _QC_PK_LUAR_CAPABILITY=d.get("qc_pk_luar_write_v1") is True
                    _READY=True
                    for jenis in ('giling','penyosohan','pengeringan'):
                        if siap(jenis):log.info('Jeda kondisi %s: writer Rust siap',jenis)
                    if siap_hentikan_giling():log.info('Jeda hentikan giling: writer Rust siap')
                    if siap_hentikan_sosoh():log.info('Jeda hentikan penyosohan: writer Rust siap')
                    if siap_hentikan_pengeringan():log.info('Jeda hentikan pengeringan: writer Rust siap')
                    if siap_lanjutkan_giling():log.info('Jeda lanjutkan giling: writer Rust siap')
                    if siap_lanjutkan_sosoh():log.info('Jeda lanjutkan penyosohan: writer Rust siap')
                    if siap_lanjutkan_pengeringan():log.info('Jeda lanjutkan pengeringan: writer Rust siap')
                    if siap_qc_sosoh_hasil():log.info('QC hasil sosoh: writer Rust siap')
                    if siap_qc_sosoh_sampel():log.info('QC sampel sosoh: writer Rust siap')
                    if siap_qc_sosoh_batal():log.info('QC batal sosoh: writer Rust siap')
                    if siap_qc_gabah_kering():log.info('QC gabah kering: writer Rust siap')
                    if siap_qc_pk_luar():log.info('QC PK luar: writer Rust siap')
                    return
            except (httpx.HTTPError,ValueError):pass
            await asyncio.sleep(.1)
    except (OSError,ValueError):pass
    await tutup()
async def tutup():
    global _PROSES,_KLIEN,_KUNCI,_INSTANCE,_READY,_CAPABILITIES,_HALT_CAPABILITIES,_RESUME_CAPABILITIES,_QC_CAPABILITY,_QC_SAMPLE_CAPABILITY,_QC_CANCEL_CAPABILITY,_QC_GABAH_CAPABILITY,_QC_PK_LUAR_CAPABILITY
    p,c=_PROSES,_KLIEN
    _PROSES=_KLIEN=_KUNCI=_INSTANCE=None;_READY=False;_CAPABILITIES=set();_HALT_CAPABILITIES=set();_RESUME_CAPABILITIES=set();_QC_CAPABILITY=False;_QC_SAMPLE_CAPABILITY=False;_QC_CANCEL_CAPABILITY=False;_QC_GABAH_CAPABILITY=False;_QC_PK_LUAR_CAPABILITY=False
    if c is not None:await c.aclose()
    if p is not None and p.returncode is None:
        with suppress(ProcessLookupError):p.terminate()
        try:await asyncio.wait_for(p.wait(),3)
        except asyncio.TimeoutError:
            with suppress(ProcessLookupError):p.kill()
            await p.wait()
async def _input(request,user,req,timing):
    from app.web.security import akun_opsional
    from hmu_identitas import peran
    from app.config import settings
    account=await akun_opsional(request)
    if (account is None or account.user_id!=user.id or account.user.role!=user.role
            or account.user.default_warehouse_id!=user.default_warehouse_id
            or getattr(account.user,'stock_warehouse_filter',None)!=getattr(user,'stock_warehouse_filter',None)):
        raise HTTPException(403,'Sesi atau konteks kerja berubah. Buka kembali halaman.')
    access=request.state.akses_produk
    if access.company_id is None:raise HTTPException(403,'Ruang perusahaan diperlukan.')
    _,_,code=req.proses.partition(':')
    return dict(auth=dict(actor=int(user.id),account_id=int(account.id),session_version=int(account.token_version or 1),
        base_role=access.peran,admin=bool(peran.admin_keatas(user.role)),
        warehouse=user.default_warehouse_id,warehouse_filter=getattr(user,'stock_warehouse_filter',None)),
        kode=code.strip(),sebab=req.sebab,sebab_lain=req.sebab_lain,
        waktu=timing['waktu_kejadian'].isoformat() if timing['waktu_kejadian'] else None,
        alasan=timing['alasan_terlambat'],catatan=req.catatan,dasar=req.dasar,kunci=req.kunci_kiriman,zone=settings.app_timezone)
def _headers(payload,actor,status=False,jenis='giling'):
    from hmu_identitas.ruang_data import klaim_sesi
    purpose='status-v1' if status else 'simpan-v1'
    proof=_b64(json.dumps({**klaim_sesi(),'actor':actor,'exp':int(time.time())+2,
        'path':'/jeda-kondisi/'+jenis+'#'+purpose+':'+hashlib.sha256(payload.encode()).hexdigest(),
        'contract':1,'ability':'jeda-kondisi:status' if status else 'jeda-kondisi:simpan'},separators=(',',':')).encode())
    return {'x-reader-proof':proof,'x-reader-signature':_b64(hmac.new(_KUNCI,proof.encode(),hashlib.sha256).digest())}
def _uncertain():
    return HTTPException(503,'Status penyimpanan belum dapat dipastikan. Baca status dengan kunci yang sama; jangan membuat kiriman pengganti.')
async def _rpc(data,status=False,jenis='giling'):
    payload=_b64(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode())
    try:
        path={'giling':'status','penyosohan':'status-penyosohan','pengeringan':'status-pengeringan'}[jenis] if status else jenis
        r=await _KLIEN.post('/api/v1/jeda-kondisi/'+path,
            json={'payload':payload},headers=_headers(payload,data['auth']['actor'],status,jenis),follow_redirects=False)
        value=r.json()
        if r.status_code in (403,409) and set(value)=={'detail'} and isinstance(value['detail'],str):
            raise HTTPException(r.status_code,value['detail'])
        if r.status_code!=200:raise _uncertain()
        return value
    except (httpx.HTTPError,ValueError,TypeError):raise _uncertain()
async def simpan(request,user,req,timing):
    # None is an explicit NOT_SENT decision. No exception after _rpc may mean fallback.
    jenis=_kind(req)
    if not siap(jenis):return None
    data=await _input(request,user,req,timing)
    encoded=json.dumps(data,ensure_ascii=False,separators=(',',':')).encode()
    if len(encoded)>32768:return None  # Existing long-note path, before any Rust request.
    result=await _rpc(data,jenis=jenis)
    if set(result)!={'ok','pesan','hasil'} or result['ok'] is not True or not isinstance(result['pesan'],str):
        raise _uncertain()
    return {'ok':True,'pesan':result['pesan']}
async def status(request,user,req,timing):
    jenis=_kind(req)
    data=await _input(request,user,req,timing)
    if siap(jenis) and len(json.dumps(data,ensure_ascii=False).encode())<=32768:
        result=await _rpc(data,status=True,jenis=jenis)
        if result.get('state') not in ('saved','absent'):raise _uncertain()
        return result
    # Canonical read-only receipt lookup also remains available with the flag off.
    from sqlalchemy import select
    from app.database import SessionLocal
    from app.models import JedaCatatan
    fingerprint=hashlib.sha256(json.dumps([jenis,data['kode'],'kondisi',data['sebab'],data['sebab_lain'],
        data['waktu'],data['alasan'],data['catatan']],sort_keys=True).encode()).hexdigest()
    async with SessionLocal() as db:
        event=await db.scalar(select(JedaCatatan).where(JedaCatatan.kunci_kiriman==data['kunci']))
        if event is None:return {'state':'absent'}
        if (event.dicatat_oleh!=user.id or event.sidik_payload!=fingerprint or event.dibatalkan_pada
                or not event.hasil or event.hasil.get('jenis')!=jenis or event.hasil.get('kode')!=data['kode']):
            raise HTTPException(409,'Kiriman ini sudah dipakai atau dibatalkan. Buka formulir baru.')
        return {'state':'saved','hasil':event.hasil}
