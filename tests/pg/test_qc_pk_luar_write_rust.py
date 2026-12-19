"""One QC intent, canonical Native parity, PG18.6/Rust and real existing form."""
import asyncio,copy,json,os
from pathlib import Path
import httpx,pytest,pytest_asyncio
from sqlalchemy import select,text
from app import models as M
from app.database import now_local
from app.services.seed import seed_master
from app.penggilingan.gudang2 import service as native
from app.web import jeda_kondisi_rust as shared,qc_pk_luar_write as bridge
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.formulir import cap_formulir
from tests.pg.jeda_writer_browser import browser
pytestmark=pytest.mark.asyncio
URL='/api/actions/qc-pk-luar';STATUS='/api/actions/status-qc-pk-luar'
async def counts(pg):
 async with pg() as db:return [await db.scalar(text(q)) for q in ('SELECT count(*) FROM pk_purchase_qc_logs',"SELECT count(*) FROM activity_logs WHERE table_name='pk_purchase_qc_logs'",'SELECT count(*) FROM qc_pk_luar_kiriman')]
async def material(pg):
 async with pg() as db:return {t:(await db.execute(text(f'SELECT to_jsonb(t) FROM {t} t ORDER BY id'))).scalars().all() for t in ('pk_purchase_batches','pk_gudang2_intakes','milling_process','milling_progress_logs','polishing_process','polishing_output_logs','silo_storage','finished_goods_stock','byproduct_stock','peristiwa','internal_transfers')}
async def facts(db):
 log=(await db.execute(text('SELECT kadar_air,broken_persen,susut_persen,butir_kuning,gabah,merang,catatan_lab,input_by,asal_lama FROM pk_purchase_qc_logs ORDER BY id'))).all()
 snap=(await db.execute(text("SELECT to_jsonb(t)-'id'-'created_at'-'updated_at' FROM pk_purchase_verifications t ORDER BY id"))).scalars().all()
 audit=(await db.execute(text("SELECT table_name,action,field_name,old_value,new_value,changed_by,alasan_perubahan,aksi,gudang FROM activity_logs WHERE table_name='pk_purchase_qc_logs' ORDER BY id"))).all()
 return log,snap,audit
async def post(w,p=None):return await w['c'].post(URL,json=p or w['p'])
@pytest_asyncio.fixture
async def world(pg,pemakai,pemasok,monkeypatch,tmp_path):
 evidence=Path(os.environ.get('BUKTI_QC_REACT') or tmp_path/'qc-pk-luar');evidence.mkdir(parents=True,exist_ok=True);monkeypatch.setenv('BUKTI_QC_REACT',str(evidence))
 await seed_master()
 c=await _client(pg,'admin','Gudang 2');c.headers['X-CSRF-Token']=cap_formulir(c)
 from tests.pg.test_qc_sosoh_detail_rust import request_for
 req=await request_for(c);uid=req.state.akun.user.id
 async with pg() as db:
  for code in ('PKB-QC-UJI','PKB-QC-OTHER'):
   db.add(M.PkPurchaseBatch(kode_batch=code,supplier_id=pemasok.id,berat_total_kg=2500,jenis_pk='kl',tanggal_pembelian=now_local().date(),waktu_pembelian=now_local(),input_by=uid,status_batch='diterima',sumber_berat='manual'))
  await db.commit()
 assert bridge.source_ok();monkeypatch.setenv('PADIFLOW_QC_PK_LUAR_WRITE_RUST','1');await shared.mulai();assert shared.siap_qc_pk_luar(),'Actual Rust QC PK luar capability must be ready'
 try:yield dict(c=c,uid=uid,request=req,p=dict(kode_batch='PKB-QC-UJI',kadar_air=13.45,broken=2.675,penyusutan=1.005,butir_kuning=' Sedikit ',gabah='bersih',merang='banyak',catatan_lab='  Catatan <uji> & 😀\u001c ',kunci_kiriman='pk-qc-web-1'))
 finally:await shared.tutup();await c.aclose()

