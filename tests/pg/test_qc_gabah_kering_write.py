"""Atomic Catat/Tutup dry-paddy QC; real PG/Rust, canonical Native and UI."""
import asyncio,copy,json,os
from pathlib import Path
import httpx,pytest,pytest_asyncio
from sqlalchemy import select,text
from app import models as M
from app.services.seed import seed_master
from app.penggilingan.gudang1.services import qc_gabah as native
from app.web import jeda_kondisi_rust as shared,qc_gabah_kering_write as bridge
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.test_qc_gabah import _buat_batch
from tests.pg.formulir import cap_formulir
from tests.pg.jeda_writer_browser import browser
pytestmark=pytest.mark.asyncio
CAT='/api/actions/qc-gabah/kering';CLOSE='/api/actions/tutup-qc-gabah'
async def material(pg):
 async with pg() as db:
  out={t:(await db.execute(text(f'SELECT to_jsonb(t) FROM {t} t ORDER BY id'))).scalars().all() for t in ('drying_lots','drying_lot_batches','silo_storage','finished_goods_stock','byproduct_stock','peristiwa','polishing_process','milling_process')}
  out['batch_non_qc']=(await db.execute(text("SELECT to_jsonb(t)-'kadar_air_awal_persen'-'updated_at' FROM purchase_batches t ORDER BY id"))).scalars().all()
  return out
async def counts(pg):
 async with pg() as db:return [await db.scalar(text(q)) for q in ('SELECT count(*) FROM purchase_batch_qc_samples',"SELECT count(*) FROM activity_logs WHERE aksi='tutup_qc_gabah'",'SELECT count(*) FROM qc_gabah_kiriman')]
async def qc(pg):
 async with pg() as db:return (await db.execute(text('SELECT nomor_sampel,kadar_air_1,kadar_air_2,lamur,jumlah_sak_lamur,biji_hijau,densiti,input_by FROM purchase_batch_qc_samples ORDER BY id'))).all()
async def post(w,p=None,url=CAT):return await w['c'].post(url,json=p or w['p'])
async def closing(w,k='close-1'):
 r=await w['c'].get('/api/actions/pratinjau-tutup-qc',params={'kode_batch':w['p']['kode_batch']});assert r.status_code==200,r.text
 return dict(kode_batch=w['p']['kode_batch'],dasar=r.json()['dasar'],alasan='  Selesai <uji> & 😀\u001c ',kunci_kiriman=k)
@pytest_asyncio.fixture
async def world(pg,pemakai,pemasok,monkeypatch,tmp_path):
 evidence=Path(os.environ.get('BUKTI_QC_REACT') or tmp_path/'qc-react')
 monkeypatch.setenv('BUKTI_QC_REACT',str(evidence));evidence.mkdir(parents=True,exist_ok=True)
 await seed_master()
 for kind,code in [('kering','GB-WRITE-UJI'),('kering','GB-WRITE-OTHER'),('basah','GB-WRITE-WET')]:await _buat_batch(pg,pemakai,pemasok,kind,code)
 c=await _client(pg,'operator','Gudang 1');c.headers['X-CSRF-Token']=cap_formulir(c)
 from tests.pg.test_qc_sosoh_detail_rust import request_for
 req=await request_for(c);monkeypatch.setenv('PADIFLOW_QC_GABAH_KERING_WRITE_RUST','1');await shared.mulai();assert shared.siap_qc_gabah_kering(),'Actual Rust capability must be ready'
 try:yield dict(c=c,uid=req.state.akun.user.id,request=req,p=dict(kode_batch='GB-WRITE-UJI',kadar_air_1=12.345,kadar_air_2=13.455,biji_hijau='sedikit',densiti='padat',kunci_kiriman='qc-web-1'))
 finally:await shared.tutup();await c.aclose()

@pytest.mark.parametrize('values',[
 [(12.345,13.455)]*5,[(0,100),(0.005,99.995),(33.335,66.665),(1.005,2.675),(12.395,12.405)],
 [(0.01,0.02),(0.03,0.04),(0.05,0.06),(0.07,0.08),(0.09,0.1)]])
