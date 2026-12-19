"""Sosoh halt migration only: real PostgreSQL/writer/session, no stock/result write."""
import asyncio,copy,json,os,uuid
from datetime import datetime,timedelta,timezone
from pathlib import Path
import httpx,pytest,pytest_asyncio
from sqlalchemy import select,text
from app.database import now_local
from app.models import User,PolishingProcess,JedaProses,JedaCatatan,ProduksiAkun
from app.penggilingan.gudang1.services import jeda as native
from app.web import jeda_kondisi_rust as shared,jeda_hentikan_sosoh_rust as bridge
from tests.pg.test_form_selesai_penyosohan import proses,gudang2
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.formulir import cap_formulir
from tests.pg.test_jeda_kondisi_sosoh_rust import snapshot
pytestmark=pytest.mark.asyncio
async def counts(pg):
 async with pg() as db:return [await db.scalar(text(s)) for s in ("SELECT count(*) FROM jeda_proses","SELECT count(*) FROM jeda_catatan WHERE aksi='hentikan' AND kunci_kiriman IS NOT NULL","SELECT count(*) FROM activity_logs WHERE aksi='jeda_hentikan'")]
async def post(w,p=None):return await w['c'].post('/api/actions/hentikan-proses',json=p or w['payload'])
async def status(w,p=None):return await w['c'].post('/api/actions/status-hentikan-sosoh',json=p or w['payload'])
async def basis(pg,w):
 async with pg() as db:w['payload']['dasar']=(await native.ringkasan_jeda(db,jenis='penyosohan',kode=w['kode']))['dasar']
@pytest_asyncio.fixture
async def world(pg,proses,monkeypatch):
 async with pg() as db:
  p=await db.get(PolishingProcess,proses['pid']);p.waktu_mulai=now_local()-timedelta(days=2);await db.commit()
 c=await _client(pg,'admin','Gudang 2');c.headers['X-CSRF-Token']=cap_formulir(c)
 monkeypatch.setenv('PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST','1');await shared.mulai();assert shared.siap_hentikan_sosoh(),'Sosoh halt Rust must be ready'
 try:
  async with pg() as db:uid=(await db.scalar(select(ProduksiAkun).order_by(ProduksiAkun.id.desc()))).user_id
  w={'c':c,'uid':uid,'kode':proses['kode'],'pid':proses['pid'],'payload':dict(proses='penyosohan:'+proses['kode'],sebab='Listrik padam',sebab_lain=None,waktu_mode='sekarang',waktu_kejadian=None,alasan_terlambat='',catatan='Mesin diperiksa',dasar='',kunci_kiriman=str(uuid.uuid4()))};await basis(pg,w);yield w
 finally:await shared.tutup();await c.aclose()