@pytest.mark.parametrize('numbers',[(13.45,2.675,1.005),(None,None,None),(.005,.015,99.995),(100,100,100),(.00000001,None,66.665)])
async def test_native_oracle_numeric_snapshot_note_and_audit(pg,world,numbers):
 numbers=tuple(float(v) if v is not None else None for v in numbers)
 before=await material(pg)
 for n,qual in enumerate([('sedikit','bersih','banyak'),('sedang','sedikit','parah'),('bersih','banyak','sedikit')],1):
  p={**world['p'],'kadar_air':numbers[0],'broken':numbers[1],'penyusutan':numbers[2],'butir_kuning':qual[0],'gabah':qual[1],'merang':qual[2],'catatan_lab':world['p']['catatan_lab'] if n==1 else '   ','kunci_kiriman':'oracle-'+str(n)}
  async with pg() as db:
   r=await native.log_pk_qc(db,user=await db.get(M.User,world['uid']),kode=p['kode_batch'],kadar_air=p['kadar_air'],broken=p['broken'],penyusutan_persen=p['penyusutan'],butir_kuning=p['butir_kuning'],gabah=p['gabah'],merang=p['merang'],catatan_lab=p['catatan_lab'],commit=False)
   expected=await facts(db);count=r.qc_count;await db.rollback()
  r=await post(world,p);assert r.status_code==200,r.text;assert r.headers['x-padiflow-writer'].endswith('qc-pk-luar-write-v1')
  assert r.json()==bridge.hasil(dict(kode=p['kode_batch'],jumlah=count,angka=[repr(float(v)) if v is not None else None for v in numbers],kualitatif=list(qual)))
  async with pg() as db:assert await facts(db)==expected
 assert await counts(pg)==[3,3,3] and await material(pg)==before

async def test_history_missing_unknown_legacy_and_price_fields_preserved(pg,world):
 async with pg() as db:
  b=await db.scalar(select(M.PkPurchaseBatch).where(M.PkPurchaseBatch.kode_batch==world['p']['kode_batch']))
  db.add(M.PkPurchaseQcLog(pk_purchase_batch_id=b.id,kadar_air=None,broken_persen=1.23,susut_persen=None,butir_kuning='lama',gabah='bersih',merang=None,catatan_lab='Histori tetap',waktu=now_local(),input_by=None,asal_lama=True))
  db.add(M.PkPurchaseVerification(pk_purchase_batch_id=b.id,kadar_air=99,broken_persen=None,penyusutan_persen=55,keputusan='tolak',alasan_tolak='Riwayat lama',harga_per_kg=5000,total_biaya=123456,metode_harga='total',verified_by=world['uid'],waktu_verifikasi=now_local(),status_verifikasi='lama'))
  await db.commit()
 before=await material(pg);p={**world['p'],'catatan_lab':'  '}
 async with pg() as db:
  await native.log_pk_qc(db,user=await db.get(M.User,world['uid']),kode=p['kode_batch'],kadar_air=p['kadar_air'],broken=p['broken'],penyusutan_persen=p['penyusutan'],butir_kuning=p['butir_kuning'],gabah=p['gabah'],merang=p['merang'],catatan_lab=p['catatan_lab'],commit=False);expected=await facts(db);await db.rollback()
 r=await post(world,p);assert r.status_code==200,r.text
 async with pg() as db:
  assert await facts(db)==expected
  v=await db.scalar(select(M.PkPurchaseVerification));assert v.catatan_lab=='Histori tetap' and v.status_verifikasi=='lama' and v.keputusan=='terima' and v.harga_per_kg==5000
 assert await material(pg)==before

async def test_parallel_intent_and_distinct_rounds_original_response(pg,world):
 before=await material(pg);rs=await asyncio.gather(*(post(world) for _ in range(4)));assert all(r.status_code==200 for r in rs),[r.text for r in rs];assert all(r.json()==rs[0].json() for r in rs)
 assert await counts(pg)==[1,1,1]
 for change in [dict(kadar_air=14),dict(kode_batch='PKB-QC-OTHER')]:assert (await post(world,{**world['p'],**change})).status_code==409
 c=await _client(pg,'admin');c.headers['X-CSRF-Token']=cap_formulir(c)
 try:assert (await c.post(URL,json=world['p'])).status_code==409
 finally:await c.aclose()
 assert (await post(world,{**world['p'],'kunci_kiriman':'new-legitimate-round'})).status_code==200
 assert (await post(world)).json()==rs[0].json() and await counts(pg)==[2,2,2] and await material(pg)==before
 async with pg() as db:
  assert await db.scalar(text("SELECT count(*) FROM activity_logs a JOIN pk_purchase_qc_logs q ON q.id=a.record_id WHERE a.table_name='pk_purchase_qc_logs' AND a.changed_by=q.input_by"))==2

