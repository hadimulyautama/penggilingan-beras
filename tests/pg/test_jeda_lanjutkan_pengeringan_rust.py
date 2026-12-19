"""Pengeringan resume only: Native oracle, real PG/Rust/session, no stock/result mutation."""
import asyncio,copy,json,os,uuid
from datetime import timedelta,timezone,datetime
from pathlib import Path
import httpx,pytest,pytest_asyncio
from sqlalchemy import select,text
from app.database import now_local
from app.models import User,DryingLot,JedaProses,JedaCatatan,ProduksiAkun
from app.penggilingan.gudang1.services import jeda as native
from app.web import jeda_kondisi_rust as shared,jeda_lanjutkan_pengeringan_rust as bridge
from tests.pg.test_jeda_hentikan_pengeringan_rust import world as halt_world,pengeringan,dryer_pabrik,snapshot
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.formulir import cap_formulir
pytestmark=pytest.mark.asyncio
async def counts(pg):
 async with pg() as db:return [await db.scalar(text(q)) for q in ("SELECT count(*) FROM jeda_proses","SELECT count(*) FROM jeda_proses WHERE selesai IS NOT NULL","SELECT count(*) FROM jeda_catatan WHERE aksi='lanjutkan' AND kunci_kiriman IS NOT NULL","SELECT count(*) FROM activity_logs WHERE aksi='jeda_lanjutkan'")]
async def basis(pg,w):
 async with pg() as db:w['payload']['dasar']=(await native.ringkasan_jeda(db,jenis='pengeringan',kode=w['kode']))['dasar']
async def post(w,p=None):return await w['c'].post('/api/actions/lanjutkan-proses',json=p or w['payload'])
async def status(w,p=None):return await w['c'].post('/api/actions/status-lanjutkan-pengeringan',json=p or w['payload'])
@pytest_asyncio.fixture
async def world(pg,halt_world,monkeypatch):
 w=halt_world;monkeypatch.setenv('PADIFLOW_JEDA_LANJUTKAN_PENGERINGAN_RUST','1');assert shared.siap_lanjutkan_pengeringan()
 async with pg() as db:
  await native.hentikan(db,user=await db.get(User,w['uid']),jenis='pengeringan',kode=w['kode'],sebab='Listrik padam',waktu_kejadian=now_local()-timedelta(hours=3),alasan_terlambat='Fixture jeda awal',kunci_kiriman='fixture-halt')
  w['jid']=(await db.scalar(select(JedaProses))).id
 w['payload']={k:v for k,v in w['payload'].items() if k not in ('sebab','sebab_lain','catatan')};w['payload']['kunci_kiriman']=str(uuid.uuid4());await basis(pg,w);yield w