@pytest.mark.parametrize('zone',['local','utc','naive'])
async def test_native_oracle_halt_actual_unicode_no_stock(pg,world,zone):
 t=now_local()-timedelta(minutes=20)
 if zone=='utc':t=t.astimezone(timezone.utc)
 if zone=='naive':t=t.replace(tzinfo=None)
 p=world['payload'];p.update(sebab='Lainnya',sebab_lain='  Sabuk <uji> 😀  ',catatan='  Kondisi & catatan  ',waktu_mode='aktual',waktu_kejadian=t.isoformat(),alasan_terlambat='  Sedang perbaikan  ');before=await snapshot(pg)
 async with pg() as db:
  original=db.commit;db.commit=db.flush
  result=await native.hentikan(db,user=await db.get(User,world['uid']),jenis='penyosohan',kode=world['kode'],sebab=p['sebab'],sebab_lain=p['sebab_lain'],catatan=p['catatan'],waktu_kejadian=t,alasan_terlambat=p['alasan_terlambat'],dasar=p['dasar'],kunci_kiriman=p['kunci_kiriman'])
  event=await db.scalar(select(JedaCatatan).where(JedaCatatan.kunci_kiriman==p['kunci_kiriman']));pause=await db.get(JedaProses,event.jeda_id)
  fields=['aksi','sebab','catatan','alasan_terlambat','waktu_kejadian','sidik_payload','hasil','asal_lama','dicatat_oleh'];expected={k:copy.deepcopy(getattr(event,k)) for k in fields};pause_fields=['jenis','milling_process_id','drying_lot_id','polishing_process_id','sebab','mulai','selesai','dicatat_oleh','dibatalkan_pada'];expected_pause={k:copy.deepcopy(getattr(pause,k)) for k in pause_fields}
  audit=(await db.execute(text("SELECT new_value,alasan_perubahan,gudang FROM activity_logs WHERE aksi='jeda_hentikan'"))).one();await db.rollback();db.commit=original
 r=await post(world);assert r.status_code==200,r.text;assert r.headers['x-padiflow-writer']=='laravel-rust/0.2.0;jeda-hentikan-sosoh-v1';assert r.json()['pesan']==f'⏸ *{world["kode"]}* dihentikan sementara — {result.sebab}.\nProsesnya tidak ditutup; bahan & catatannya tetap. Berhenti ke-1 untuk proses ini.'
 async with pg() as db:
  event=await db.scalar(select(JedaCatatan).where(JedaCatatan.kunci_kiriman==p['kunci_kiriman']));pause=await db.get(JedaProses,event.jeda_id);assert {k:getattr(event,k) for k in fields}==expected;assert {k:getattr(pause,k) for k in pause_fields}==expected_pause;assert (await db.execute(text("SELECT new_value,alasan_perubahan,gudang FROM activity_logs WHERE aksi='jeda_hentikan'"))).one()==audit
 assert await snapshot(pg)==before and await counts(pg)==[1,1,1]

async def test_server_clock_now_not_browser_time(pg,world):
 p=world['payload'];p.update(waktu_mode='sekarang',waktu_kejadian=(now_local()+timedelta(days=99)).isoformat(),alasan_terlambat='Must be ignored')
 before=now_local();r=await post(world);after=now_local();assert r.status_code==200,r.text
 async with pg() as db:
  j=await db.scalar(select(JedaProses));e=await db.scalar(select(JedaCatatan).where(JedaCatatan.kunci_kiriman==p['kunci_kiriman']));assert before<=j.mulai<=after and j.mulai==e.waktu_kejadian==e.dicatat_pada;assert e.alasan_terlambat is None;assert j.selesai is None;assert before<=j.created_at<=after
 saved=await status(world);assert saved.json()['state']=='saved';assert (await post(world)).json()==r.json();assert await counts(pg)==[1,1,1]

async def test_retry_conflict_and_parallel_same_intent(pg,world):
 before=await snapshot(pg);rs=await asyncio.gather(*(post(world) for _ in range(6)));assert all(r.status_code==200 for r in rs),[r.text for r in rs];assert all(r.json()==rs[0].json() for r in rs)
 assert (await status(world)).json()['state']=='saved';assert (await post(world,{**world['payload'],'catatan':'Different'})).status_code==409;assert await counts(pg)==[1,1,1] and await snapshot(pg)==before

async def test_parallel_different_keys_stale_once(pg,world):
 rs=await asyncio.gather(post(world),post(world,{**world['payload'],'kunci_kiriman':str(uuid.uuid4())}));assert sorted(r.status_code for r in rs)==[200,409],[r.text for r in rs];assert await counts(pg)==[1,1,1]