@pytest.mark.parametrize('bad,expected',[('zero',422),('negative',422),('over',422),('nan',422),('missing',400),('unknown',400),('note',400),('key',400),('cancelled',400),('unknown_batch',400)])
async def test_invalid_no_domain_audit_receipt_or_stock_effect(pg,world,bad,expected):
 p=dict(world['p'])
 if bad=='zero':p['broken']=0
 if bad=='negative':p['kadar_air']=-.01
 if bad=='over':p['penyusutan']=100.01
 if bad=='nan':p['kadar_air']='nan'
 if bad=='missing':p['gabah']=''
 if bad=='unknown':p['merang']='palsu'
 if bad=='note':p['catatan_lab']='a'*256
 if bad=='key':p['kunci_kiriman']='x'*65
 if bad=='unknown_batch':p['kode_batch']='tidak-ada'
 if bad=='cancelled':
  async with pg() as db:await db.execute(text("UPDATE pk_purchase_batches SET dibatalkan_pada=now() WHERE kode_batch=:k"),dict(k=p['kode_batch']));await db.commit()
 before=await material(pg);r=await post(world,p);assert r.status_code==expected,r.text
 assert await counts(pg)==[0,0,0] and await material(pg)==before

@pytest.mark.parametrize('role,view,allowed',[('admin',None,True),('superadmin',None,True),('operator',None,False),('admin','operator:g2',False)])
async def test_effective_roles_match_existing_financial_gate(pg,world,role,view,allowed):
 c=await _client(pg,'admin' if role=='superadmin' else role,'Gudang 2')
 if role=='superadmin':
  async with pg() as db:u=await db.scalar(select(M.User).order_by(M.User.id.desc()));u.role='superadmin';await db.commit()
 if view:
  from app.web.lihat_sebagai import NAMA_KUKI
  c.cookies.set(NAMA_KUKI,view)
 c.headers['X-CSRF-Token']=cap_formulir(c)
 try:r=await c.post(URL,json=world['p']);assert r.status_code==(200 if allowed else 403),r.text
 finally:await c.aclose()
 assert await counts(pg)==([1,1,1] if allowed else [0,0,0])

@pytest.mark.parametrize('mode',['before','after','invalid_response'])
async def test_uncertain_rpc_no_second_writer_and_canonical_status(pg,world,monkeypatch,mode):
 real=shared._KLIEN.post
 async def interrupted(*args,**kw):
  if args[0].endswith('/simpan'):
   if mode=='before':raise httpx.ReadError('Synthetic lost before commit')
   r=await real(*args,**kw);assert r.status_code==200
   if mode=='after':raise httpx.ReadError('Synthetic lost after commit')
   return httpx.Response(200,json={'kode':'bad'})
  return await real(*args,**kw)
 async def forbidden(*a,**kw):raise AssertionError('No Native fallback after RPC')
 with monkeypatch.context() as m:
  m.setattr(shared._KLIEN,'post',interrupted);m.setattr(native,'log_pk_qc',forbidden);r=await post(world);assert r.status_code==503,r.text
 st=await world['c'].post(STATUS,json=world['p']);assert st.status_code==200 and st.json()['state']==('absent' if mode=='before' else 'saved')
 if mode!='before':
  first=st.json();monkeypatch.setenv('PADIFLOW_QC_PK_LUAR_WRITE_RUST','0');assert (await world['c'].post(STATUS,json=world['p'])).json()==first
 assert (await post(world)).status_code==200 and await counts(pg)==[1,1,1]

async def test_pre_dispatch_native_fallback_then_rust_replay_legacy_no_key(pg,world,monkeypatch):
 with monkeypatch.context() as m:
  m.setenv('PADIFLOW_QC_PK_LUAR_WRITE_RUST','0');r=await post(world);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers
 assert (await post(world)).json()==r.json() and await counts(pg)==[1,1,1]
 p={k:v for k,v in world['p'].items() if k!='kunci_kiriman'};assert (await post(world,p)).status_code==200 and await counts(pg)==[2,2,1]

async def test_receipt_failure_atomic_rollback_snapshot_audit(pg,world):
 async with pg() as db:
  await db.execute(text("CREATE FUNCTION uji_pk_qc_fail() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Synthetic receipt failure'; END $$"));await db.execute(text('CREATE TRIGGER uji_pk_qc_fail BEFORE INSERT ON qc_pk_luar_kiriman FOR EACH ROW EXECUTE FUNCTION uji_pk_qc_fail()'));await db.commit()
 try:
  before=await material(pg);r=await post(world);assert r.status_code==503,r.text;assert await counts(pg)==[0,0,0] and await material(pg)==before
  async with pg() as db:assert await db.scalar(text('SELECT count(*) FROM pk_purchase_verifications'))==0
 finally:
  async with pg() as db:await db.execute(text('DROP TRIGGER uji_pk_qc_fail ON qc_pk_luar_kiriman'));await db.execute(text('DROP FUNCTION uji_pk_qc_fail()'));await db.commit()
 assert (await post(world)).status_code==200