async def test_native_oracle_five_rounds_float_storage_mean_and_limits(pg,world,values):
 before=await material(pg)
 for n,(a,b) in enumerate(values,1):
  p={**world['p'],'kadar_air_1':a,'kadar_air_2':b,'kunci_kiriman':'round-'+str(n)}
  async with pg() as db:
   _,mean,count=await native.catat_qc_gabah(db,user=await db.get(M.User,world['uid']),kode_batch=p['kode_batch'],kadar_air_1=a,kadar_air_2=b,biji_hijau=p['biji_hijau'],densiti=p['densiti'],commit=False)
   expected=(await db.execute(text('SELECT nomor_sampel,kadar_air_1,kadar_air_2,lamur,jumlah_sak_lamur,biji_hijau,densiti,input_by FROM purchase_batch_qc_samples ORDER BY id'))).all()
   parent=await db.scalar(select(M.PurchaseBatch.kadar_air_awal_persen).where(M.PurchaseBatch.kode_batch==p['kode_batch']));await db.rollback()
  r=await post(world,p);assert r.status_code==200,r.text;assert r.headers['x-padiflow-writer'].endswith('qc-gabah-kering-write-v1')
  assert r.json()==dict(ok=True,pesan=f"✓ QC *{p['kode_batch']}* tercatat · pencatatan {count}/5 · rata-rata kadar air {mean:.2f}%")
  assert await qc(pg)==expected
  async with pg() as db:assert await db.scalar(select(M.PurchaseBatch.kadar_air_awal_persen).where(M.PurchaseBatch.kode_batch==p['kode_batch']))==parent
 r=await post(world,{**world['p'],'kunci_kiriman':'sixth'});assert r.status_code==400 and '5 dari 5' in r.text
 assert await counts(pg)==[5,0,5] and await material(pg)==before

async def test_parallel_replay_conflicting_body_actor_and_batch(pg,world):
 before=await material(pg);rs=await asyncio.gather(*(post(world) for _ in range(4)));assert all(r.status_code==200 for r in rs),[r.text for r in rs];assert all(r.json()==rs[0].json() for r in rs),[r.json() for r in rs]
 for extra in [dict(kadar_air_1=14),dict(kode_batch='GB-WRITE-OTHER')]:assert (await post(world,{**world['p'],**extra})).status_code==409
 c=await _client(pg,'admin');c.headers['X-CSRF-Token']=cap_formulir(c)
 try:assert (await c.post(CAT,json=world['p'])).status_code==409
 finally:await c.aclose()
 assert await counts(pg)==[1,0,1] and await material(pg)==before

async def test_close_preview_native_audit_clock_parallel_exact_replay(pg,world):
 assert (await post(world)).status_code==200;p=await closing(world);before=await material(pg)
 async with pg() as db:
  q,n=await native.tutup_qc_gabah(db,user=await db.get(M.User,world['uid']),kode_batch=p['kode_batch'],alasan=p['alasan'],dasar=p['dasar'],commit=False)
  expected=(await db.execute(text("SELECT table_name,record_id,action,aksi,field_name,old_value,new_value,changed_by,alasan_perubahan,gudang FROM activity_logs WHERE aksi='tutup_qc_gabah'"))).all();await db.rollback()
 from app.database import now_local
 start=now_local();rs=await asyncio.gather(*(post(world,p,CLOSE) for _ in range(4)));end=now_local();assert all(r.status_code==200 for r in rs),[r.text for r in rs]
 assert all(r.json()==rs[0].json() for r in rs),[r.json() for r in rs] and '1/5 pencatatan' in rs[0].json()['pesan']
 async with pg() as db:
  actual=(await db.execute(text("SELECT table_name,record_id,action,aksi,field_name,old_value,new_value,changed_by,alasan_perubahan,gudang FROM activity_logs WHERE aksi='tutup_qc_gabah'"))).all();q=await db.scalar(select(M.PurchaseBatchQc));assert start<=q.ditutup_pada<=end and q.ditutup_by==world['uid'];assert actual==expected
 assert (await post(world,{**world['p'],'kunci_kiriman':'after-close'})).status_code==400
 r=await world['c'].post('/api/actions/status-qc-gabah/tutup',json=p);assert r.json()==dict(state='saved',hasil=rs[0].json())
 assert await counts(pg)==[1,1,2] and await material(pg)==before

async def test_stale_preview_no_write_then_refresh_close(pg,world):
 assert (await post(world)).status_code==200;p=await closing(world)
 assert (await post(world,{**world['p'],'kunci_kiriman':'second'})).status_code==200;before=await counts(pg)
 r=await post(world,p,CLOSE);assert r.status_code==400 and 'berubah' in r.text and await counts(pg)==before
 p=await closing(world);assert (await post(world,p,CLOSE)).status_code==200

@pytest.mark.parametrize('bad',['missing','negative','over','nan','biji','densiti','key','cancelled'])
async def test_bad_input_no_domain_or_receipt_write(pg,world,bad):
 p=dict(world['p'])
 if bad=='missing':p['kadar_air_1']=None
 if bad=='negative':p['kadar_air_1']=-.001
 if bad=='over':p['kadar_air_2']=100.001
 if bad=='nan':p['kadar_air_1']='nan'
 if bad=='biji':p['biji_hijau']='rekaan'
 if bad=='densiti':p['densiti']=''
 if bad=='key':p['kunci_kiriman']='x'*65
 if bad=='cancelled':
  async with pg() as db:await db.execute(text("UPDATE purchase_batches SET dibatalkan_pada=now() WHERE kode_batch=:k"),dict(k=p['kode_batch']));await db.commit()
 before=await material(pg);r=await post(world,p);assert r.status_code==400,r.text
 assert await counts(pg)==[0,0,0] and await material(pg)==before