@pytest.mark.parametrize('mode',['local','utc','naive','legacy','cancelled_events','fraction'])
async def test_native_oracle_resume_same_interval(pg,world,mode):
 p=world['payload'];t=now_local()-timedelta(minutes=20)
 async with pg() as db:
  pause=await db.get(JedaProses,world['jid']);before_pause={k:copy.deepcopy(getattr(pause,k)) for k in ['id','jenis','milling_process_id','drying_lot_id','polishing_process_id','sebab','mulai','created_at','dicatat_oleh','dibatalkan_pada']}
  if mode=='legacy':await db.execute(text('DELETE FROM jeda_catatan'))
  if mode=='cancelled_events':await db.execute(text('UPDATE jeda_catatan SET dibatalkan_pada=now()'))
  if mode=='fraction':t=pause.mulai+timedelta(seconds=1337,microseconds=123456)
  await db.commit()
 await basis(pg,world)
 if mode=='utc':t=t.astimezone(timezone.utc)
 if mode=='naive':t=t.replace(tzinfo=None)
 p.update(waktu_mode='aktual',waktu_kejadian=t.isoformat(),alasan_terlambat='  Pemeriksaan selesai é 😀  ',sebab='ignored',sebab_lain='ignored',catatan='ignored')
 before=await snapshot(pg)
 async with pg() as db:
  db.commit=db.flush;r=await native.lanjutkan(db,user=await db.get(User,world['uid']),jenis='pengeringan',kode=world['kode'],waktu_kejadian=t,alasan_terlambat=p['alasan_terlambat'],dasar=p['dasar'],kunci_kiriman=p['kunci_kiriman'])
  e=await db.scalar(select(JedaCatatan).where(JedaCatatan.kunci_kiriman==p['kunci_kiriman']));fields=['aksi','sebab','catatan','alasan_terlambat','waktu_kejadian','sidik_payload','hasil','asal_lama','dicatat_oleh'];expected={k:copy.deepcopy(getattr(e,k)) for k in fields};end=(await db.get(JedaProses,world['jid'])).selesai;audit=(await db.execute(text("SELECT new_value,alasan_perubahan,gudang FROM activity_logs WHERE aksi='jeda_lanjutkan'"))).one();initial=(await db.execute(text("SELECT aksi,waktu_kejadian,dicatat_pada,dicatat_oleh,sebab,asal_lama FROM jeda_catatan WHERE jeda_id=:j AND dibatalkan_pada IS NULL AND aksi!='lanjutkan' ORDER BY id"),{'j':world['jid']})).all();await db.rollback()
 response=await post(world);assert response.status_code==200,response.text;assert response.headers['x-padiflow-writer']=='laravel-rust/0.2.0;jeda-lanjutkan-pengeringan-v1';assert response.json()['pesan']==f'▶️ *{r.kode}* dilanjutkan — tertahan {((r.tertahan_detik or 0)/3600):.1f} jam ({r.sebab}).'
 async with pg() as db:
  e=await db.scalar(select(JedaCatatan).where(JedaCatatan.kunci_kiriman==p['kunci_kiriman']));assert {k:getattr(e,k) for k in fields}==expected;pause=await db.get(JedaProses,world['jid']);assert {k:getattr(pause,k) for k in before_pause}==before_pause and pause.selesai==end
  assert (await db.execute(text("SELECT new_value,alasan_perubahan,gudang FROM activity_logs WHERE aksi='jeda_lanjutkan'"))).one()==audit
  assert (await db.execute(text("SELECT aksi,waktu_kejadian,dicatat_pada,dicatat_oleh,sebab,asal_lama FROM jeda_catatan WHERE jeda_id=:j AND dibatalkan_pada IS NULL AND aksi!='lanjutkan' ORDER BY id"),{'j':world['jid']})).all()==initial
 assert await counts(pg)==[1,1,1,1] and await snapshot(pg)==before
async def test_now_server_clock_parallel_and_replay(pg,world):
 p=world['payload'];p.update(waktu_kejadian=(now_local()+timedelta(days=99)).isoformat(),alasan_terlambat='ignored');before=now_local();rs=await asyncio.gather(*(post(world) for _ in range(6)));after=now_local();assert all(r.status_code==200 for r in rs),[r.text for r in rs];assert all(r.json()==rs[0].json() for r in rs)
 async with pg() as db:
  j=await db.get(JedaProses,world['jid']);e=await db.scalar(select(JedaCatatan).where(JedaCatatan.kunci_kiriman==p['kunci_kiriman']));assert before<=j.selesai<=after and j.selesai==e.waktu_kejadian==e.dicatat_pada and e.alasan_terlambat is None;assert e.hasil['tertahan_detik']==(j.selesai-j.mulai).total_seconds()
 assert (await status(world)).json()['state']=='saved';assert await counts(pg)==[1,1,1,1]
async def test_parallel_distinct_keys_stale_once(pg,world):
 rs=await asyncio.gather(post(world),post(world,{**world['payload'],'kunci_kiriman':str(uuid.uuid4())}));assert sorted(r.status_code for r in rs)==[200,409],[r.text for r in rs];assert await counts(pg)==[1,1,1,1]
