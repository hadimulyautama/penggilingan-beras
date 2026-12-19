"""Delta writer kondisi Pengeringan: same canonical entry, actual PG/Rust and unchanged stock."""
import asyncio,copy,json,os,uuid
from datetime import timedelta,datetime
from pathlib import Path
import httpx,pytest,pytest_asyncio
from sqlalchemy import select,text
from app.database import now_local
from app.models import User,DryingLot,JedaProses,JedaCatatan,ProduksiAkun
from app.penggilingan.gudang1.services import jeda as native
from app.web import jeda_kondisi_rust as bridge
from tests.pg.test_proses_aktif_detail import pengeringan,dryer_pabrik
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.formulir import cap_formulir
pytestmark=pytest.mark.asyncio

async def snapshot(pg):
 async with pg() as db:
  names=(await db.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename NOT IN ('jeda_proses','jeda_catatan','activity_logs') ORDER BY tablename"))).scalars().all()
  return {n:await db.scalar(text('SELECT jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)::text) FROM "'+n.replace('"','""')+'" t')) for n in names}
async def count(pg):
 async with pg() as db:
  return [await db.scalar(text(s)) for s in ("SELECT count(*) FROM jeda_catatan WHERE aksi='kondisi'","SELECT count(*) FROM activity_logs WHERE aksi='jeda_kondisi'","SELECT count(*) FROM jeda_proses")]
async def interval(pg):
 async with pg() as db:
  return await db.scalar(text("SELECT to_jsonb(j)-'sebab' FROM jeda_proses j LIMIT 1"))
async def post(w,p=None):return await w['c'].post('/api/actions/ubah-kondisi-jeda',json=p or w['payload'])
async def status(w,p=None):return await w['c'].post('/api/actions/status-kondisi-jeda',json=p or w['payload'])
@pytest_asyncio.fixture
async def world(pg,pengeringan,monkeypatch):
 async with pg() as db:
  pr=await db.get(DryingLot,pengeringan['id']);pr.waktu_mulai_pengeringan=now_local()-timedelta(days=2);await db.commit()
  await native.hentikan(db,user=await db.get(User,pengeringan['user']),jenis='pengeringan',kode=pengeringan['kode'],sebab='Listrik padam',waktu_kejadian=now_local()-timedelta(hours=1),alasan_terlambat='Fixture sintetis')
 c=await _client(pg,'admin','Gudang 1');c.headers['X-CSRF-Token']=cap_formulir(c)
 try:
  monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST','1');await bridge.mulai();assert bridge.siap('pengeringan'),'Pengeringan Rust must be ready, not Native fallback'
  async with pg() as db:
   uid=(await db.scalar(select(ProduksiAkun).order_by(ProduksiAkun.id.desc()))).user_id
   basis=(await native.ringkasan_jeda(db,jenis='pengeringan',kode=pengeringan['kode']))['dasar']
  payload=dict(proses='pengeringan:'+pengeringan['kode'],sebab='Mesin dryer rusak',sebab_lain=None,waktu_mode='sekarang',waktu_kejadian=None,alasan_terlambat='',catatan='Motor diperiksa',dasar=basis,kunci_kiriman=str(uuid.uuid4()))
  yield {'c':c,'payload':payload,'kode':pengeringan['kode'],'pid':pengeringan['id'],'uid':uid}
 finally:await bridge.tutup();await c.aclose()

async def test_oracle_pengeringan_unicode_actual_interval_and_all_other_tables(pg,world):
 p=world['payload'];p.update(sebab='Lainnya',sebab_lain='  Sabuk <uji> 😀  ',catatan='  Catatan & kondisi  ',waktu_mode='aktual',waktu_kejadian=(now_local()-timedelta(minutes=20)).isoformat(),alasan_terlambat='  Sedang perbaikan  ')
 before=await snapshot(pg);before_interval=await interval(pg)
 async with pg() as db:
  original=db.commit;db.commit=db.flush
  out=await native.perbarui_kondisi(db,user=await db.get(User,world['uid']),jenis='pengeringan',kode=world['kode'],sebab=p['sebab'],sebab_lain=p['sebab_lain'],catatan=p['catatan'],waktu_kejadian=datetime.fromisoformat(p['waktu_kejadian']),alasan_terlambat=p['alasan_terlambat'],dasar=p['dasar'],kunci_kiriman=p['kunci_kiriman'])
  event=await db.scalar(select(JedaCatatan).where(JedaCatatan.aksi=='kondisi'));fields=['sebab','catatan','alasan_terlambat','waktu_kejadian','sidik_payload','hasil','asal_lama','dicatat_oleh'];expected={k:copy.deepcopy(getattr(event,k)) for k in fields}
  expected_audit=(await db.execute(text("SELECT new_value,alasan_perubahan,gudang FROM activity_logs WHERE aksi='jeda_kondisi'"))).one();await db.rollback();db.commit=original
 r=await post(world);assert r.status_code==200,r.text;assert r.headers['x-padiflow-writer']=='laravel-rust/0.2.0;jeda-kondisi-v1'
 async with pg() as db:
  event=await db.scalar(select(JedaCatatan).where(JedaCatatan.aksi=='kondisi'));assert {k:getattr(event,k) for k in fields}==expected
  actual=(await db.execute(text("SELECT new_value,alasan_perubahan,gudang FROM activity_logs WHERE aksi='jeda_kondisi'"))).one();assert actual==expected_audit and actual.gudang=='g1'
 assert await interval(pg)==before_interval and await snapshot(pg)==before and await count(pg)==[1,1,1]

async def test_retry_status_and_conflicting_payload(pg,world):
 r=await post(world);assert r.status_code==200,r.text;assert (await post(world)).json()==r.json();assert (await status(world)).json()['state']=='saved'
 assert (await post(world,{**world['payload'],'catatan':'Berbeda'})).status_code==409
 assert (await status(world,{**world['payload'],'catatan':'Berbeda'})).status_code==409;assert await count(pg)==[1,1,1]

async def test_concurrent_identical_intent_one_event(pg,world):
 replies=await asyncio.gather(*(post(world) for _ in range(6)));assert all(r.status_code==200 for r in replies),[r.text for r in replies];assert await count(pg)==[1,1,1]

async def test_concurrent_different_keys_stale_basis(pg,world):
 p={**world['payload'],'kunci_kiriman':str(uuid.uuid4()),'catatan':'Yang lain'}
 rs=await asyncio.gather(post(world),post(world,p));assert sorted(r.status_code for r in rs)==[200,409];assert await count(pg)==[1,1,1]

@pytest.mark.parametrize('bad',['stale','giling_cause','same_empty','future','late_reason'])
async def test_pengeringan_invalid_does_not_write(pg,world,bad):
 p=dict(world['payload'])
 if bad=='stale':p['dasar']='basi'
 if bad=='giling_cause':p['sebab']='Mesin giling rusak'
 if bad=='same_empty':p.update(sebab='Listrik padam',catatan='')
 if bad in ('future','late_reason'):p.update(waktu_mode='aktual',waktu_kejadian=(now_local()+timedelta(days=1) if bad=='future' else now_local()-timedelta(minutes=10)).isoformat(),alasan_terlambat='Uji' if bad=='future' else '')
 before=await snapshot(pg);old_interval=await interval(pg);r=await post(world,p);assert r.status_code==409,r.text
 assert await count(pg)==[0,0,1] and await snapshot(pg)==before and await interval(pg)==old_interval

@pytest.mark.parametrize('role,warehouse,view,allowed',[('admin','Gudang 1',None,True),('operator','Gudang 1',None,True),('admin','Gudang 1','operator:g1',True),('admin','Gudang 1','operator:g2',False),('operator','Gudang 2',None,False)])
async def test_effective_role_and_warehouse(pg,world,role,warehouse,view,allowed):
 from app.web.lihat_sebagai import NAMA_KUKI
 c=await _client(pg,role,warehouse);c.headers['X-CSRF-Token']=cap_formulir(c)
 if view:c.cookies.set(NAMA_KUKI,view)
 c.headers['X-CSRF-Token']=cap_formulir(c)
 try:r=await c.post('/api/actions/ubah-kondisi-jeda',json=world['payload']);assert r.status_code==(200 if allowed else 403),r.text
 finally:await c.aclose()
 assert await count(pg)==([1,1,1] if allowed else [0,0,1])

async def test_response_lost_after_commit_no_native_fallback(pg,world,monkeypatch):
 real=bridge._KLIEN.post
 async def lost(*args,**kw):
  r=await real(*args,**kw)
  if args[0].endswith('/pengeringan') and r.status_code==200:raise httpx.ReadError('Synthetic response lost after commit')
  return r
 async def forbidden(*a,**kw):raise AssertionError('Native must not run after send')
 with monkeypatch.context() as m:
  m.setattr(bridge._KLIEN,'post',lost);m.setattr(native,'perbarui_kondisi',forbidden)
  r=await post(world);assert r.status_code==503,r.text
 assert (await status(world)).json()['state']=='saved';assert (await post(world)).status_code==200;assert await count(pg)==[1,1,1]

@pytest.mark.skipif(not os.getenv('UJI_JEDA_OLD_BIN'),reason='Exact old binary supplied explicitly')
async def test_flag_rollback_and_old_binary_before_send(pg,world,monkeypatch):
 new=os.environ['PADIFLOW_JEDA_KONDISI_BIN'];old=os.environ['UJI_JEDA_OLD_BIN']
 await bridge.tutup();monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_BIN',old);await bridge.mulai();assert bridge.siap('giling') and bridge.siap('penyosohan') and not bridge.siap('pengeringan')
 real=bridge._rpc
 async def never(*a,**kw):raise AssertionError('Unadvertised kind must not send')
 with monkeypatch.context() as m:m.setattr(bridge,'_rpc',never);r=await post(world);assert r.status_code==200,r.text
 await bridge.tutup();monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_BIN',new);await bridge.mulai();assert bridge.siap('pengeringan')
 assert (await post(world)).status_code==200 and (await status(world)).json()['state']=='saved';assert await count(pg)==[1,1,1]
 monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST','0');assert bridge.siap('giling') and bridge.siap('penyosohan') and not bridge.siap('pengeringan');assert (await post(world)).status_code==200;assert await count(pg)==[1,1,1]

async def test_namespace_binding_and_company_proof(pg,world,monkeypatch):
 from app.web.api import HentikanReq,_waktu_jeda
 from app.web import security
 from starlette.requests import Request
 req=HentikanReq(**world['payload']);scope={'type':'http','method':'POST','path':'/','headers':[(b'cookie','; '.join(c.name+'='+c.value for c in world['c'].cookies.jar).encode())]};request=Request(scope)
 user=(await security.akun_opsional(request)).user;data=await bridge._input(request,user,req,_waktu_jeda(req));raw=bridge._b64(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode())
 wrong=await bridge._KLIEN.post('/api/v1/jeda-kondisi/pengeringan',json={'payload':raw},headers=bridge._headers(raw,user.id,jenis='giling'));assert wrong.status_code==403
 with monkeypatch.context() as m:
  m.setenv('HMU_COMPANY_ID','999');m.setenv('HMU_RUANG_DATA','00000000-0000-4000-8000-000000000999');headers=bridge._headers(raw,user.id,jenis='pengeringan')
 wrong=await bridge._KLIEN.post('/api/v1/jeda-kondisi/pengeringan',json={'payload':raw},headers=headers);assert wrong.status_code==403;assert await count(pg)==[0,0,1]

async def test_pengeringan_audit_failure_atomic(pg,world):
 async with pg() as db:
  await db.execute(text("CREATE FUNCTION uji_fail_pengeringan_audit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.aksi='jeda_kondisi' THEN RAISE EXCEPTION 'synthetic audit failure'; END IF; RETURN NEW; END $$"));await db.execute(text("CREATE TRIGGER uji_fail_pengeringan BEFORE INSERT ON activity_logs FOR EACH ROW EXECUTE FUNCTION uji_fail_pengeringan_audit()"));await db.commit()
 before=await interval(pg)
 try:
  r=await post(world);assert r.status_code==503,r.text;assert await count(pg)==[0,0,1] and await interval(pg)==before
  assert (await status(world)).json()['state']=='absent'
 finally:
  async with pg() as db:
   await db.execute(text('DROP TRIGGER uji_fail_pengeringan ON activity_logs'));await db.execute(text('DROP FUNCTION uji_fail_pengeringan_audit()'));await db.commit()
 assert (await post(world)).status_code==200;assert await count(pg)==[1,1,1]

async def test_grant_revoked_after_signing_denied_by_rust(pg,world,monkeypatch):
 from hmu_core import AksesProdukAnggota
 real=bridge._KLIEN.post
 async def revoke(*a,**kw):
  async with pg() as db:
   grant=await db.scalar(select(AksesProdukAnggota).where(AksesProdukAnggota.user_id==world['uid']));grant.aktif=False;await db.commit()
  return await real(*a,**kw)
 with monkeypatch.context() as m:
  m.setattr(bridge._KLIEN,'post',revoke);r=await post(world);assert r.status_code==403,r.text
 assert await count(pg)==[0,0,1]

async def test_legacy_pengeringan_pause_seed_once(pg,world):
 async with pg() as db:await db.execute(text('DELETE FROM jeda_catatan'));await db.commit()
 async with pg() as db:world['payload']['dasar']=(await native.ringkasan_jeda(db,jenis='pengeringan',kode=world['kode']))['dasar']
 assert (await post(world)).status_code==200
 async with pg() as db:
  es=(await db.scalars(select(JedaCatatan).order_by(JedaCatatan.id))).all();assert [(e.aksi,e.asal_lama,e.sebab) for e in es]==[('hentikan',True,'Listrik padam'),('kondisi',False,'Mesin dryer rusak')]
 assert await count(pg)==[1,1,1]

async def test_configured_pengeringan_cause(pg,world):
 async with pg() as db:
  await db.execute(text("INSERT INTO setelan_pabrik(kunci,nilai) VALUES('sebab_jeda',:v) ON CONFLICT(kunci) DO UPDATE SET nilai=excluded.nilai"),{'v':json.dumps({'pengeringan':['Pemeriksaan mesin sintetis'],'giling':['Mesin giling rusak']})});await db.commit()
 world['payload']['sebab']='Pemeriksaan mesin sintetis';r=await post(world);assert r.status_code==200,r.text;assert await count(pg)==[1,1,1]


async def test_image_pengeringan_flag_rollback_same_receipt(pg,world,monkeypatch):
 before=await snapshot(pg)
 monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST','0')
 r=await post(world);assert r.status_code==200,r.text;assert r.headers.get('x-padiflow-writer') is None
 monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST','1')
 assert bridge.siap('pengeringan') and bridge.siap('giling')
 r=await post(world);assert r.status_code==200,r.text;assert r.headers['x-padiflow-writer']=='laravel-rust/0.2.0;jeda-kondisi-v1'
 assert (await status(world)).json()['state']=='saved';assert await count(pg)==[1,1,1] and await snapshot(pg)==before

async def test_full_web_lifecycle_pengeringan_four_workers(pg,world):
 from tests.pg.test_jeda_kondisi_rust import test_full_web_lifecycle_four_workers as run_existing_lifecycle
 await run_existing_lifecycle(pg,world)
 log=(Path(os.environ['BUKTI_JEDA_WRITER']).parent/'web-four-workers.log').read_text()
 assert log.count('Jeda kondisi pengeringan: writer Rust siap')==4
 assert log.count('Jeda kondisi penyosohan: writer Rust siap')==4
 resource=json.loads((Path(os.environ['BUKTI_JEDA_WRITER']).parent/'four-worker-resource.json').read_text());assert resource['writers']==4
 assert log.count('Jeda kondisi giling: writer Rust siap')==4

@pytest.mark.parametrize('state',['closed','unstarted','legacy_finish_field'])
async def test_lot_time_fields_preserve_native_contract(pg,world,state):
 async with pg() as db:
  lot=await db.get(DryingLot,world['pid'])
  if state=='closed':lot.status='selesai'
  elif state=='unstarted':lot.waktu_mulai_pengeringan=None
  else:lot.waktu_selesai_pengeringan=now_local()-timedelta(minutes=30)
  await db.commit()
  if state!='closed':world['payload']['dasar']=(await native.ringkasan_jeda(db,jenis='pengeringan',kode=world['kode']))['dasar']
 before=await snapshot(pg);before_interval=await interval(pg)
 # Native checks `waktu_selesai`, which DryingLot does not expose; do not invent a new historical rule.
 async with pg() as db:
  original=db.commit;db.commit=db.flush
  try:
   await native.perbarui_kondisi(db,user=await db.get(User,world['uid']),jenis='pengeringan',kode=world['kode'],sebab=world['payload']['sebab'],catatan=world['payload']['catatan'],dasar=world['payload']['dasar'],kunci_kiriman=world['payload']['kunci_kiriman']);expected=None
  except native.JedaError as e:expected=str(e)
  finally:await db.rollback();db.commit=original
 r=await post(world)
 if expected is None:assert r.status_code==200,r.text;assert await count(pg)==[1,1,1]
 else:assert r.status_code==409 and r.json()['detail']==expected,r.text;assert await count(pg)==[0,0,1]
 assert await snapshot(pg)==before and await interval(pg)==before_interval

@pytest.mark.parametrize('mode',['line_precedes_dryer','legacy_g1_fallback'])
async def test_facility_location_matches_canonical(pg,world,mode):
 from app.models import Warehouse,Dryer,LiniProduksi
 from app.services.cakupan_fasilitas import lokasi
 async with pg() as db:
  lot=await db.get(DryingLot,world['pid']);g1=await db.scalar(select(Warehouse).where(Warehouse.kode_fungsi=='g1'));g2=await db.scalar(select(Warehouse).where(Warehouse.kode_fungsi=='g2'))
  if mode=='legacy_g1_fallback':lot.lini_produksi_id=None;lot.dryer_id=None
  else:
   assert lot.lini_produksi_id is not None
   dryer=await db.get(Dryer,lot.dryer_id);dryer.warehouse_id=g2.id
  await db.commit();assert await db.scalar(select(lokasi(DryingLot)).where(DryingLot.id==lot.id))==g1.id
 c=await _client(pg,'operator','Gudang 1');c.headers['X-CSRF-Token']=cap_formulir(c)
 try:r=await c.post('/api/actions/ubah-kondisi-jeda',json=world['payload']);assert r.status_code==200,r.text
 finally:await c.aclose()
 assert await count(pg)==[1,1,1]

async def test_historical_pause_duration_invariant(pg,world):
 until=now_local();before=await interval(pg)
 async with pg() as db:seconds=await native.tertahan_detik(db,'pengeringan',world['pid'],sampai=until)
 assert (await post(world)).status_code==200
 async with pg() as db:assert await native.tertahan_detik(db,'pengeringan',world['pid'],sampai=until)==seconds
 assert await interval(pg)==before