@pytest.mark.parametrize('operation',['catat','tutup'])
async def test_response_lost_after_commit_status_and_flag_rollback_no_double_write(pg,world,monkeypatch,operation):
 p=world['p'];url=CAT
 if operation=='tutup':assert (await post(world)).status_code==200;p=await closing(world);url=CLOSE
 real=shared._KLIEN.post
 async def lost(*args,**kw):
  r=await real(*args,**kw)
  if args[0].endswith('/simpan') and r.status_code==200:raise httpx.ReadError('Synthetic reply lost after commit')
  return r
 async def forbidden(*a,**kw):raise AssertionError('No Native fallback after dispatch')
 with monkeypatch.context() as m:
  m.setattr(shared._KLIEN,'post',lost);m.setattr(native,'catat_qc_gabah' if operation=='catat' else 'tutup_qc_gabah',forbidden);r=await post(world,p,url);assert r.status_code==503
 status_url='/api/actions/status-qc-gabah/'+operation;status=await world['c'].post(status_url,json=p);assert status.status_code==200 and status.json()['state']=='saved'
 before=await counts(pg);monkeypatch.setenv('PADIFLOW_QC_GABAH_KERING_WRITE_RUST','0');assert not shared.siap_qc_gabah_kering()
 assert (await world['c'].post(status_url,json=p)).json()==status.json();assert (await post(world,p,url)).json()==status.json()['hasil'];assert await counts(pg)==before

async def test_native_fallback_new_key_then_rust_replay_and_legacy_no_key(pg,world,monkeypatch):
 with monkeypatch.context() as m:
  m.setenv('PADIFLOW_QC_GABAH_KERING_WRITE_RUST','0');r=await post(world);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers
 r2=await post(world);assert r2.json()==r.json() and await counts(pg)==[1,0,1]
 p={k:v for k,v in world['p'].items() if k!='kunci_kiriman'};assert (await post(world,p)).status_code==200;assert await counts(pg)==[2,0,1]

async def test_receipt_failure_rolls_back_sample_parent_audit(pg,world):
 async with pg() as db:
  await db.execute(text("CREATE FUNCTION uji_qc_fail() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'synthetic receipt failure'; END $$"));await db.execute(text('CREATE TRIGGER uji_qc_fail BEFORE INSERT ON qc_gabah_kiriman FOR EACH ROW EXECUTE FUNCTION uji_qc_fail()'));await db.commit()
 before=await material(pg);r=await post(world);assert r.status_code==503,r.text;assert await counts(pg)==[0,0,0]
 async with pg() as db:
  assert await db.scalar(text('SELECT count(*) FROM purchase_batch_qc'))==0
  assert await db.scalar(text("SELECT kadar_air_awal_persen FROM purchase_batches WHERE kode_batch='GB-WRITE-UJI'")) is None
  await db.execute(text('DROP TRIGGER uji_qc_fail ON qc_gabah_kiriman'));await db.execute(text('DROP FUNCTION uji_qc_fail()'));await db.commit()
 assert await material(pg)==before and (await post(world)).status_code==200

@pytest.mark.parametrize('role,warehouse,view,allowed',[('admin','Gudang 2',None,True),('superadmin','Gudang 2',None,True),('operator','Gudang 2',None,False),('admin','Gudang 2','operator:g1',True),('admin','Gudang 1','operator:g2',False)])
async def test_effective_permission_same_as_native(pg,world,role,warehouse,view,allowed):
 from app.web.lihat_sebagai import NAMA_KUKI
 c=await _client(pg,'admin' if role=='superadmin' else role,warehouse)
 if role=='superadmin':
  async with pg() as db:a=await db.scalar(select(M.ProduksiAkun).order_by(M.ProduksiAkun.id.desc()));u=await db.get(M.User,a.user_id);u.role='superadmin';await db.commit()
 if view:c.cookies.set(NAMA_KUKI,view)
 c.headers['X-CSRF-Token']=cap_formulir(c)
 try:r=await c.post(CAT,json=world['p']);assert r.status_code==(200 if allowed else 403),r.text
 finally:await c.aclose()
 assert await counts(pg)==([1,0,1] if allowed else [0,0,0])