@pytest.mark.parametrize('bad',['stale','wrong_cause','empty_other','long_other','future','before_start','late_reason','closed','future_start','after_finish'])
async def test_invalid_native_parity_no_write(pg,world,bad):
 p=world['payload'];t=now_local()-timedelta(minutes=20)
 if bad=='stale':p['dasar']='stale'
 if bad=='wrong_cause':p['sebab']='Mesin dryer rusak'
 if bad in ('empty_other','long_other'):p.update(sebab='Lainnya',sebab_lain=' ' if bad=='empty_other' else 'x'*121)
 if bad in ('future','before_start','late_reason','after_finish'):
  t=now_local()+timedelta(days=1) if bad=='future' else now_local()-timedelta(days=3) if bad=='before_start' else t;p.update(waktu_mode='aktual',waktu_kejadian=t.isoformat(),alasan_terlambat='' if bad=='late_reason' else 'Uji terlambat')
 if bad in ('closed','future_start','after_finish'):
  async with pg() as db:
   pr=await db.get(PolishingProcess,world['pid'])
   if bad=='closed':pr.status='selesai'
   if bad=='future_start':pr.waktu_mulai=now_local()+timedelta(days=1)
   if bad=='after_finish':pr.waktu_selesai=now_local()-timedelta(hours=1)
   await db.commit()
  if bad!='closed':await basis(pg,world)
 before=await snapshot(pg)
 async with pg() as db:
  original=db.commit;db.commit=db.flush
  try:
   await native.hentikan(db,user=await db.get(User,world['uid']),jenis='penyosohan',kode=world['kode'],sebab=p['sebab'],sebab_lain=p['sebab_lain'],catatan=p['catatan'],waktu_kejadian=datetime.fromisoformat(p['waktu_kejadian']) if p['waktu_mode']=='aktual' else None,alasan_terlambat=p['alasan_terlambat'],dasar=p['dasar'],kunci_kiriman=p['kunci_kiriman']);raise AssertionError('Native should reject')
  except native.JedaError as e:expected=str(e)
  finally:await db.rollback();db.commit=original
 r=await post(world);assert r.status_code==409 and r.json()['detail']==expected,r.text;assert await counts(pg)==[0,0,0] and await snapshot(pg)==before

@pytest.mark.parametrize('role,warehouse,view,allowed',[('admin','Gudang 2',None,True),('operator','Gudang 2',None,True),('admin','Gudang 2','operator:g2',True),('admin','Gudang 2','operator:g1',False),('operator','Gudang 1 - Uji',None,False)])
async def test_roles_warehouse_no_overgrant(pg,world,role,warehouse,view,allowed):
 from app.web.lihat_sebagai import NAMA_KUKI
 c=await _client(pg,role,warehouse)
 if view:c.cookies.set(NAMA_KUKI,view)
 c.headers['X-CSRF-Token']=cap_formulir(c)
 try:r=await c.post('/api/actions/hentikan-proses',json=world['payload']);assert r.status_code==(200 if allowed else 403),r.text
 finally:await c.aclose()
 assert await counts(pg)==([1,1,1] if allowed else [0,0,0])

@pytest.mark.parametrize('state',['active','overlap','equal_end','cancelled'])
async def test_prior_history_immutable_and_pause_count(pg,world,state):
 t=now_local()-timedelta(hours=2);end=t+timedelta(minutes=30)
 async with pg() as db:
  await native.hentikan(db,user=await db.get(User,world['uid']),jenis='penyosohan',kode=world['kode'],sebab='Listrik padam',waktu_kejadian=t,alasan_terlambat='Fixture',kunci_kiriman='prior')
  if state!='active':await native.lanjutkan(db,user=await db.get(User,world['uid']),jenis='penyosohan',kode=world['kode'],waktu_kejadian=end,alasan_terlambat='Fixture',kunci_kiriman='resume-prior')
  if state=='cancelled':
   j=await db.scalar(select(JedaProses));j.dibatalkan_pada=now_local();await db.commit()
  before_j=(await db.execute(text('SELECT to_jsonb(j) FROM jeda_proses j ORDER BY id'))).scalars().all();before_e=(await db.execute(text('SELECT to_jsonb(e) FROM jeda_catatan e ORDER BY id'))).scalars().all()
 await basis(pg,world);p=world['payload']
 if state in ('overlap','equal_end'):p.update(waktu_mode='aktual',waktu_kejadian=(end-timedelta(seconds=1) if state=='overlap' else end).isoformat(),alasan_terlambat='Fixture')
 before=await snapshot(pg);r=await post(world)
 if state in ('active','overlap'):
  assert r.status_code==409,r.text;assert r.json()['detail']==('Proses sudah dijeda. Gunakan Perbarui kondisi jeda tanpa melanjutkan mesin.' if state=='active' else 'Waktu berhenti bertumpang tindih dengan jeda sebelumnya.')
 else:
  assert r.status_code==200,r.text;assert (await status(world)).json()['hasil']['kali']==(1 if state=='cancelled' else 2)
 async with pg() as db:
  assert (await db.execute(text('SELECT to_jsonb(j) FROM jeda_proses j WHERE id<=:m ORDER BY id'),{'m':max(x['id'] for x in before_j)})).scalars().all()==before_j
  assert (await db.execute(text('SELECT to_jsonb(e) FROM jeda_catatan e WHERE id<=:m ORDER BY id'),{'m':max(x['id'] for x in before_e)})).scalars().all()==before_e
 assert await snapshot(pg)==before