async def test_fresh_auth_company_proof_csrf_source_and_capability(pg,world,monkeypatch):
 seen=[];real=shared._KLIEN.post
 async def capture(*a,**kw):seen.append((a,copy.deepcopy(kw)));return await real(*a,**kw)
 with monkeypatch.context() as m:m.setattr(shared._KLIEN,'post',capture);assert (await post(world)).status_code==200
 args,kw=seen[0];before=await counts(pg)
 assert (await shared._KLIEN.post(args[0],json=kw['json'])).status_code==403
 from hmu_identitas import ruang_data
 original=ruang_data.klaim_sesi
 with monkeypatch.context() as m:
  m.setattr(ruang_data,'klaim_sesi',lambda:{**original(),'company_id':999999});assert (await shared._KLIEN.post(args[0],json=kw['json'],headers=bridge._headers(kw['json']['payload'],world['uid'],False))).status_code==403
 assert (await world['c'].post(URL,json=world['p'],headers={'X-CSRF-Token':'invalid'})).status_code==403
 import base64
 payload=json.loads(base64.urlsafe_b64decode(kw['json']['payload']+'==='));payload['source']='0'*64;raw=shared._b64(json.dumps(payload,separators=(',',':')).encode())
 assert (await shared._KLIEN.post(args[0],json={'payload':raw},headers=bridge._headers(raw,world['uid'],False))).status_code==503
 async with pg() as db:await db.execute(text("UPDATE hmu_member_products SET aktif=false WHERE user_id=:u"),dict(u=world['uid']));await db.commit()
 assert (await shared._KLIEN.post(*args,**kw)).status_code==403 and await counts(pg)==before

async def test_saved_receipt_survives_cancelled_batch_and_feature_off(pg,world):
 r=await post(world);assert r.status_code==200
 async with pg() as db:
  await db.execute(text("UPDATE pk_purchase_batches SET dibatalkan_pada=now() WHERE kode_batch=:k"),dict(k=world['p']['kode_batch']));await db.execute(text("INSERT INTO setelan_pabrik(kunci,nilai) VALUES('fitur_mutu','0') ON CONFLICT(kunci) DO UPDATE SET nilai='0'"));await db.commit()
 st=await world['c'].post(STATUS,json=world['p']);assert st.status_code==200 and st.json()==dict(state='saved',hasil=r.json())
 assert await counts(pg)==[1,1,1]

async def test_schema_guard_and_readiness_isolated(pg,world):
 async with pg() as db:await db.execute(text('ALTER TABLE qc_pk_luar_kiriman RENAME TO uji_pk_receipt_hidden'));await db.commit()
 try:
  r=await shared._KLIEN.get('/api/jeda-kondisi/readiness',headers={'x-reader-instance':shared._INSTANCE});assert r.status_code==200 and r.json()['qc_pk_luar_write_v1'] is False and r.json()['qc_gabah_kering_write_v1'] is True
 finally:
  async with pg() as db:await db.execute(text('ALTER TABLE uji_pk_receipt_hidden RENAME TO qc_pk_luar_kiriman'));await db.commit()
 assert (await post(world)).status_code==200
 import subprocess,sys
 p=await asyncio.to_thread(subprocess.run,[sys.executable,'-m','alembic','downgrade','0137_qc_gabah_kiriman'],capture_output=True,text=True,timeout=30)
 assert p.returncode!=0 and 'Receipt QC sudah dipakai' in p.stderr
 async with pg() as db:assert await db.scalar(text('SELECT version_num FROM alembic_version'))=='0138_qc_pk_luar_kiriman'
 assert await counts(pg)==[1,1,1]