async def test_company_proof_csrf_revocation_feature_and_no_unsigned_write(pg,world,monkeypatch):
 c=bridge.command('catat',world['p']);k=world['p']['kunci_kiriman'];seen=[]
 real=shared._KLIEN.post
 async def capture(*args,**kw):seen.append((args,kw));return await real(*args,**kw)
 with monkeypatch.context() as m:m.setattr(shared._KLIEN,'post',capture);assert (await post(world)).status_code==200
 args,kw=seen[0];before=await counts(pg)
 assert (await shared._KLIEN.post(args[0],json=kw['json'])).status_code==403
 from hmu_identitas import ruang_data
 original=ruang_data.klaim_sesi
 with monkeypatch.context() as m:
  m.setattr(ruang_data,'klaim_sesi',lambda:{**original(),'company_id':999999});assert (await shared._KLIEN.post(args[0],json=kw['json'],headers=bridge._headers(kw['json']['payload'],world['uid'],False))).status_code==403
 assert (await world['c'].post(CAT,json=world['p'],headers={'X-CSRF-Token':'invalid'})).status_code==403
 async with pg() as db:await db.execute(text("INSERT INTO setelan_pabrik(kunci,nilai) VALUES('fitur_mutu','0') ON CONFLICT(kunci) DO UPDATE SET nilai='0'"));await db.commit()
 assert (await post(world)).status_code==400
 assert (await shared._KLIEN.post(*args,**kw)).status_code==400
 async with pg() as db:await db.execute(text("UPDATE setelan_pabrik SET nilai='1' WHERE kunci='fitur_mutu'"));await db.execute(text("UPDATE hmu_member_products SET aktif=false WHERE user_id=:u"),dict(u=world['uid']));await db.commit()
 assert (await shared._KLIEN.post(*args,**kw)).status_code==403 and await counts(pg)==before

async def open_qc_action(page,action):
 link=page.locator('a[href*="buka='+action+'"][href*="nilai=GB-WRITE-UJI"]').first
 try:await link.wait_for(state='attached',timeout=15000)
 except Exception:
  out=Path(os.environ['BUKTI_QC_REACT']);await page.screenshot(path=str(out/('failed-'+action+'.png')),full_page=True);(out/('failed-'+action+'.json')).write_text(json.dumps(dict(url=page.url,text=await page.locator('body').inner_text(),links=await page.locator('a[href*="buka=qc_gabah"]').evaluate_all('(es)=>es.map(e=>e.getAttribute("href"))')),ensure_ascii=False,indent=2));raise
 assert await link.count()==1
 if not await link.is_visible():await link.locator('xpath=ancestor::details[1]').locator(':scope > summary').click()
 await link.click()

async def selected_batch(page):
 el=page.locator('#lembar[open] [data-name="kode_batch"]');await el.wait_for(state='attached')
 if await el.evaluate('(e)=>e.tagName')=='SELECT':
  await el.locator('option[value="GB-WRITE-UJI"]').wait_for(state='attached');await el.select_option('GB-WRITE-UJI')
 else:assert await el.input_value()=='GB-WRITE-UJI'

@pytest.mark.parametrize('role,width',[('operator',375),('operator',390),('operator',1280),('admin',375),('admin',390),('admin',1280)])
async def test_operator_menu_catat_preview_tutup_history_real_webkit(pg,world,role,width):
 c=world['c'] if role=='operator' else await _client(pg,'admin')
 from app.web import pelanggan_rust as reader
 await reader.mulai();assert reader._KLIEN is not None
 before=await material(pg)
 try:
  async with browser(c,width) as page:
   await page.goto(page.fixture_base+'/pekerjaan?asal=mutu',wait_until='networkidle')
   await open_qc_action(page,'qc_gabah_kering')
   await selected_batch(page)
   await page.locator('#f_kadar_air_1').fill('12.345');await page.locator('#f_kadar_air_2').fill('13.455');await page.locator('#f_biji_hijau').select_option('sedikit');await page.locator('#f_densiti').select_option('padat')
   await page.screenshot(path=str(Path(os.environ['BUKTI_QC_REACT'])/f'write-{role}-{width}-form.png'),full_page=True)
   async with page.expect_response(lambda r:'/api/actions/qc-gabah/kering' in r.url and r.request.method=='POST') as response:await page.locator('#lembar #simpan').click()
   r=await response.value;assert r.status==200 and r.headers['x-padiflow-writer'].endswith('qc-gabah-kering-write-v1')
   await page.wait_for_function("!document.querySelector('#lembar').open")
   await page.goto(page.fixture_base+'/pekerjaan?asal=mutu',wait_until='networkidle')
   await open_qc_action(page,'qc_gabah_tutup')
   await selected_batch(page);await page.locator('#f_alasan').fill('Pemeriksaan selesai; uji sintetis.')
   await page.locator('#lembar #simpan').click();await page.get_by_text('Tutup QC sebelum lima pemeriksaan?',exact=True).wait_for()
   await page.screenshot(path=str(Path(os.environ['BUKTI_QC_REACT'])/f'write-{role}-{width}-confirm.png'),full_page=True)
   async with page.expect_response(lambda r:'/api/actions/tutup-qc-gabah' in r.url and r.request.method=='POST') as response:await page.get_by_role('button',name='Tutup QC dengan 1 pemeriksaan',exact=True).click()
   assert (await response.value).status==200;await page.wait_for_function("!document.querySelector('#lembar').open")
   response=await page.goto(page.fixture_base+'/riwayat-qc/gabah-kering/GB-WRITE-UJI?daftar_batas=20&tab_qc=ringkasan',wait_until='networkidle');assert response.headers.get('x-padiflow-qc-dry-reader')=='laravel-rust'
   await page.locator('[data-qc-dry-react="1"]').first.wait_for()
   assert 'Ditutup lebih awal' in await page.locator('body').inner_text();await page.locator('#qc-tab-putaran').click();assert await page.locator('.qc-history-round').count()==1
   assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
   await page.screenshot(path=str(Path(os.environ['BUKTI_QC_REACT'])/f'write-{role}-{width}-history.png'),full_page=True)
 finally:
  await reader.tutup()
  if c is not world['c']:await c.aclose()
 assert await counts(pg)==[1,1,2] and await material(pg)==before