async def test_lost_response_no_native_then_status_replay(pg,world,monkeypatch):
 real=shared._KLIEN.post
 async def lost(*a,**kw):
  r=await real(*a,**kw)
  if a[0].endswith('/jeda-hentikan/penyosohan') and r.status_code==200:raise httpx.ReadError('Synthetic response lost after real commit')
  return r
 async def forbidden(*a,**kw):raise AssertionError('Native fallback after send forbidden')
 with monkeypatch.context() as m:
  m.setattr(shared._KLIEN,'post',lost);m.setattr(native,'hentikan',forbidden);assert (await post(world)).status_code==503
 assert (await status(world)).json()['state']=='saved';assert (await post(world)).status_code==200;assert await counts(pg)==[1,1,1]

async def test_audit_failure_atomic(pg,world):
 async with pg() as db:
  await db.execute(text("CREATE FUNCTION uji_fail_halt_audit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.aksi='jeda_hentikan' THEN RAISE EXCEPTION 'synthetic audit failure'; END IF; RETURN NEW; END $$"));await db.execute(text('CREATE TRIGGER uji_fail_halt BEFORE INSERT ON activity_logs FOR EACH ROW EXECUTE FUNCTION uji_fail_halt_audit()'));await db.commit()
 before=await snapshot(pg)
 try:assert (await post(world)).status_code==503;assert await counts(pg)==[0,0,0] and await snapshot(pg)==before;assert (await status(world)).json()['state']=='absent'
 finally:
  async with pg() as db:await db.execute(text('DROP TRIGGER uji_fail_halt ON activity_logs'));await db.execute(text('DROP FUNCTION uji_fail_halt_audit()'));await db.commit()
 assert (await post(world)).status_code==200;assert await counts(pg)==[1,1,1]

async def test_signed_namespace_foreign_company_and_csrf_denied(pg,world,monkeypatch):
 from app.web.api import HentikanReq,_waktu_jeda
 from app.web import security
 from starlette.requests import Request
 req=HentikanReq(**world['payload']);request=Request({'type':'http','method':'POST','path':'/','headers':[(b'cookie','; '.join(c.name+'='+c.value for c in world['c'].cookies.jar).encode())]});user=(await security.akun_opsional(request)).user;data=await shared._input(request,user,req,_waktu_jeda(req));raw=shared._b64(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode())
 r=await shared._KLIEN.post('/api/v1/jeda-hentikan/penyosohan',json={'payload':raw},headers=shared._headers(raw,user.id));assert r.status_code==403
 with monkeypatch.context() as m:
  m.setenv('HMU_COMPANY_ID','999');m.setenv('HMU_RUANG_DATA','00000000-0000-4000-8000-000000000999');headers=bridge._headers(raw,user.id)
 r=await shared._KLIEN.post('/api/v1/jeda-hentikan/penyosohan',json={'payload':raw},headers=headers);assert r.status_code==403
 r=await world['c'].post('/api/actions/hentikan-proses',json=world['payload'],headers={'X-CSRF-Token':'invalid'});assert r.status_code==403;assert await counts(pg)==[0,0,0]