async def open_action(page):
 await page.goto(page.fixture_base+'/pekerjaan?asal=mutu',wait_until='networkidle')
 link=page.locator('a[href*="buka=qc_pk_luar"][href*="nilai=PKB-QC-UJI"]').first;await link.wait_for(state='attached',timeout=15000)
 if not await link.is_visible():await link.locator('xpath=ancestor::details[1]').locator(':scope > summary').click()
 await link.click();el=page.locator('#lembar[open] [data-name="kode_batch"]');await el.wait_for(state='attached')
 if await el.evaluate('(e)=>e.tagName')=='SELECT':await el.locator('option[value="PKB-QC-UJI"]').wait_for(state='attached');await el.select_option('PKB-QC-UJI')
 else:assert await el.input_value()=='PKB-QC-UJI'
async def fill(page):
 for field,value in [('kadar_air','13.45'),('broken','2.675'),('penyusutan','1.005'),('catatan_lab','Catatan <uji> & 😀')]:await page.locator('#f_'+field).fill(value)
 for field,value in [('butir_kuning','sedikit'),('gabah','bersih'),('merang','banyak')]:await page.locator('#f_'+field).select_option(value)
@pytest.mark.parametrize('width',[375,390,1280])
async def test_existing_menu_form_save_history_real_webkit(pg,world,width):
 before=await material(pg)
 async with browser(world['c'],width) as page:
  await open_action(page);await fill(page)
  assert await page.locator('#lembar [data-name]').count()==8
  assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
  await page.screenshot(path=str(Path(os.environ['BUKTI_QC_REACT'])/f'pk-qc-{width}-form.png'),full_page=True)
  async with page.expect_response(lambda r:URL in r.url and r.request.method=='POST') as response:await page.locator('#lembar #simpan').click()
  r=await response.value;assert r.status==200 and r.headers['x-padiflow-writer'].endswith('qc-pk-luar-write-v1')
  await page.wait_for_function("!document.querySelector('#lembar').open")
  response=await page.goto(page.fixture_base+'/riwayat-qc/pk-luar/PKB-QC-UJI',wait_until='networkidle');assert response.status==200
  await page.locator('.qc-history-round').first.wait_for(state='attached',timeout=15000)
  await page.locator('#qc-tab-putaran').click()
  assert await page.locator('.qc-history-round').count()==1 and 'Catatan <uji> & 😀' in await page.locator('body').inner_text()
  assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
  await page.screenshot(path=str(Path(os.environ['BUKTI_QC_REACT'])/f'pk-qc-{width}-history.png'),full_page=True)
 assert await counts(pg)==[1,1,1] and await material(pg)==before

@pytest.mark.parametrize('mode',['before','after_flag_off','422'])
async def test_webkit_uncertainty_recovery_same_intent_and_editable_draft(pg,world,monkeypatch,mode):
 seen=[];real=shared._KLIEN.post;first=True
 async def interrupted(*args,**kw):
  nonlocal first
  if args[0]=='/api/v1/qc-pk-luar/simpan' and first:
   first=False
   if mode=='after_flag_off':r=await real(*args,**kw);assert r.status_code==200
   if mode!='422':raise httpx.ReadError('Synthetic lost reply')
  return await real(*args,**kw)
 monkeypatch.setattr(shared._KLIEN,'post',interrupted)
 async with browser(world['c'],390) as page:
  await open_action(page);await fill(page)
  if mode=='422':await page.locator('#f_kadar_air').fill('0')
  await page.locator('#lembar #simpan').click();await page.locator('#lembar .formulir-gagal').wait_for(timeout=10000)
  if mode=='422':
   assert not await page.locator('#lembar .grup').first.evaluate('(e)=>e.inert');assert await page.locator('#f_catatan_lab').input_value()=='Catatan <uji> & 😀';await page.locator('#f_kadar_air').fill('13.45')
  else:
   assert 'Simpan belum terkonfirmasi' in await page.locator('#lembar .formulir-gagal').inner_text();assert await page.locator('#lembar .grup').first.evaluate('(e)=>e.inert')
   if mode=='after_flag_off':monkeypatch.setenv('PADIFLOW_QC_PK_LUAR_WRITE_RUST','0')
  await page.locator('#lembar #simpan').click();await page.wait_for_function("!document.querySelector('#lembar').open")
 assert await counts(pg)==[1,1,1]

