"""Take exactly one QC sample: Native oracle, real PG/Rust/session, no stock/result write."""
import asyncio,copy,json,os,uuid
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from pathlib import Path
import httpx,pytest,pytest_asyncio
from sqlalchemy import select,text
from app.database import now_local
from app.models import User,PolishingProcess,SampelQcSosoh,ProduksiAkun,RiceQualityStandard,PolishingOutputLog
from app.services import qc_sosoh as native
from app.web import jeda_kondisi_rust as shared,qc_sosoh_sampel_rust as bridge
from tests.pg.test_jeda_hentikan_sosoh_rust import world as process_world,proses,gudang2
from tests.pg.test_qc_sosoh_hasil_rust import snapshot
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.formulir import cap_formulir
pytestmark=pytest.mark.asyncio
async def counts(pg):
 async with pg() as db:return [await db.scalar(text(s)) for s in ("SELECT count(*) FROM sampel_qc_sosoh","SELECT count(*) FROM activity_logs WHERE table_name='sampel_qc_sosoh' AND action='INSERT'")]
async def post(w,p=None,replay=False):return await w['c'].post('/api/actions/sampel-qc-sosoh'+('?ulang_sampel=1' if replay else ''),json=p or w['payload'])
async def status(w,p=None):return await w['c'].post('/api/actions/status-sampel-qc-sosoh',json=p or w['payload'])
async def rows(pg):
 async with pg() as db:return (await db.execute(text('SELECT to_jsonb(q) FROM sampel_qc_sosoh q ORDER BY id'))).scalars().all()
@pytest_asyncio.fixture
async def world(pg,process_world,monkeypatch):
 w=process_world;monkeypatch.setenv('PADIFLOW_QC_SOSOH_SAMPEL_RUST','1');assert shared.siap_qc_sosoh_sampel();w['payload']=dict(kode_proses=w['kode'],jenis='medium',waktu_sampel=(now_local()-timedelta(hours=3)).replace(microsecond=123000).isoformat(),kunci_kiriman='qs-'+str(uuid.uuid4()));yield w

@pytest.mark.parametrize('zone',['local','utc','naive'])
async def test_native_oracle_identity_audit_and_material_unchanged(pg,world,zone):
 p=world['payload'];t=datetime.fromisoformat(p['waktu_sampel'])
 if zone=='utc':t=t.astimezone(timezone.utc)
 if zone=='naive':t=t.replace(tzinfo=None)
 p['waktu_sampel']=t.isoformat();native_time=t if t.tzinfo else t.replace(tzinfo=ZoneInfo('Asia/Jakarta'));before=await snapshot(pg)
 async with pg() as db:
  commit=db.commit;db.commit=db.flush;q=await native.ambil_sampel(db,user=await db.get(User,world['uid']),kode_proses=p['kode_proses'],jenis=p['jenis'],waktu_sampel=native_time,kunci_kiriman=p['kunci_kiriman']);oldid=q.id;expected={c.name:copy.deepcopy(getattr(q,c.name)) for c in q.__table__.columns if c.name not in ('id','dicatat_pada')};audit=(await db.execute(text("SELECT action,changed_by,field_name,new_value,gudang,aksi FROM activity_logs WHERE table_name='sampel_qc_sosoh'"))).one();await db.rollback();db.commit=commit
 start=now_local();r=await post(world);end=now_local();assert r.status_code==200,r.text;assert r.headers['x-padiflow-writer']=='laravel-rust/0.2.0;qc-sosoh-sampel-v1';d=r.json();assert d['waktu_sampel']==native_time.isoformat();assert d['jenis']==p['jenis'] and d['ok'] is True
 async with pg() as db:
  q=await db.get(SampelQcSosoh,d['sampel_id']);assert {k:getattr(q,k) for k in expected}==expected;assert start<=q.dicatat_pada<=end;actual=(await db.execute(text("SELECT action,changed_by,field_name,new_value,gudang,aksi FROM activity_logs WHERE table_name='sampel_qc_sosoh'"))).one();assert actual[:3]==audit[:3] and actual[3]==audit[3].replace(f'#{oldid} ',f'#{q.id} ') and actual[4:]==audit[4:]
 assert await snapshot(pg)==before and await counts(pg)==[1,1]