@pytest.mark.parametrize('bad',['stale','future','before_start','before_last','late_reason','closed','no_active','cancelled_pause'])
async def test_invalid_native_parity_no_close(pg,world,bad):
 p=world['payload'];t=now_local()-timedelta(minutes=20)
 if bad=='stale':p['dasar']='stale'
 if bad in ('future','before_start','before_last','late_reason'):
  t=now_local()+timedelta(days=1) if bad=='future' else now_local()-timedelta(days=3) if bad=='before_start' else now_local()-timedelta(hours=4) if bad=='before_last' else t;p.update(waktu_mode='aktual',waktu_kejadian=t.isoformat(),alasan_terlambat='' if bad=='late_reason' else 'Fixture')
 if bad in ('closed','no_active','cancelled_pause'):
  async with pg() as db:
   j=await db.get(JedaProses,world['jid']);pr=await db.get(DryingLot,world['pid'])
   if bad=='closed':pr.status='selesai'
   if bad=='no_active':j.selesai=now_local()-timedelta(hours=1)
   if bad=='cancelled_pause':j.dibatalkan_pada=now_local()
   await db.commit()
  if bad!='closed':await basis(pg,world)
 before=await snapshot(pg);old=await counts(pg)
 async with pg() as db:
  db.commit=db.flush
  try:await native.lanjutkan(db,user=await db.get(User,world['uid']),jenis='pengeringan',kode=world['kode'],waktu_kejadian=datetime.fromisoformat(p['waktu_kejadian']) if p['waktu_mode']=='aktual' else None,alasan_terlambat=p['alasan_terlambat'] if p['waktu_mode']=='aktual' else '',dasar=p['dasar'],kunci_kiriman=p['kunci_kiriman']);raise AssertionError('Native should reject')
  except native.JedaError as e:expected=str(e)
  finally:await db.rollback()
 r=await post(world);assert r.status_code==409 and r.json()['detail']==expected,r.text;assert await counts(pg)==old and await snapshot(pg)==before
@pytest.mark.parametrize('role,warehouse,view,allowed',[('admin','Gudang 1',None,True),('operator','Gudang 1',None,True),('admin','Gudang 1','operator:g1',True),('admin','Gudang 1','operator:g2',False),('operator','Gudang 2',None,False)])
async def test_permissions_no_overgrant(pg,world,role,warehouse,view,allowed):
 from app.web.lihat_sebagai import NAMA_KUKI
 c=await _client(pg,role,warehouse)
 if view:c.cookies.set(NAMA_KUKI,view)
 c.headers['X-CSRF-Token']=cap_formulir(c)
 try:r=await c.post('/api/actions/lanjutkan-proses',json=world['payload']);assert r.status_code==(200 if allowed else 403),(r.status_code,r.text[:180])
 finally:await c.aclose()
 assert await counts(pg)==([1,1,1,1] if allowed else [1,0,0,0])
@pytest.mark.parametrize('legacy',[False,True])
async def test_audit_failure_rolls_back_pause_end(pg,world,legacy):
 if legacy:
  async with pg() as db:await db.execute(text('DELETE FROM jeda_catatan'));await db.commit()
  await basis(pg,world)
 async with pg() as db:await db.execute(text("CREATE FUNCTION uji_fail_resume_audit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.aksi='jeda_lanjutkan' THEN RAISE EXCEPTION 'synthetic audit failure'; END IF; RETURN NEW; END $$"));await db.execute(text('CREATE TRIGGER uji_fail_resume BEFORE INSERT ON activity_logs FOR EACH ROW EXECUTE FUNCTION uji_fail_resume_audit()'));await db.commit()
 try:assert (await post(world)).status_code==503;assert await counts(pg)==[1,0,0,0];assert (await status(world)).json()['state']=='absent'
 finally:
  async with pg() as db:await db.execute(text('DROP TRIGGER uji_fail_resume ON activity_logs'));await db.execute(text('DROP FUNCTION uji_fail_resume_audit()'));await db.commit()
 assert (await post(world)).status_code==200 and await counts(pg)==[1,1,1,1]