async def test_grant_revoked_before_rpc_denied(pg,world,monkeypatch):
 from hmu_core import AksesProdukAnggota
 real=shared._KLIEN.post
 async def revoke(*a,**kw):
  async with pg() as db:g=await db.scalar(select(AksesProdukAnggota).where(AksesProdukAnggota.user_id==world['uid']));g.aktif=False;await db.commit()
  return await real(*a,**kw)
 with monkeypatch.context() as m:m.setattr(shared._KLIEN,'post',revoke);assert (await post(world)).status_code==403
 assert await counts(pg)==[0,0,0]

async def test_missing_intent_rejected_before_rpc(pg,world,monkeypatch):
 async def never(*a,**kw):raise AssertionError('No RPC for legacy unkeyed command')
 p={k:v for k,v in world['payload'].items() if k not in ('kunci_kiriman','dasar')}
 with monkeypatch.context() as m:
  m.setattr(bridge,'_rpc',never);r=await post(world,p);assert r.status_code==409 and r.json()['detail']=='Periksa keadaan jeda terbaru sebelum menyimpan.'
 assert await counts(pg)==[0,0,0]

@pytest.mark.skipif(not os.getenv('UJI_JEDA_OLD_BIN'),reason='Explicit #171 binary required')
async def test_old_binary_capability_no_rpc_then_replay(pg,world,monkeypatch):
 new=os.environ['PADIFLOW_JEDA_KONDISI_BIN'];await shared.tutup();monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_BIN',os.environ['UJI_JEDA_OLD_BIN']);await shared.mulai();assert shared.siap('penyosohan') and shared.siap_hentikan_giling() and shared.siap_lanjutkan_giling() and not shared.siap_hentikan_sosoh()
 async def never(*a,**kw):raise AssertionError('No halt RPC to old capability')
 with monkeypatch.context() as m:m.setattr(bridge,'_rpc',never);assert (await post(world)).status_code==200
 await shared.tutup();monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_BIN',new);await shared.mulai();assert shared.siap_hentikan_sosoh();assert (await post(world)).status_code==200;assert (await status(world)).json()['state']=='saved';assert await counts(pg)==[1,1,1]

async def test_image_halt_flag_rollback_same_receipt(pg,world,monkeypatch):
 before=await snapshot(pg);r=await post(world);assert r.status_code==200 and 'x-padiflow-writer' in r.headers
 monkeypatch.setenv('PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST','0');r=await post(world);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers;assert (await status(world)).json()['state']=='saved';assert shared.siap('penyosohan') and shared.siap_hentikan_giling() and shared.siap_lanjutkan_giling() and not shared.siap_hentikan_sosoh()
 monkeypatch.setenv('PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST','1');assert (await post(world)).status_code==200;assert await counts(pg)==[1,1,1] and await snapshot(pg)==before

async def test_full_web_halt_four_workers(pg,world):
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
                r=await c.post('/api/actions/hentikan-proses',json=world['payload'])
                assert r.status_code==200,r.text
                assert r.headers['x-padiflow-writer']=='laravel-rust/0.2.0;jeda-hentikan-sosoh-v1'
                replies=await asyncio.gather(*(c.post('/api/actions/hentikan-proses',json=world['payload']) for _ in range(8)))
                assert all(r.status_code==200 for r in replies),[r.text for r in replies]
                assert await counts(pg)==[1,1,1]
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
    await shared.mulai();assert shared.siap_hentikan_sosoh()
    log=logpath.read_text();assert log.count('Jeda hentikan penyosohan: writer Rust siap')==4
    assert log.count('Jeda hentikan giling: writer Rust siap')==4
    assert log.count('Jeda lanjutkan giling: writer Rust siap')==4
    for k in ('giling','penyosohan','pengeringan'):assert log.count('Jeda kondisi '+k+': writer Rust siap')==4
    assert json.loads((out/'four-worker-resource.json').read_text())['writers']==4