async def test_server_clock_default_and_no_lab_values(pg,world):
 world['payload']['waktu_sampel']=None;t=now_local();r=await post(world);end=now_local();assert r.status_code==200,r.text;at=datetime.fromisoformat(r.json()['waktu_sampel']);assert t<=at<=end
 async with pg() as db:q=await db.get(SampelQcSosoh,r.json()['sampel_id']);assert at==q.waktu_sampel and at<=q.dicatat_pada<=end;assert q.hasil_pada is None and q.pemeriksa_id is None and q.kadar_air is None and q.catatan_lab is None

async def test_parallel_replay_key_keeps_one_sample_actor_and_time(pg,world):
 before=await snapshot(pg);rs=await asyncio.gather(*(post(world) for _ in range(6)));assert all(r.status_code==200 for r in rs),[r.text for r in rs];ids={r.json()['sampel_id'] for r in rs};assert len(ids)==1 and await counts(pg)==[1,1]
 canonical=await rows(pg);p={**world['payload'],'waktu_sampel':(now_local()+timedelta(days=1)).isoformat()};r=await post(world,p);assert r.status_code==200 and r.json()['sampel_id'] in ids
 c=await _client(pg,'admin','Gudang 2');c.headers['X-CSRF-Token']=cap_formulir(c)
 try:r=await c.post('/api/actions/sampel-qc-sosoh',json=p);assert r.status_code==200 and r.json()['sampel_id'] in ids
 finally:await c.aclose()
 assert await rows(pg)==canonical and await counts(pg)==[1,1];assert (await status(world)).json()['state']=='saved'
 r=await post(world,{**world['payload'],'jenis':'premium'});assert r.status_code==400 and r.json()['detail']=='Kiriman ini sudah digunakan untuk sampel jenis lain.'
 # New actor setup intentionally changes membership/account tables; material data stays covered by oracle.

@pytest.mark.parametrize('bad,code',[('missing_process',400),('byproduct',400),('future',400),('before_start',400),('after_finish',400),('closed',400),('empty_key',422),('long_key',422)])
async def test_invalid_native_error_no_write(pg,world,bad,code):
 p=dict(world['payload'])
 if bad=='missing_process':p['kode_proses']='POL-MISSING-SYNTHETIC'
 if bad=='byproduct':p['jenis']='bekatul'
 if bad=='future':p['waktu_sampel']=(now_local()+timedelta(hours=1)).isoformat()
 if bad=='before_start':p['waktu_sampel']=(now_local()-timedelta(days=3)).isoformat()
 if bad in ('closed','after_finish'):
  async with pg() as db:
   q=await db.get(PolishingProcess,world['pid'])
   if bad=='closed':q.status='selesai'
   else:q.waktu_selesai=datetime.fromisoformat(p['waktu_sampel'])-timedelta(minutes=1)
   await db.commit()
 if bad=='empty_key':p['kunci_kiriman']=''
 if bad=='long_key':p['kunci_kiriman']='x'*81
 before=await snapshot(pg)
 if code==400:
  async with pg() as db:
   try:await native.ambil_sampel(db,user=await db.get(User,world['uid']),kode_proses=p['kode_proses'],jenis=p['jenis'],waktu_sampel=datetime.fromisoformat(p['waktu_sampel']),kunci_kiriman=p['kunci_kiriman']);raise AssertionError('Native must reject')
   except native.QcSosohError as e:expected=str(e)
 r=await post(world,p);assert r.status_code==code,r.text
 if code==400:assert r.json()['detail']==expected
 assert await counts(pg)==[0,0] and await snapshot(pg)==before