async def test_lost_commit_status_no_native_fallback(pg,world,monkeypatch):
 real=shared._KLIEN.post
 async def lost(*a,**kw):
  r=await real(*a,**kw)
  if a[0].endswith('/jeda-lanjutkan/pengeringan') and r.status_code==200:raise httpx.ReadError('Synthetic response lost AFTER real commit')
  return r
 async def never(*a,**kw):raise AssertionError('No Native fallback after RPC')
 with monkeypatch.context() as m:m.setattr(shared._KLIEN,'post',lost);m.setattr(native,'lanjutkan',never);assert (await post(world)).status_code==503
 assert (await status(world)).json()['state']=='saved';assert (await post(world)).status_code==200;assert await counts(pg)==[1,1,1,1]
async def test_image_resume_flag_rollback_same_receipt(pg,world,monkeypatch):
 before=await snapshot(pg);r=await post(world);assert r.status_code==200 and 'x-padiflow-writer' in r.headers
 monkeypatch.setenv('PADIFLOW_JEDA_LANJUTKAN_PENGERINGAN_RUST','0');r=await post(world);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers;assert (await status(world)).json()['state']=='saved';assert shared.siap_hentikan_giling() and not shared.siap_lanjutkan_pengeringan()
 monkeypatch.setenv('PADIFLOW_JEDA_LANJUTKAN_PENGERINGAN_RUST','1');assert (await post(world)).status_code==200;assert await counts(pg)==[1,1,1,1] and await snapshot(pg)==before
async def test_old_174_binary_native_before_send_then_rust_replay(pg,world,monkeypatch):
 new=os.environ['PADIFLOW_JEDA_KONDISI_BIN'];await shared.tutup();monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_BIN',os.environ['UJI_JEDA_OLD_BIN']);await shared.mulai();assert shared.siap_hentikan_giling() and not shared.siap_lanjutkan_pengeringan()
 async def never(*a,**kw):raise AssertionError('No resume RPC without capability')
 with monkeypatch.context() as m:m.setattr(bridge,'_rpc',never);assert (await post(world)).status_code==200
 await shared.tutup();monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_BIN',new);await shared.mulai();assert shared.siap_lanjutkan_pengeringan();assert (await post(world)).status_code==200 and (await status(world)).json()['state']=='saved';assert await counts(pg)==[1,1,1,1]
async def test_source_namespace_company_csrf_and_revocation(pg,world,monkeypatch):
 from app.web.api import LanjutkanReq,_waktu_jeda
 from app.web import security
 from starlette.requests import Request
 req=LanjutkanReq(**world['payload']);request=Request({'type':'http','method':'POST','path':'/','headers':[(b'cookie','; '.join(c.name+'='+c.value for c in world['c'].cookies.jar).encode())]});user=(await security.akun_opsional(request)).user;data=await bridge._input(request,user,req,_waktu_jeda(req));raw=shared._b64(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode())
 wrong=await shared._KLIEN.post('/api/v1/jeda-lanjutkan/pengeringan',json={'payload':raw},headers=shared._headers(raw,user.id));assert wrong.status_code==403
 from hmu_identitas import ruang_data
 original=ruang_data.klaim_sesi
 with monkeypatch.context() as m:
  m.setattr(ruang_data,'klaim_sesi',lambda:{**original(),'company_id':999999});assert (await shared._KLIEN.post('/api/v1/jeda-lanjutkan/pengeringan',json={'payload':raw},headers=bridge._headers(raw,user.id))).status_code==403
 assert (await world['c'].post('/api/actions/lanjutkan-proses',json=world['payload'],headers={'X-CSRF-Token':'invalid'})).status_code==403
 async with pg() as db:await db.execute(text("UPDATE hmu_member_products SET aktif=false WHERE user_id=:u AND produk='padiflow'"),{'u':world['uid']});await db.commit()
 r=await shared._KLIEN.post('/api/v1/jeda-lanjutkan/pengeringan',json={'payload':raw},headers=bridge._headers(raw,user.id));assert r.status_code==403;assert await counts(pg)==[1,0,0,0]