async def test_fixed_historical_cutoff_unchanged(pg,world):
 until=now_local()-timedelta(hours=1)
 async with pg() as db:before=await native.tertahan_detik(db,'penyosohan',world['pid'],sampai=until)
 assert (await post(world)).status_code==200
 async with pg() as db:assert await native.tertahan_detik(db,'penyosohan',world['pid'],sampai=until)==before

async def test_configured_cause_and_long_note_native_before_send(pg,world,monkeypatch):
 async with pg() as db:await db.execute(text("INSERT INTO setelan_pabrik(kunci,nilai) VALUES('sebab_jeda',:v) ON CONFLICT(kunci) DO UPDATE SET nilai=excluded.nilai"),{'v':json.dumps({'penyosohan':['Inspeksi mesin uji']})});await db.commit()
 world['payload']['sebab']='Inspeksi mesin uji';world['payload']['catatan']='catatan '+('x'*33000)
 async def never(*a,**kw):raise AssertionError('Oversized note must not reach RPC')
 with monkeypatch.context() as m:m.setattr(bridge,'_rpc',never);r=await post(world);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers,r.text
 assert (await status(world)).json()['state']=='saved' and await counts(pg)==[1,1,1]

async def test_halt_starts_with_all_condition_flags_off(pg,world,monkeypatch):
 await shared.tutup()
 for flag in ('PADIFLOW_JEDA_KONDISI_RUST','PADIFLOW_JEDA_KONDISI_SOSOH_RUST','PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST','PADIFLOW_JEDA_HENTIKAN_GILING_RUST','PADIFLOW_JEDA_LANJUTKAN_GILING_RUST'):monkeypatch.setenv(flag,'0')
 await shared.mulai();assert shared.siap_hentikan_sosoh() and not any(shared.siap(k) for k in ('giling','penyosohan','pengeringan'))
 r=await post(world);assert r.status_code==200 and r.headers['x-padiflow-writer']=='laravel-rust/0.2.0;jeda-hentikan-sosoh-v1';assert await counts(pg)==[1,1,1]

async def test_native_resume_closes_only_new_rust_pause(pg,world,monkeypatch):
 monkeypatch.setenv('PADIFLOW_JEDA_LANJUTKAN_SOSOH_RUST','0')
 t=now_local()-timedelta(hours=2);end=t+timedelta(hours=1);world['payload'].update(waktu_mode='aktual',waktu_kejadian=t.isoformat(),alasan_terlambat='Fixture');before=await snapshot(pg)
 assert (await post(world)).status_code==200
 async with pg() as db:pid=await db.scalar(select(JedaProses.id))
 await basis(pg,world)
 req={k:world['payload'][k] for k in ('proses','dasar')};req.update(waktu_mode='aktual',waktu_kejadian=end.isoformat(),alasan_terlambat='Fixture',kunci_kiriman='native-resume-rust-pause')
 rs=await asyncio.gather(*(world['c'].post('/api/actions/lanjutkan-proses',json=req) for _ in range(4)));assert all(r.status_code==200 and 'x-padiflow-writer' not in r.headers for r in rs),[r.text for r in rs];assert all(r.json()==rs[0].json() for r in rs)
 async with pg() as db:
  j=await db.get(JedaProses,pid);assert j.mulai==t and j.selesai==end
  assert await native.tertahan_detik(db,'penyosohan',world['pid'],sampai=now_local())==3600
  assert await db.scalar(text("SELECT count(*) FROM jeda_catatan WHERE aksi='lanjutkan'"))==1
  assert await db.scalar(text("SELECT count(*) FROM activity_logs WHERE aksi='jeda_lanjutkan'"))==1
 assert await snapshot(pg)==before and await counts(pg)==[1,1,1]