@pytest.mark.parametrize('state,allowed',[('active',True),('inactive_unused',False),('inactive_output',True),('inactive_sample',True),('inactive_cancelled',False)])
async def test_custom_catalog_and_prior_kind_native_parity(pg,world,state,allowed):
 async with pg() as db:db.add(RiceQualityStandard(kode='spek_qc_uji',nama='Beras <uji> & spesifikasi',urutan=99,aktif=True));await db.commit()
 world['payload']['jenis']='spek_qc_uji';t=datetime.fromisoformat(world['payload']['waktu_sampel'])
 async with pg() as db:
  if state in ('inactive_sample','inactive_cancelled'):
   q=await native.ambil_sampel(db,user=await db.get(User,world['uid']),kode_proses=world['kode'],jenis='spek_qc_uji',waktu_sampel=t,kunci_kiriman='old-sample')
   if state=='inactive_cancelled':await native.batalkan_sampel(db,user=await db.get(User,world['uid']),sampel_id=q.id,alasan='Fixture')
  if state=='inactive_output':db.add(PolishingOutputLog(polishing_process_id=world['pid'],jenis='spek_qc_uji',berat_kg=100,cara_input='tambahan',waktu_update=t,input_by=world['uid']))
  if state!='active':m=await db.scalar(select(RiceQualityStandard).where(RiceQualityStandard.kode=='spek_qc_uji'));m.aktif=False
  await db.commit()
 before=await snapshot(pg);previous=await counts(pg);oldrows=await rows(pg);r=await post(world);assert r.status_code==(200 if allowed else 400),r.text
 if allowed:assert 'Beras <uji> & spesifikasi' in r.json()['pesan'];assert await counts(pg)==[x+1 for x in previous];assert (await rows(pg))[:-1]==oldrows
 else:assert r.json()['detail']=='Pilih jenis beras yang diambil sampelnya.';assert await counts(pg)==previous and await rows(pg)==oldrows
 assert await snapshot(pg)==before

async def test_existing_qc_result_and_closed_replay_unchanged(pg,world):
 r=await post(world);qid=r.json()['sampel_id'];r=await world['c'].post('/api/actions/qc-sosoh',json=dict(sampel_id=qid,kadar_air='13,455'));assert r.status_code==200 and r.headers['x-padiflow-writer'].endswith('qc-sosoh-hasil-v1');old=await rows(pg)
 async with pg() as db:p=await db.get(PolishingProcess,world['pid']);p.status='selesai';p.waktu_selesai=now_local();await db.commit()
 assert (await post(world)).status_code==200 and (await status(world)).json()['state']=='saved';assert await rows(pg)==old and await counts(pg)==[1,1]

async def test_lost_commit_status_no_native_fallback(pg,world,monkeypatch):
 real=shared._KLIEN.post;before=await snapshot(pg)
 async def lost(*args,**kw):
  r=await real(*args,**kw)
  if args[0]=='/api/v1/qc-sosoh/sampel' and r.status_code==200:raise httpx.ReadError('Synthetic response lost AFTER commit')
  return r
 async def never(*a,**k):raise AssertionError('No Native after dispatch')
 with monkeypatch.context() as m:m.setattr(shared._KLIEN,'post',lost);m.setattr(native,'ambil_sampel',never);assert (await post(world)).status_code==503
 assert (await status(world)).json()['state']=='saved';assert (await post(world,replay=True)).status_code==200;assert await counts(pg)==[1,1] and await snapshot(pg)==before

async def test_image_flag_rollback_status_replay_and_legacy_no_key(pg,world,monkeypatch):
 assert (await post(world)).status_code==200;monkeypatch.setenv('PADIFLOW_QC_SOSOH_SAMPEL_RUST','0');assert not shared.siap_qc_sosoh_sampel() and shared.siap_qc_sosoh_hasil();assert (await status(world)).json()['state']=='saved'
 async def never(*a,**k):raise AssertionError('No Native replay after uncertain dispatch')
 with monkeypatch.context() as m:m.setattr(native,'ambil_sampel',never);assert (await post(world,replay=True)).status_code==503
 p={**world['payload'],'kunci_kiriman':'flag-off-before-send'};r=await post(world,p);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers;monkeypatch.setenv('PADIFLOW_QC_SOSOH_SAMPEL_RUST','1');assert (await status(world,p)).json()['state']=='saved';assert await counts(pg)==[2,2]

async def test_legacy_no_key_before_send_not_fuzzy_dedup(pg,world,monkeypatch):
 p={**world['payload'],'kunci_kiriman':None}
 async def never(*a,**k):raise AssertionError('Legacy no key remains NOT_SENT')
 with monkeypatch.context() as m:
  m.setattr(bridge,'_rpc',never)
  for _ in range(2):r=await post(world,p);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers
 assert await counts(pg)==[2,2];assert (await status(world,p)).status_code==400