async def test_replay_after_later_round_retains_original_response_and_same_field_timestamp(pg,world):
 first=await post(world);assert first.status_code==200
 async with pg() as db:previous=await db.scalar(select(M.PurchaseBatchQc.updated_at))
 p={**world['p'],'kunci_kiriman':'next-legitimate-round'};r=await post(world,p);assert r.status_code==200 and '2/5' in r.text
 async with pg() as db:assert await db.scalar(select(M.PurchaseBatchQc.updated_at))==previous
 assert (await post(world)).json()==first.json();assert await counts(pg)==[2,0,2]

async def test_close_receipt_failure_rolls_back_close_and_audit(pg,world):
 assert (await post(world)).status_code==200;p=await closing(world)
 async with pg() as db:
  await db.execute(text("CREATE FUNCTION uji_qc_close_fail() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.aksi='tutup' THEN RAISE EXCEPTION 'synthetic close receipt failure'; END IF; RETURN NEW; END $$"));await db.execute(text('CREATE TRIGGER uji_qc_close_fail BEFORE INSERT ON qc_gabah_kiriman FOR EACH ROW EXECUTE FUNCTION uji_qc_close_fail()'));await db.commit()
 try:
  r=await post(world,p,CLOSE);assert r.status_code==503 and await counts(pg)==[1,0,1]
  async with pg() as db:q=await db.scalar(select(M.PurchaseBatchQc));assert q.ditutup_pada is None and q.ditutup_by is None
 finally:
  async with pg() as db:await db.execute(text('DROP TRIGGER uji_qc_close_fail ON qc_gabah_kiriman'));await db.execute(text('DROP FUNCTION uji_qc_close_fail()'));await db.commit()
 assert (await post(world,p,CLOSE)).status_code==200 and await counts(pg)==[1,1,2]

async def test_long_legacy_reason_selected_before_dispatch_and_replay(pg,world,monkeypatch):
 assert (await post(world)).status_code==200;p=await closing(world);p['alasan']='Alasan lama <uji> & '*2500
 async def forbidden(*a,**k):raise AssertionError('Oversized legacy command must be decided before dispatch')
 with monkeypatch.context() as m:m.setattr(bridge,'_rpc',forbidden);r=await post(world,p,CLOSE);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers
 assert (await post(world,p,CLOSE)).json()==r.json() and await counts(pg)==[1,1,2]

@pytest.mark.parametrize('case',['empty','no_reason','missing_preview','full'])
async def test_close_domain_limits_no_write(pg,world,case):
 p=dict(kode_batch=world['p']['kode_batch'],alasan='Selesai',dasar='999:1',kunci_kiriman='close-guard')
 if case!='empty':assert (await post(world)).status_code==200;p=await closing(world)
 if case=='no_reason':p['alasan']=' \u001c '
 if case=='missing_preview':p.pop('dasar')
 if case=='full':
  for n in range(2,6):assert (await post(world,{**world['p'],'kunci_kiriman':'complete-'+str(n)})).status_code==200
 before=await counts(pg);r=await post(world,p,CLOSE);assert r.status_code==(409 if case=='missing_preview' else 400),r.text;assert await counts(pg)==before