async def test_condition_and_historical_cutoff_unchanged(pg,world):
 async with pg() as db:
  await native.perbarui_kondisi(db,user=await db.get(User,world['uid']),jenis='pengeringan',kode=world['kode'],sebab='Jam kerja habis',catatan='Uji kondisi terakhir',waktu_kejadian=now_local()-timedelta(hours=1),alasan_terlambat='Fixture',kunci_kiriman='fixture-condition')
  until=now_local()-timedelta(minutes=30);before=await native.tertahan_detik(db,'pengeringan',world['pid'],sampai=until);rows=(await db.execute(text("SELECT to_jsonb(e) FROM jeda_catatan e ORDER BY id"))).scalars().all();oldpause=(await db.execute(text('SELECT to_jsonb(j)-\'selesai\' FROM jeda_proses j'))).scalar()
 await basis(pg,world);r=await post(world);assert r.status_code==200,r.text
 async with pg() as db:
  assert await native.tertahan_detik(db,'pengeringan',world['pid'],sampai=until)==before;assert (await db.execute(text("SELECT to_jsonb(e) FROM jeda_catatan e WHERE kunci_kiriman IN ('fixture-halt','fixture-condition') ORDER BY id"))).scalars().all()==rows;assert (await db.execute(text('SELECT to_jsonb(j)-\'selesai\' FROM jeda_proses j'))).scalar()==oldpause;assert (await db.get(JedaProses,world['jid'])).sebab=='Jam kerja habis'
async def test_resume_only_flag_starts_lifecycle(pg,world,monkeypatch):
 await shared.tutup()
 for flag in ['PADIFLOW_JEDA_KONDISI_RUST','PADIFLOW_JEDA_KONDISI_SOSOH_RUST','PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST','PADIFLOW_JEDA_HENTIKAN_GILING_RUST','PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST','PADIFLOW_JEDA_LANJUTKAN_GILING_RUST','PADIFLOW_JEDA_LANJUTKAN_SOSOH_RUST','PADIFLOW_JEDA_HENTIKAN_PENGERINGAN_RUST']:monkeypatch.setenv(flag,'0')
 await shared.mulai();assert shared.siap_lanjutkan_pengeringan() and not shared.siap_hentikan_giling() and not shared.siap();assert (await post(world)).status_code==200

async def test_full_web_resume_four_workers(pg,world):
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
                r=await c.post('/api/actions/lanjutkan-proses',json=world['payload'])
                assert r.status_code==200,r.text
                assert r.headers['x-padiflow-writer']=='laravel-rust/0.2.0;jeda-lanjutkan-pengeringan-v1'
                assert epoch.exists() and (epoch.stat().st_ino,epoch.stat().st_mtime_ns)!=old_marker
                replies=await asyncio.gather(*(c.post('/api/actions/lanjutkan-proses',json=world['payload']) for _ in range(8)))
                assert all(r.status_code==200 for r in replies),[r.text for r in replies]
                assert await counts(pg)==[1,1,1,1]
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


@pytest.mark.parametrize('missing',['dasar','kunci_kiriman'])
async def test_unkeyed_rejected_before_rpc(pg,world,monkeypatch,missing):
 async def never(*a,**kw):raise AssertionError('No RPC without canonical intent')
 p={k:v for k,v in world['payload'].items() if k!=missing}
 with monkeypatch.context() as m:m.setattr(bridge,'_rpc',never);r=await post(world,p);assert r.status_code==409
 assert await counts(pg)==[1,0,0,0]