async def test_old_binary_capability_fallback_then_new_replay(pg,world,monkeypatch):
 new=os.environ['PADIFLOW_JEDA_KONDISI_BIN'];await shared.tutup();monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_BIN',os.environ['UJI_JEDA_OLD_BIN']);await shared.mulai();assert shared.siap_qc_sosoh_hasil() and not shared.siap_qc_sosoh_sampel()
 async def never(*a,**k):raise AssertionError('No sample RPC without capability')
 with monkeypatch.context() as m:m.setattr(bridge,'_rpc',never);assert (await post(world)).status_code==200
 await shared.tutup();monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_BIN',new);await shared.mulai();assert shared.siap_qc_sosoh_sampel();assert (await post(world)).status_code==200 and (await status(world)).json()['state']=='saved' and await counts(pg)==[1,1]

async def test_audit_failure_rolls_back_sample_and_status_absent(pg,world):
 before=await snapshot(pg)
 async with pg() as db:await db.execute(text("CREATE FUNCTION uji_fail_qc_sample() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.table_name='sampel_qc_sosoh' AND NEW.action='INSERT' THEN RAISE EXCEPTION 'synthetic audit failure'; END IF; RETURN NEW; END $$"));await db.execute(text('CREATE TRIGGER uji_fail_qc_sample BEFORE INSERT ON activity_logs FOR EACH ROW EXECUTE FUNCTION uji_fail_qc_sample()'));await db.commit()
 try:assert (await post(world)).status_code==503;assert (await status(world)).json()['state']=='absent';assert await counts(pg)==[0,0] and await snapshot(pg)==before
 finally:
  async with pg() as db:await db.execute(text('DROP TRIGGER uji_fail_qc_sample ON activity_logs'));await db.execute(text('DROP FUNCTION uji_fail_qc_sample()'));await db.commit()
 assert (await post(world,replay=True)).status_code==200 and await counts(pg)==[1,1]

@pytest.mark.parametrize('role,warehouse,view,allowed',[('admin','Gudang 2',None,True),('superadmin','Gudang 2',None,True),('admin','Gudang 1 - Uji',None,True),('operator','Gudang 2',None,False),('admin','Gudang 2','operator:g2',False)])
async def test_native_role_and_warehouse_permissions(pg,world,role,warehouse,view,allowed):
 from app.web.lihat_sebagai import NAMA_KUKI
 c=await _client(pg,'admin' if role=='superadmin' else role,warehouse)
 if role=='superadmin':
  async with pg() as db:a=await db.scalar(select(ProduksiAkun).order_by(ProduksiAkun.id.desc()));u=await db.get(User,a.user_id);u.role='superadmin';await db.commit()
 if view:c.cookies.set(NAMA_KUKI,view)
 c.headers['X-CSRF-Token']=cap_formulir(c)
 try:r=await c.post('/api/actions/sampel-qc-sosoh',json=world['payload']);assert r.status_code==(200 if allowed else 403),r.text
 finally:await c.aclose()
 assert await counts(pg)==([1,1] if allowed else [0,0])

async def test_company_namespace_csrf_grant_and_feature(pg,world,monkeypatch):
 from app.web.aksi_qc_sosoh import SampelReq
 from app.web import security
 from starlette.requests import Request
 req=SampelReq(**world['payload']);request=Request({'type':'http','method':'POST','path':'/','headers':[(b'cookie','; '.join(c.name+'='+c.value for c in world['c'].cookies.jar).encode())]});user=(await security.akun_opsional(request)).user;data=await bridge._input(request,user,req);raw=shared._b64(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode());url='/api/v1/qc-sosoh/sampel'
 assert (await shared._KLIEN.post(url,json={'payload':raw},headers=shared._headers(raw,user.id))).status_code==403
 from hmu_identitas import ruang_data
 original=ruang_data.klaim_sesi
 with monkeypatch.context() as m:m.setattr(ruang_data,'klaim_sesi',lambda:{**original(),'company_id':999999});assert (await shared._KLIEN.post(url,json={'payload':raw},headers=bridge._headers(raw,user.id))).status_code==403
 assert (await world['c'].post('/api/actions/sampel-qc-sosoh',json=world['payload'],headers={'X-CSRF-Token':'invalid'})).status_code==403
 async with pg() as db:await db.execute(text("INSERT INTO setelan_pabrik(kunci,nilai) VALUES('fitur_mutu','0') ON CONFLICT(kunci) DO UPDATE SET nilai='0'"));await db.commit()
 assert (await post(world)).status_code==400;assert (await shared._KLIEN.post(url,json={'payload':raw},headers=bridge._headers(raw,user.id))).status_code==400
 async with pg() as db:await db.execute(text("UPDATE setelan_pabrik SET nilai='1' WHERE kunci='fitur_mutu'"));await db.execute(text("UPDATE hmu_member_products SET aktif=false WHERE user_id=:u AND produk='padiflow'"),{'u':world['uid']});await db.commit()
 assert (await shared._KLIEN.post(url,json={'payload':raw},headers=bridge._headers(raw,user.id))).status_code==403 and await counts(pg)==[0,0]