async def test_wet_catat_and_shared_close_keep_native_lamur_and_audit(pg,world):
 p={**world['p'],'kode_batch':'GB-WRITE-WET','lamur':'iya','jumlah_sak_lamur':3};p.pop('kunci_kiriman')
 r=await world['c'].post('/api/actions/qc-gabah/basah',json=p);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers and 'Lamur total 3 sak' in r.json()['pesan']
 summary=await world['c'].get('/api/actions/pratinjau-tutup-qc',params={'kode_batch':p['kode_batch']});p=dict(kode_batch=p['kode_batch'],dasar=summary.json()['dasar'],alasan='Selesai',kunci_kiriman='wet-close')
 r=await post(world,p,CLOSE);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers;assert (await post(world,p,CLOSE)).json()==r.json()
 async with pg() as db:q=await db.scalar(select(M.PurchaseBatchQc));assert q.lamur is True and q.jumlah_sak_lamur==3 and q.ditutup_pada is not None
 assert await counts(pg)==[1,1,1]

async def test_legacy_close_without_key_keeps_original_writer(pg,world):
 p={k:v for k,v in world['p'].items() if k!='kunci_kiriman'};assert (await post(world,p)).status_code==200
 p=await closing(world);p.pop('kunci_kiriman');r=await post(world,p,CLOSE);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers and await counts(pg)==[1,1,0]

async def test_new_writer_preserves_exact_rust_reader_after_commit(pg,world,monkeypatch):
 from app.web import pelanggan_rust as reader,qc_gabah_kering_detail_rust as read
 from bs4 import BeautifulSoup
 assert read.source_ok()
 await reader.mulai();assert reader._KLIEN is not None
 try:
  assert (await post(world)).status_code==200;assert (await post(world,await closing(world),CLOSE)).status_code==200
  url='/riwayat-qc/gabah-kering/'+world['p']['kode_batch']+'?daftar_batas=20'
  actual=await world['c'].get(url);assert actual.status_code==200 and actual.headers.get('x-padiflow-qc-dry-reader')=='laravel-rust'
  with monkeypatch.context() as m:m.setenv('PADIFLOW_QC_GABAH_KERING_DETAIL_RUST','0');old=await world['c'].get(url)
  main=lambda html:str(BeautifulSoup(html,'html.parser').select_one('[data-riwayat-qc]'))
  assert main(actual.text)==main(old.text) and 'Selesai &lt;uji&gt;' in actual.text
 finally:await reader.tutup()

@pytest.mark.parametrize('action,mode',[('catat','before'),('catat','after'),('tutup','after_flag_off')])
async def test_webkit_uncertain_form_replays_same_key_without_second_preview(pg,world,monkeypatch,action,mode):
 if action=='tutup':assert (await post(world)).status_code==200
 url=CAT if action=='catat' else CLOSE;seen=[];first=True
 real=shared._KLIEN.post;execute=bridge.execute
 async def tracked(request,user,aksi,p,status=False):
  if not status:seen.append(copy.deepcopy(p))
  return await execute(request,user,aksi,p,status)
 async def interrupted(*args,**kw):
  nonlocal first
  if args[0]=='/api/v1/qc-gabah-kering/simpan' and first:
   first=False
   if mode!='before':r=await real(*args,**kw);assert r.status_code==200
   raise httpx.ReadError('Synthetic RPC reply lost '+mode)
  return await real(*args,**kw)
 monkeypatch.setattr(bridge,'execute',tracked);monkeypatch.setattr(shared._KLIEN,'post',interrupted)
 async with browser(world['c'],390) as page:
  await page.goto(page.fixture_base+'/pekerjaan?asal=mutu',wait_until='networkidle');await open_qc_action(page,'qc_gabah_kering' if action=='catat' else 'qc_gabah_tutup');await selected_batch(page)
  if action=='catat':
   await page.locator('#f_kadar_air_1').fill('12.345');await page.locator('#f_kadar_air_2').fill('13.455');await page.locator('#f_biji_hijau').select_option('sedikit');await page.locator('#f_densiti').select_option('padat')
  else:await page.locator('#f_alasan').fill('Pemeriksaan selesai <uji>.')
  await page.locator('#lembar #simpan').click()
  if action=='tutup':await page.get_by_role('button',name='Tutup QC dengan 1 pemeriksaan',exact=True).click()
  try:await page.locator('#lembar .formulir-gagal').wait_for(timeout=10000)
  except Exception:
   out=Path(os.environ['BUKTI_QC_REACT']);await page.screenshot(path=str(out/('uncertain-'+action+'-'+mode+'.png')),full_page=True);(out/('uncertain-'+action+'-'+mode+'.json')).write_text(json.dumps(dict(seen=seen,counts=await counts(pg),text=await page.locator('#lembar').inner_text(),buttons=await page.locator('#lembar button').evaluate_all('(es)=>es.map(e=>({id:e.id,text:e.textContent,disabled:e.disabled}))')),ensure_ascii=False,indent=2));raise
  assert 'Simpan belum terkonfirmasi.' in await page.locator('#lembar .formulir-gagal').inner_text()
  assert await page.locator('#lembar .grup').first.evaluate('(e)=>e.inert')
  if mode=='after_flag_off':monkeypatch.setenv('PADIFLOW_QC_GABAH_KERING_WRITE_RUST','0')
  async with page.expect_response(lambda r:'/api/actions/status-qc-gabah/'+action in r.url) as replay:await page.locator('#lembar #simpan').click()
  response=await replay.value;assert response.status==200 and (await response.json())['state']==('absent' if mode=='before' else 'saved')
  await page.wait_for_function("!document.querySelector('#lembar').open")
  assert len(seen)==(2 if mode=='before' else 1)
  if mode=='before':assert seen[0]==seen[1]
  assert await counts(pg)==([1,0,1] if action=='catat' else [1,1,2])