async def test_only_new_flag_lifecycle_resets_and_old_capability_fallback(pg,world,monkeypatch):
 await shared.tutup()
 for flag in ['PADIFLOW_JEDA_KONDISI_RUST','PADIFLOW_JEDA_KONDISI_SOSOH_RUST','PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST','PADIFLOW_JEDA_HENTIKAN_GILING_RUST','PADIFLOW_JEDA_LANJUTKAN_GILING_RUST','PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST','PADIFLOW_JEDA_LANJUTKAN_SOSOH_RUST','PADIFLOW_JEDA_HENTIKAN_PENGERINGAN_RUST','PADIFLOW_JEDA_LANJUTKAN_PENGERINGAN_RUST','PADIFLOW_QC_SOSOH_HASIL_RUST','PADIFLOW_QC_SOSOH_SAMPEL_RUST','PADIFLOW_QC_SOSOH_BATAL_RUST','PADIFLOW_QC_GABAH_KERING_WRITE_RUST']:monkeypatch.setenv(flag,'0')
 await shared.mulai();assert shared.siap_qc_pk_luar() and not shared.siap_qc_gabah_kering()
 async def forbidden(*a,**kw):raise AssertionError('No RPC when old binary lacks capability')
 with monkeypatch.context() as m:
  m.setattr(shared,'_QC_PK_LUAR_CAPABILITY',False);m.setattr(bridge,'_rpc',forbidden);r=await post(world);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers
 assert (await post(world)).json()==r.json() and await counts(pg)==[1,1,1]
 await shared.tutup();assert not shared.siap_qc_pk_luar() and shared._QC_PK_LUAR_CAPABILITY is False

async def test_legacy_message_and_default_commit_remain_identical(pg,world):
 p={k:v for k,v in world['p'].items() if k!='kunci_kiriman'};old=await post(world,p);assert old.status_code==200 and 'x-padiflow-writer' not in old.headers
 new=await post(world);assert new.status_code==200 and new.json()['pesan']==old.json()['pesan'].replace('putaran 1','putaran 2') and await counts(pg)==[2,2,1]

async def test_snapshot_same_effective_fields_no_extra_timestamp_and_server_clock(pg,world):
 p={**world['p'],'kadar_air':50.0,'broken':50.0,'penyusutan':50.0}
 start=now_local();assert (await post(world,p)).status_code==200;end=now_local()
 async with pg() as db:
  q=await db.scalar(select(M.PkPurchaseQcLog));assert start<=q.waktu<=end
  old=await db.scalar(select(M.PkPurchaseVerification.updated_at))
 assert (await post(world,{**p,'kunci_kiriman':'another-qc-round'})).status_code==200
 async with pg() as db:assert await db.scalar(select(M.PkPurchaseVerification.updated_at))==old
 assert await counts(pg)==[2,2,2]

async def test_native_undo_does_not_allow_old_intent_to_recreate_row(pg,world):
 first=await post(world);assert first.status_code==200
 from app.services.undo import _undo_pk_qc
 async with pg() as db:
  qid=await db.scalar(select(M.PkPurchaseQcLog.id));await _undo_pk_qc(db,qid);await db.commit()
 before=await counts(pg);assert (await post(world)).json()==first.json() and await counts(pg)==before and before==[0,1,1]

async def test_webkit_operator_read_only_and_no_admin_save(pg,world):
 assert (await post(world)).status_code==200
 c=await _client(pg,'operator','Gudang 2');c.headers['X-CSRF-Token']=cap_formulir(c)
 try:
  async with browser(c,390) as page:
   await page.goto(page.fixture_base+'/pekerjaan?asal=mutu',wait_until='networkidle')
   assert await page.locator('a[href*="buka=qc_pk_luar"]').count()==0
   r=await page.goto(page.fixture_base+'/riwayat-qc/pk-luar/PKB-QC-UJI?kembali_qc=%2Friwayat-qc%2Fpk-luar&daftar_batas=20',wait_until='networkidle');assert r.status==200
   await page.locator('.qc-history-round').first.wait_for(state='attached',timeout=15000)
   assert await page.locator('.qc-history-round').count()==1
  assert (await c.post(URL,json=world['p'])).status_code==403 and await counts(pg)==[1,1,1]
 finally:await c.aclose()

async def test_status_rejects_wrong_canonical_result_without_writing(pg,world,monkeypatch):
 async def malformed(*a,**kw):return httpx.Response(200,json=dict(state='saved',hasil=dict(kode='OTHER',jumlah=1,angka=bridge.command(type('Req',(),world['p'])())['angka'],kualitatif=['sedikit','bersih','banyak'])))
 with monkeypatch.context() as m:
  m.setattr(shared._KLIEN,'post',malformed);r=await world['c'].post(STATUS,json=world['p']);assert r.status_code==503
 assert await counts(pg)==[0,0,0]