async def test_sample_only_flag_starts_lifecycle(pg,world,monkeypatch):
 await shared.tutup()
 for flag in ['PADIFLOW_JEDA_KONDISI_RUST','PADIFLOW_JEDA_KONDISI_SOSOH_RUST','PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST','PADIFLOW_JEDA_HENTIKAN_GILING_RUST','PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST','PADIFLOW_JEDA_LANJUTKAN_GILING_RUST','PADIFLOW_JEDA_LANJUTKAN_SOSOH_RUST','PADIFLOW_JEDA_HENTIKAN_PENGERINGAN_RUST','PADIFLOW_JEDA_LANJUTKAN_PENGERINGAN_RUST','PADIFLOW_QC_SOSOH_HASIL_RUST','PADIFLOW_QC_SOSOH_BATAL_RUST']:monkeypatch.setenv(flag,'0')
 await shared.mulai();assert shared.siap_qc_sosoh_sampel() and not shared.siap_qc_sosoh_hasil();assert (await post(world)).status_code==200

async def test_full_web_qc_package_four_workers(pg,world):
    import socket,subprocess,sys,time,psutil
    from app.web import security
    from hmu_identitas import token
    # New fixture token uses a known synthetic-only key shared by the four web processes.
    from app.config import settings
    from unittest.mock import patch
    secret='uji-jeda-writer-synthetic-only'
    async with pg() as db:
        a=await db.scalar(select(ProduksiAkun).where(ProduksiAkun.user_id==world['uid']))
        with patch.object(settings,'secret_key',secret):session=security.buat_token(a)
    await shared.tutup()
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    env={**os.environ,'SECRET_KEY':secret,'PERAN_PROSES':'web','PADIFLOW_PELANGGAN_RUST':'0','PADIFLOW_RIWAYAT_RUST':'0'}
    out=Path(os.environ['BUKTI_JEDA_WRITER']).parent;out.mkdir(parents=True,exist_ok=True)
    logpath=out/'web-four-workers.log'
    with logpath.open('wb') as log:
        proc=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port),'--workers','4','--log-level','warning'],env=env,stdout=log,stderr=log)
        tracked=[]
        try:
            async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}',trust_env=False,timeout=5) as c:
                c.cookies.update({x.name:x.value for x in world['c'].cookies.jar});c.cookies.set(security.NAMA_COOKIE,session)
                from app.web import csrf
                with patch.object(settings,'secret_key',secret):
                    c.headers['X-CSRF-Token']=csrf.untuk_sesi(c.cookies.get(csrf.NAMA_COOKIE),(a.id,a.token_version),'')
                deadline=time.monotonic()+30
                while time.monotonic()<deadline:
                    assert proc.poll() is None,'Web process stopped during startup'
                    async with pg() as db:n=await db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-jeda-kondisi'"))
                    if n==4:break
                    await asyncio.sleep(.1)
                assert n==4,n
                tracked=psutil.Process(proc.pid).children(recursive=True)
                r=await c.get('/health');assert r.status_code==200,r.text
                epoch=Path(os.environ['HMU_CACHE_EPOCH']);old_marker=(epoch.stat().st_ino,epoch.stat().st_mtime_ns) if epoch.exists() else None
                r=await c.post('/api/actions/sampel-qc-sosoh',json=world['payload'])
                assert r.status_code==200,r.text
                assert r.headers['x-padiflow-writer']=='laravel-rust/0.2.0;qc-sosoh-sampel-v1'
                assert epoch.exists() and (epoch.stat().st_ino,epoch.stat().st_mtime_ns)!=old_marker
                replies=await asyncio.gather(*(c.post('/api/actions/sampel-qc-sosoh',json=world['payload']) for _ in range(8)))
                assert all(r.status_code==200 for r in replies),[r.text for r in replies]
                assert await counts(pg)==[1,1]
                payload=dict(sampel_id=r.json()['sampel_id'],alasan='Synthetic cancellation')
                canceled=await c.post('/api/actions/batalkan-sampel-qc-sosoh',json=payload)
                assert canceled.status_code==200 and canceled.headers['x-padiflow-writer']=='laravel-rust/0.2.0;qc-sosoh-batal-v1',canceled.text
                repeated=await asyncio.gather(*(c.post('/api/actions/batalkan-sampel-qc-sosoh',json=payload) for _ in range(8)))
                assert all(x.status_code==400 for x in repeated)
                assert (await c.post('/api/actions/status-batalkan-sampel-qc-sosoh',json=payload)).json()['state']=='saved'
                from tests.pg.test_qc_sosoh_batal_rust import count as cancel_count
                assert await cancel_count(pg)==[1,1]
                samples=[p.memory_info().rss for p in tracked if p.is_running() and 'padiflow-jeda-kondisi' in p.name()]
                (out/'four-worker-resource.json').write_text(json.dumps({'workers':4,'writers':len(samples),'writer_rss_bytes':samples,'fixture_only':True,'representative_performance_claim':False},indent=2)+'\n')
        finally:
            proc.terminate()
            try:await asyncio.to_thread(proc.wait,15)
            except subprocess.TimeoutExpired:
                for child in tracked:
                    if child.is_running():child.kill()
                proc.kill();await asyncio.to_thread(proc.wait,5)
                raise AssertionError('Graceful shutdown failed')
        await asyncio.sleep(.2)
        async with pg() as db:assert await db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-jeda-kondisi'"))==0
        assert not any(p.is_running() and p.status()!=psutil.STATUS_ZOMBIE for p in tracked)
    await shared.mulai();assert shared.siap_hentikan_giling()
    log=logpath.read_text();assert log.count('Jeda hentikan giling: writer Rust siap')==4
    for k in ('giling','pengeringan','pengeringan'):assert log.count('Jeda kondisi '+k+': writer Rust siap')==4
    assert log.count('Jeda lanjutkan giling: writer Rust siap')==4
    assert log.count('Jeda hentikan penyosohan: writer Rust siap')==4
    assert log.count('Jeda lanjutkan pengeringan: writer Rust siap')==4
    assert log.count('Jeda lanjutkan penyosohan: writer Rust siap')==4
    assert log.count('Jeda hentikan pengeringan: writer Rust siap')==4
    assert json.loads((out/'four-worker-resource.json').read_text())['writers']==4

    assert log.count("QC hasil sosoh: writer Rust siap")==4

    assert log.count("QC sampel sosoh: writer Rust siap")==4
    assert log.count("QC batal sosoh: writer Rust siap")==4