async def test_only_new_capability_lifecycle_starts_and_resets(pg,world,monkeypatch):
 await shared.tutup()
 for flag in ['PADIFLOW_JEDA_KONDISI_RUST','PADIFLOW_JEDA_KONDISI_SOSOH_RUST','PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST','PADIFLOW_JEDA_HENTIKAN_GILING_RUST','PADIFLOW_JEDA_LANJUTKAN_GILING_RUST','PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST','PADIFLOW_JEDA_LANJUTKAN_SOSOH_RUST','PADIFLOW_JEDA_HENTIKAN_PENGERINGAN_RUST','PADIFLOW_JEDA_LANJUTKAN_PENGERINGAN_RUST','PADIFLOW_QC_SOSOH_HASIL_RUST','PADIFLOW_QC_SOSOH_SAMPEL_RUST','PADIFLOW_QC_SOSOH_BATAL_RUST']:monkeypatch.setenv(flag,'0')
 await shared.mulai();assert shared.siap_qc_gabah_kering() and not shared.siap_qc_sosoh_hasil();assert (await post(world)).status_code==200
 await shared.tutup();assert not shared.siap_qc_gabah_kering() and shared._QC_GABAH_CAPABILITY is False

async def test_readiness_does_not_advertise_missing_receipt_schema(pg,world):
 async with pg() as db:await db.execute(text('ALTER TABLE qc_gabah_kiriman RENAME TO uji_qc_receipt_hidden'));await db.commit()
 try:
  r=await shared._KLIEN.get('/api/jeda-kondisi/readiness',headers={'x-reader-instance':shared._INSTANCE});assert r.status_code==200 and r.json()['qc_gabah_kering_write_v1'] is False and r.json()['qc_sosoh_hasil_v1'] is True
 finally:
  async with pg() as db:await db.execute(text('ALTER TABLE uji_qc_receipt_hidden RENAME TO qc_gabah_kiriman'));await db.commit()

async def test_schema_rollback_guard_preserves_used_receipt(pg,world):
 import subprocess,sys
 assert (await post(world)).status_code==200;before=await counts(pg)
 p=await asyncio.to_thread(subprocess.run,[sys.executable,'-m','alembic','downgrade','0136_siklus_timbang'],capture_output=True,text=True,timeout=30)
 assert p.returncode!=0 and 'Receipt QC sudah dipakai' in p.stderr
 async with pg() as db:assert await db.scalar(text('SELECT version_num FROM alembic_version'))=='0137_qc_gabah_kiriman'
 assert await counts(pg)==before and (await post(world)).status_code==200

async def test_webkit_stale_preview_rejected_form_editable_then_reconfirm(pg,world):
 assert (await post(world)).status_code==200
 async with browser(world['c'],390) as page:
  await page.goto(page.fixture_base+'/pekerjaan?asal=mutu',wait_until='networkidle');await open_qc_action(page,'qc_gabah_tutup');await selected_batch(page);await page.locator('#f_alasan').fill('Tetap tersimpan di draf.')
  await page.locator('#lembar #simpan').click();await page.get_by_role('button',name='Tutup QC dengan 1 pemeriksaan',exact=True).wait_for()
  assert (await post(world,{**world['p'],'kunci_kiriman':'concurrent-new-round'})).status_code==200
  async with page.expect_response(lambda r:CLOSE in r.url) as response:await page.get_by_role('button',name='Tutup QC dengan 1 pemeriksaan',exact=True).click()
  assert (await response.value).status==400;await page.locator('#lembar .formulir-gagal').wait_for()
  assert 'Jumlah pemeriksaan berubah' in await page.locator('#lembar .formulir-gagal').inner_text()
  assert not await page.locator('#lembar .grup').first.evaluate('(e)=>e.inert');assert await page.locator('#f_alasan').input_value()=='Tetap tersimpan di draf.'
  await page.locator('#lembar #simpan').click()
  async with page.expect_response(lambda r:CLOSE in r.url) as response:await page.get_by_role('button',name='Tutup QC dengan 2 pemeriksaan',exact=True).click()
  assert (await response.value).status==200;await page.wait_for_function("!document.querySelector('#lembar').open")
 assert await counts(pg)==[2,1,3]