async def test_two_actors_parallel_close_once(pg,world):
 c=await _client(pg,'operator','Gudang 1');c.headers['X-CSRF-Token']=cap_formulir(c);other={**world['payload'],'kunci_kiriman':str(uuid.uuid4())}
 try:
  rs=await asyncio.gather(post(world),c.post('/api/actions/lanjutkan-proses',json=other));assert sorted(r.status_code for r in rs)==[200,409],[r.text[:180] for r in rs]
  if rs[0].status_code==200:assert (await c.post('/api/actions/lanjutkan-proses',json=world['payload'])).status_code==409
  else:assert (await post(world,other)).status_code==409
  assert await counts(pg)==[1,1,1,1]
 finally:await c.aclose()

async def test_rust_pause_to_rust_resume_preserves_original(pg,halt_world):
 w=halt_world;r=await w['c'].post('/api/actions/hentikan-proses',json=w['payload']);assert r.status_code==200 and r.headers['x-padiflow-writer'].endswith('jeda-hentikan-pengeringan-v1')
 async with pg() as db:
  j=await db.scalar(select(JedaProses));w['jid']=j.id;before_pause=(await db.execute(text("SELECT to_jsonb(j)-'selesai' FROM jeda_proses j"))).scalar();before_event=(await db.execute(text('SELECT to_jsonb(e) FROM jeda_catatan e'))).scalar()
 w['payload']={k:v for k,v in w['payload'].items() if k not in ('sebab','sebab_lain','catatan')};w['payload']['kunci_kiriman']=str(uuid.uuid4());await basis(pg,w);before=await snapshot(pg)
 rs=await asyncio.gather(*(post(w) for _ in range(4)));assert all(r.status_code==200 and r.headers['x-padiflow-writer'].endswith('jeda-lanjutkan-pengeringan-v1') for r in rs)
 async with pg() as db:
  assert (await db.execute(text("SELECT to_jsonb(j)-'selesai' FROM jeda_proses j"))).scalar()==before_pause
  assert (await db.execute(text("SELECT to_jsonb(e) FROM jeda_catatan e WHERE aksi='hentikan'"))).scalar()==before_event
 assert await counts(pg)==[1,1,1,1] and await snapshot(pg)==before

async def test_legacy_finish_field_native_resume_parity(pg,world):
 async with pg() as db:lot=await db.get(DryingLot,world['pid']);lot.waktu_selesai_pengeringan=now_local()-timedelta(hours=2);await db.commit()
 await basis(pg,world);before=await snapshot(pg);assert (await post(world)).status_code==200;assert await counts(pg)==[1,1,1,1] and await snapshot(pg)==before

async def test_other_lot_same_dryer_history_unchanged(pg,world):
 async with pg() as db:
  lot=await db.get(DryingLot,world['pid']);other=DryingLot(kode_lot='PGR-UJI-OLD',dryer_id=lot.dryer_id,lini_produksi_id=lot.lini_produksi_id,status='selesai',created_by=lot.created_by,waktu_mulai_pengeringan=now_local()-timedelta(days=10),waktu_selesai_pengeringan=now_local()-timedelta(days=9));db.add(other);await db.flush();oid=other.id
  db.add(JedaProses(jenis='pengeringan',drying_lot_id=oid,sebab='Jam kerja habis',mulai=now_local()-timedelta(days=10)+timedelta(hours=1),selesai=now_local()-timedelta(days=10)+timedelta(hours=2),dicatat_oleh=world['uid']));await db.commit();old=(await db.execute(text('SELECT to_jsonb(j) FROM jeda_proses j WHERE drying_lot_id=:p'),{'p':oid})).scalar()
 before=await snapshot(pg);assert (await post(world)).status_code==200
 async with pg() as db:assert (await db.execute(text('SELECT to_jsonb(j) FROM jeda_proses j WHERE drying_lot_id=:p'),{'p':oid})).scalar()==old
 assert await counts(pg)==[2,2,1,1] and await snapshot(pg)==before