async def test_same_key_distinct_process_and_native_cancel_compatible(pg,world):
 async with pg() as db:
  p=PolishingProcess(kode_proses='POL-QC-SECOND',waktu_mulai=now_local()-timedelta(days=2),status='proses',created_by=world['uid']);db.add(p);await db.commit();second=p.id
 before=await snapshot(pg);a=await post(world);b=await post(world,{**world['payload'],'kode_proses':'POL-QC-SECOND'});assert a.status_code==b.status_code==200 and a.json()['sampel_id']!=b.json()['sampel_id'];old=await rows(pg)
 async with pg() as db:
  await native.batalkan_sampel(db,user=await db.get(User,world['uid']),sampel_id=a.json()['sampel_id'],alasan='Sampel sintetis salah diambil')
  q=await db.get(SampelQcSosoh,b.json()['sampel_id']);assert q.polishing_process_id==second and q.dibatalkan_pada is None
 assert (await status(world)).json()['state']=='saved';assert (await post(world)).json()['sampel_id']==a.json()['sampel_id'];new=await rows(pg);assert new[1]==old[1];assert {k:v for k,v in new[0].items() if k not in ('dibatalkan_pada','dibatalkan_oleh_id','alasan_batal')}=={k:v for k,v in old[0].items() if k not in ('dibatalkan_pada','dibatalkan_oleh_id','alasan_batal')};assert await counts(pg)==[2,2] and await snapshot(pg)==before