async def test_legacy_physical_sample_order_preserves_native_half_cent(pg,world):
 # Heap reordering is legal DB maintenance; sample identity and values stay intact.
 async with pg() as db:
  user=await db.get(M.User,world['uid'])
  for a,b in [(11.01,11.02),(11.03,11.04)]:await native.catat_qc_gabah(db,user=user,kode_batch=world['p']['kode_batch'],kadar_air_1=a,kadar_air_2=b,biji_hijau='sedikit',densiti='padat')
  await db.execute(text('CREATE INDEX uji_qc_physical_desc ON purchase_batch_qc_samples(nomor_sampel DESC)'));await db.execute(text('CLUSTER purchase_batch_qc_samples USING uji_qc_physical_desc'));await db.execute(text('ANALYZE purchase_batch_qc_samples'));await db.commit()
 try:
  async with pg() as db:
   q=await db.scalar(select(M.PurchaseBatchQc));order=(await db.execute(select(M.PurchaseBatchQcSample.nomor_sampel).where(M.PurchaseBatchQcSample.purchase_batch_qc_id==q.id))).scalars().all();assert order==[2,1]
   _,mean,n=await native.catat_qc_gabah(db,user=await db.get(M.User,world['uid']),kode_batch=world['p']['kode_batch'],kadar_air_1=.01,kadar_air_2=.02,biji_hijau='sedikit',densiti='padat',commit=False)
   expected=await db.scalar(select(M.PurchaseBatch.kadar_air_awal_persen).where(M.PurchaseBatch.kode_batch==world['p']['kode_batch']));await db.rollback()
  p={**world['p'],'kadar_air_1':.01,'kadar_air_2':.02};r=await post(world,p);assert r.status_code==200,r.text
  assert r.json()['pesan'].endswith(f'{mean:.2f}%'),dict(native=repr(mean),response=r.json())
  async with pg() as db:assert await db.scalar(select(M.PurchaseBatch.kadar_air_awal_persen).where(M.PurchaseBatch.kode_batch==p['kode_batch']))==expected
 finally:
  async with pg() as db:await db.execute(text('DROP INDEX uji_qc_physical_desc'));await db.commit()

@pytest.mark.parametrize('role,width',[('operator',390),('admin',1280)])
async def test_webkit_absent_replay_validation_restores_preview(pg,world,monkeypatch,role,width):
 assert (await post(world)).status_code==200
 c=world['c'] if role=='operator' else await _client(pg,'admin')
 real=shared._KLIEN.post;first=True
 async def interrupted(*args,**kw):
  nonlocal first
  if args[0]=='/api/v1/qc-gabah-kering/simpan' and first:
   first=False
   raise httpx.ReadError('Synthetic closure lost before commit')
  return await real(*args,**kw)
 monkeypatch.setattr(shared._KLIEN,'post',interrupted)
 try:
  async with browser(c,width) as page:
   await page.goto(page.fixture_base+'/pekerjaan?asal=mutu',wait_until='networkidle');await open_qc_action(page,'qc_gabah_tutup');await selected_batch(page)
   await page.locator('#f_alasan').fill('Alasan tetap di draf.')
   await page.locator('#lembar #simpan').click();await page.get_by_role('button',name='Tutup QC dengan 1 pemeriksaan',exact=True).click()
   await page.locator('#lembar .formulir-gagal').wait_for()
   assert await page.locator('#lembar .grup').first.evaluate('(e)=>e.inert')
   assert await counts(pg)==[1,0,1]
   assert (await post(world,{**world['p'],'kunci_kiriman':'new-round-during-lost-close'})).status_code==200
   before=await material(pg)
   async with page.expect_response(lambda r:CLOSE in r.url) as response:await page.locator('#lembar #simpan').click()
   assert (await response.value).status==400
   await page.wait_for_function("!document.querySelector('#lembar .grup').inert")
   assert 'Jumlah pemeriksaan berubah' in await page.locator('#lembar .formulir-gagal').inner_text()
   assert await page.locator('#f_alasan').input_value()=='Alasan tetap di draf.'
   assert await counts(pg)==[2,0,2] and await material(pg)==before
   await page.locator('#lembar #simpan').click()
   async with page.expect_response(lambda r:CLOSE in r.url) as response:await page.get_by_role('button',name='Tutup QC dengan 2 pemeriksaan',exact=True).click()
   assert (await response.value).status==200;await page.wait_for_function("!document.querySelector('#lembar').open")
  assert await counts(pg)==[2,1,3] and await material(pg)==before
 finally:
  if c is not world['c']:await c.aclose()
