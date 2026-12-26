"""Read-only QC detail migration: exact Native projection and real Rust/PG/UI."""
import ast,copy,hashlib,hmac,json,os,time
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from pathlib import Path
import httpx,pytest,pytest_asyncio
from sqlalchemy import select,text
from starlette.requests import Request
from app import models as M
from app.services import qc_sosoh as native
from app.web import pelanggan_rust as reader,qc_sosoh_detail_rust as bridge
from tests.pg import qc_sosoh_detail_native as oracle
from tests.pg.test_form_selesai_penyosohan import proses,gudang2
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.jeda_writer_browser import browser
pytestmark=pytest.mark.asyncio
FIXED=datetime(2026,12,19,12,tzinfo=timezone.utc)

def normalized(value):
 if hasattr(value,'__table__'):return (type(value).__name__,{c.name:normalized(getattr(value,c.name)) for c in value.__table__.columns})
 if isinstance(value,dict):return {k:normalized(v) for k,v in value.items()}
 if isinstance(value,(list,tuple)):return [normalized(v) for v in value]
 return value
async def facts(pg):
 async with pg() as db:return {t:(await db.execute(text(f'SELECT to_jsonb(t) FROM {t} t ORDER BY id'))).scalars().all() for t in ('polishing_process','polishing_silo_usage','polishing_output_logs','sampel_qc_sosoh','jeda_proses','jeda_catatan','activity_logs','peristiwa','finished_goods_stock','byproduct_stock')}
async def request_for(client):
 from app.web import security
 r=Request({'type':'http','method':'GET','path':'/','headers':[(b'cookie','; '.join(c.name+'='+c.value for c in client.cookies.jar).encode())]})
 r.state.akun=await security.akun_opsional(r);assert r.state.akun is not None;return r
async def params(w,**changes):return dict(id=w['pid'],kode=w['kode'],all=True,warehouses=[],source=bridge.SOURCE,**changes)
def headers(p,claims,actor,**changes):
 raw=bridge.b64(json.dumps(p,separators=(',',':')).encode());path='/qc-sosoh/detail?baca='+hashlib.sha256(raw.encode()).hexdigest();proof={**claims,'actor':actor,'exp':int(time.time())+2,'path':path,'ability':'qc-sosoh-detail:baca','contract':1,**changes};enc=bridge.b64(json.dumps(proof,separators=(',',':')).encode());return {'x-reader-params':raw,'x-reader-proof':enc,'x-reader-signature':bridge.b64(hmac.new(reader._KUNCI,enc.encode(),hashlib.sha256).digest())}
@pytest_asyncio.fixture
async def world(pg,proses,monkeypatch):
 monkeypatch.setattr(native,'now_local',lambda:FIXED);monkeypatch.setattr(oracle,'now_local',lambda:FIXED)
 async with pg() as db:
  p=await db.get(M.PolishingProcess,proses['pid']);p.waktu_mulai=FIXED-timedelta(days=2);await db.commit()
 c=await _client(pg,'admin','Gudang 2');monkeypatch.setenv('PADIFLOW_RUST_QC_DETAIL','1');await reader.mulai();assert reader._KLIEN is not None,'Real reader must be ready'
 try:
  request=await request_for(c);yield dict(c=c,pid=proses['pid'],kode=proses['kode'],uid=request.state.akun.user.id,request=request,initial=proses)
 finally:await reader.tutup();await c.aclose()
async def seed(pg,w,state='mixed'):
 async with pg() as db:
  p=await db.get(M.PolishingProcess,w['pid']);t=p.waktu_mulai
  db.add(M.RiceQualityStandard(kode='spek_qc_historis',nama='Beras <histori> & khusus',urutan=99,aktif=False))
  from app.services.jenis_hasil_samping import AWALAN
  # Catalog side effects remain request-local and reflect the actual stored entry.
  db.add(M.SetelanPabrik(kunci=AWALAN+'uji_detail',nilai=json.dumps(dict(kode='uji_detail',nama='Samping <uji>',aktif=False,urutan=77))))
  for i,kind in enumerate(['medium','medium','spek_qc_historis','premium','beras_b','medium']):
   q=M.SampelQcSosoh(polishing_process_id=p.id,jenis=kind,waktu_sampel=t+timedelta(minutes=i*8),pengambil_id=w['uid'],dicatat_pada=t+timedelta(minutes=i*8),kunci_kiriman='fixture-detail-'+str(i))
   if i in (0,2,4):q.hasil_pada=t+timedelta(hours=2);q.pemeriksa_id=w['uid'];q.kadar_air=Decimal('13.45');q.md=Decimal('123.46');q.transparant=Decimal('1.01');q.catatan_lab='Lab <uji> & historis'
   if i in (1,4):q.dibatalkan_pada=t+timedelta(hours=3);q.dibatalkan_oleh_id=w['uid'];q.alasan_batal='Identitas lama tetap'
   db.add(q)
  if state!='no_output':
   for minutes,kind,kg in [(5,'medium','0.01'),(20,'medium','100.01'),(25,'spek_qc_historis','30.03'),(30,'medium','-0.02'),(40,'premium','50.01'),(80,'medium','0.01')]:
    db.add(M.PolishingOutputLog(polishing_process_id=p.id,jenis=kind,berat_kg=Decimal(kg),cara_input='tambahan',waktu_update=t+timedelta(minutes=minutes),input_by=w['uid']))
  for start,end,cancelled in [(3,7,False),(6,10,False),(15,19,True),(45,None,False)]:
   db.add(M.JedaProses(jenis='penyosohan',polishing_process_id=p.id,mulai=t+timedelta(minutes=start),selesai=t+timedelta(minutes=end) if end else None,sebab='Listrik padam',dicatat_oleh=w['uid'],dibatalkan_pada=t+timedelta(hours=4) if cancelled else None))
  if state=='closed':p.status='selesai';p.waktu_selesai=t+timedelta(hours=2)
  await db.commit()

async def test_exact_estimator_and_writers_unchanged():
 r=Path(__file__).parents[2];expected=json.loads((Path(__file__).with_name('qc_sosoh_detail_native_ast.json')).read_text());tree=ast.parse((r/'app/services/qc_sosoh.py').read_text());actual={n.name:hashlib.sha256(ast.dump(n,include_attributes=False).encode()).hexdigest() for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in expected};assert actual==expected;assert bridge.source_ok()

@pytest.mark.parametrize('state',['mixed','closed','no_output'])
async def test_real_reader_exact_native_projection_all_history_and_read_only(pg,world,state):
 await seed(pg,world,state);before=await facts(pg)
 async with pg() as db:
  proc=await db.get(M.PolishingProcess,world['pid']);expected=await oracle.data_proses(db,proc);extracted=await native.data_proses(db,proc);assert normalized(extracted)==normalized(expected)
  actual=await bridge.baca(world['request'],proc);assert actual is not None,'No silent Native fallback';assert normalized(actual)==normalized(expected)
  assert len(actual['sampel'])==6 and sum(q['q'].dibatalkan_pada is not None for q in actual['sampel'])==2 and actual['menunggu']==2
 from hmu_identitas.ruang_data import klaim_sesi
 response=await reader._KLIEN.get('/api/v1/qc-sosoh-detail',headers=headers(await params(world),klaim_sesi(),world['uid']));assert response.status_code==200,response.text;data=response.json();assert data['read_only'] is True and data['isolation']=='repeatable read' and len(data['samples'])==6 and len(data['pauses'])==3
 assert await facts(pg)==before

async def test_empty_history_and_invalid_parent_keep_native_404(pg,world):
 before=await facts(pg)
 async with pg() as db:
  proc=await db.get(M.PolishingProcess,world['pid']);actual=await bridge.baca(world['request'],proc);assert actual is not None and not actual['sampel'];assert normalized(actual)==normalized(await oracle.data_proses(db,proc))
 assert (await world['c'].get('/riwayat-qc/beras-hasil-sosoh/'+world['kode'])).status_code==404
 assert (await world['c'].get('/riwayat-qc/beras-hasil-sosoh/POL-NONE')).status_code==404
 assert await facts(pg)==before

@pytest.mark.parametrize('failure',['disabled','source','offline','old_reader','timeout','bad_dto','too_large'])
async def test_failure_falls_back_to_complete_native_without_write(pg,world,monkeypatch,failure):
 await seed(pg,world);before=await facts(pg);url='/riwayat-qc/beras-hasil-sosoh/'+world['kode'];original_get=reader._KLIEN.get
 async def fake(*a,**k):
  if a[0]!='/api/v1/qc-sosoh-detail':return await original_get(*a,**k)
  if failure=='timeout':raise httpx.ReadTimeout('Synthetic timeout')
  return httpx.Response(404 if failure=='old_reader' else 200,json={} if failure=='bad_dto' else None,content=b' '*(16*1024*1024+1) if failure=='too_large' else None)
 with monkeypatch.context() as m:
  if failure=='disabled':m.setenv('PADIFLOW_RUST_QC_DETAIL','0')
  elif failure=='source':m.setattr(bridge,'source_ok',lambda:False)
  elif failure=='offline':m.setattr(reader,'_PROSES',None)
  else:m.setattr(reader._KLIEN,'get',fake)
  r=await world['c'].get(url);assert r.status_code==200,r.text[:1000];assert r.headers['x-padiflow-qc-detail-reader']=='native';assert '6 sampel' in r.text and '123,46' in r.text and 'Identitas lama tetap' in r.text
 assert await facts(pg)==before

@pytest.mark.parametrize('role,warehouse,allowed',[('admin','Gudang 2',True),('operator','Gudang 2',True),('operator','Gudang 1',False),('revoked','Gudang 2',False)])
async def test_same_native_permissions_scope_no_client_tenant_override(pg,world,monkeypatch,role,warehouse,allowed):
 await seed(pg,world);c=await _client(pg,'admin' if role=='revoked' else role,warehouse);url='/riwayat-qc/beras-hasil-sosoh/'+world['kode'];before=await facts(pg)
 try:
  if role=='revoked':
   async with pg() as db:
    account=await db.scalar(select(M.ProduksiAkun).order_by(M.ProduksiAkun.id.desc()));await db.execute(text("UPDATE hmu_member_products SET aktif=false WHERE user_id=:u AND produk='padiflow'"),{'u':account.user_id});await db.commit()
  r=await c.get(url,headers={'X-HMU-Company':'999'});assert r.status_code==(200 if allowed else 403),r.text[:1000]
  if allowed:assert r.headers['x-padiflow-qc-detail-reader']=='laravel-rust'
  with monkeypatch.context() as m:m.setenv('PADIFLOW_RUST_QC_DETAIL','0');old=await c.get(url)
  assert old.status_code==r.status_code
  if allowed:
   from bs4 import BeautifulSoup
   assert str(BeautifulSoup(r.text,'html.parser').select_one('main[data-rqd-beras]'))==str(BeautifulSoup(old.text,'html.parser').select_one('main[data-rqd-beras]'))
 finally:await c.aclose()
 assert await facts(pg)==before

@pytest.mark.parametrize('bad',['company','space','expired','ability','signature','source','scope','parent'])
async def test_signed_endpoint_denies_cross_scope_and_untrusted_input(pg,world,bad):
 await seed(pg,world);before=await facts(pg)
 from hmu_identitas.ruang_data import klaim_sesi
 p=await params(world);claims=klaim_sesi();changes={}
 if bad=='company':claims={**claims,'company_id':999999}
 if bad=='space':claims={**claims,'ruang_id':'00000000-0000-4000-8000-000000000999'}
 if bad=='expired':changes['exp']=int(time.time())-1
 if bad=='ability':changes['ability']='pelanggan-kledo:baca'
 if bad=='source':p['source']='wrong'
 if bad=='scope':p.update(all=False,warehouses=[])
 if bad=='parent':p['kode']='POL-WRONG'
 h=headers(p,claims,world['uid'],**changes)
 if bad=='signature':h['x-reader-signature']='invalid'
 r=await reader._KLIEN.get('/api/v1/qc-sosoh-detail',headers=h);assert r.status_code==(404 if bad in ('scope','parent') else 403),r.text;assert await facts(pg)==before

@pytest.mark.parametrize('width',[390,1280])
async def test_operator_entry_history_detail_tabs_back_refresh_real_webkit(pg,world,width):
 from playwright.async_api import expect
 await seed(pg,world);before=await facts(pg);url='/riwayat-qc/beras-hasil-sosoh';out=Path(os.environ['BUKTI_QC_DETAIL']);out.mkdir(parents=True,exist_ok=True)
 async with browser(world['c'],width) as page:
  responses=[];page.on('response',lambda r:responses.append((r.url,r.status,r.headers.get('x-padiflow-qc-detail-reader'))))
  page.set_default_timeout(10000)
  async with page.expect_response(lambda r:'/api/halaman-bertahap/pekerjaan' in r.url,timeout=10000) as loaded:
   entry=await page.goto(page.fixture_base+'/pekerjaan?tab=tindakan&jenis=qc')
  raw=await loaded.value;assert raw.status==200,(raw.status,await raw.text());(out/f'entry-api-{width}.json').write_text(await raw.text())
  await page.wait_for_function("document.querySelector('[data-shell-status]')?.textContent!=='Memuat data…'")
  (out/f'entry-{width}.html').write_text(await page.content());assert entry.status==200;card=page.locator('details.antrian-item').filter(has=page.locator('a[href$="#qc-sosoh"]')).first;await card.locator('summary').click();await card.get_by_role('link',name='Buka QC penyosohan',exact=True).click();await page.locator('[data-sosoh-ringkas]').wait_for();assert await page.locator('[data-qc-sosoh]').count()==1
  await page.goto(page.fixture_base+url);await page.locator('[data-dl-row]').first.wait_for();await page.get_by_role('link',name=world['kode'],exact=True).first.click();main=page.locator('main[data-rqd-beras]');await expect(main).to_contain_text('6 sampel');await expect(page.locator('#qc-tab-sampel')).to_be_visible();await page.locator('#qc-tab-sampel').click();await expect(main).to_contain_text('123,46');await expect(main).to_contain_text('Identitas lama tetap');await page.screenshot(path=str(out/f'detail-{width}.png'),full_page=True)
  await page.locator('#qc-tab-sesi').click();await expect(main).to_contain_text('Sesi');await page.locator('#qc-tab-asal').click();await expect(page.locator('#qc-panel-asal').get_by_role('link',name='Lihat proses '+world['kode'])).to_be_visible();await page.reload();await expect(main).to_contain_text('6 sampel');assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
  await page.get_by_role('link',name='← Kembali ke daftar Riwayat QC beras',exact=True).click();await page.locator('[data-dl-row]').first.wait_for();assert any('/riwayat-qc/beras-hasil-sosoh/'+world['kode'] in u and s==200 and mode=='laravel-rust' for u,s,mode in responses)
 assert await facts(pg)==before

async def test_complete_snapshot_does_not_mix_concurrent_lab_update(pg,world):
 import asyncio
 await seed(pg,world)
 from hmu_identitas.ruang_data import klaim_sesi
 async with pg() as db:
  parent=await db.get(M.PolishingProcess,world['pid']);expected=normalized(await oracle.data_proses(db,parent))
 h=headers(await params(world),klaim_sesi(),world['uid'])
 # An owned fixture lock pauses the second group query after the snapshot exists.
 async with pg() as lock:
  await lock.execute(text('LOCK TABLE rice_quality_standards IN ACCESS EXCLUSIVE MODE'))
  task=asyncio.create_task(reader._KLIEN.get('/api/v1/qc-sosoh-detail',headers=h))
  try:
   blocked=False
   for _ in range(100):
    async with pg() as observer:blocked=bool(await observer.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE wait_event_type='Lock' AND query LIKE 'SELECT to_jsonb(r)%')")))
    if blocked:break
    await asyncio.sleep(.01)
   assert blocked,'Test must observe the actual reader snapshot barrier'
   async with pg() as update:
    q=await update.scalar(select(M.SampelQcSosoh).where(M.SampelQcSosoh.hasil_pada.is_(None),M.SampelQcSosoh.dibatalkan_pada.is_(None)).order_by(M.SampelQcSosoh.id));q.hasil_pada=FIXED;q.pemeriksa_id=world['uid'];q.kadar_air=Decimal('15.55');await update.commit()
  finally:await lock.rollback()
  response=await task
 assert response.status_code==200,response.text
 actual=bridge.decode(response.json(),parent);assert normalized(actual)==expected
 async with pg() as db:assert normalized(await oracle.data_proses(db,parent))!=expected

async def test_strict_decoder_rejects_partial_foreign_or_reordered_data(pg,world):
 await seed(pg,world)
 from hmu_identitas.ruang_data import klaim_sesi
 r=await reader._KLIEN.get('/api/v1/qc-sosoh-detail',headers=headers(await params(world),klaim_sesi(),world['uid']));assert r.status_code==200
 async with pg() as db:parent=await db.get(M.PolishingProcess,world['pid'])
 data=r.json()
 for change in ('active','waiting','foreign','duplicate','order','numeric','source','name','isolation'):
  bad=copy.deepcopy(data)
  if change=='active':bad['active_ids']=[]
  elif change=='waiting':bad['waiting']+=1
  elif change=='foreign':bad['samples'][0]['polishing_process_id']+=999
  elif change=='duplicate':bad['samples'].append(bad['samples'][0])
  elif change=='order':bad['samples'].reverse()
  elif change=='numeric':bad['samples'][0]['kadar_air']=13.45
  elif change=='source':bad['source']='wrong'
  elif change=='name':bad['names'].append([999999,'Unrelated actor'])
  else:bad['isolation']='read committed'
  with pytest.raises((ValueError,TypeError)):bridge.decode(bad,parent)

async def test_no_javascript_existing_fallback_html_has_all_samples_and_links(pg,world):
 await seed(pg,world);before=await facts(pg)
 async with browser(world['c'],390) as holder:
  ctx=await holder.context.browser.new_context(viewport={'width':390,'height':1000},java_script_enabled=False)
  try:
   await ctx.add_cookies([dict(name=c.name,value=c.value,url=holder.fixture_base) for c in world['c'].cookies.jar])
   page=await ctx.new_page();response=await page.goto(holder.fixture_base+'/riwayat-qc/beras-hasil-sosoh/'+world['kode']);assert response.status==200 and response.headers['x-padiflow-qc-detail-reader']=='laravel-rust'
   assert await page.locator('main[data-rqd-beras]').inner_text() and await page.get_by_role('link',name='Lihat proses '+world['kode']).count()>=1
   assert '123,46' in await page.locator('main[data-rqd-beras]').inner_text() and 'Identitas lama tetap' in await page.locator('main[data-rqd-beras]').inner_text()
  finally:await ctx.close()
 assert await facts(pg)==before

async def test_full_web_four_workers_read_pool_flag_rollback_shutdown(pg,world,monkeypatch):
 import asyncio,socket,subprocess,sys,psutil
 await seed(pg,world);before=await facts(pg);await reader.tutup()
 with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
 out=Path(os.environ['BUKTI_QC_DETAIL']).parent;out.mkdir(parents=True,exist_ok=True);logpath=out/'reader-four-workers.log'
 env={**os.environ,'PERAN_PROSES':'web','PADIFLOW_RUST_QC_DETAIL':'1'}
 with logpath.open('wb') as log:
  observed={'synthetic_only':True,'phase':'spawn','events':[]};observe_path=out/'four-worker-phase.json'
  def observe(phase,**data):
   observed['phase']=phase;observed['events'].append(dict(phase=phase,**data));observe_path.write_text(json.dumps(observed,indent=2)+'\n')
  observe('spawn')
  process=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port),'--workers','4','--log-level','warning'],env=env,stdout=log,stderr=log);tracked=[]
  try:
   async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}',timeout=10,trust_env=False) as c:
    c.cookies.update({x.name:x.value for x in world['c'].cookies.jar});ready=False
    for _ in range(300):
     assert process.poll() is None,'Web stopped during startup'
     async with pg() as db:n=await db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-pelanggan-laravel-rust'"))
     if n==4:ready=True;break
     await asyncio.sleep(.1)
    observe('reader_pool_barrier',ready=ready,connections=n);assert ready,n;tracked=psutil.Process(process.pid).children(recursive=True);rust=[p for p in tracked if p.is_running() and 'padiflow-pelanggan-reader' in p.cmdline()[0]];assert len(rust)==4
    observe('health_start');health_start=time.monotonic()
    try:health=await c.get('/health')
    except httpx.HTTPError as e:observe('health_failed',category=type(e).__name__,seconds=round(time.monotonic()-health_start,3));raise
    observe('health_done',status=health.status_code,seconds=round(time.monotonic()-health_start,3));assert health.status_code==200
    url='/riwayat-qc/beras-hasil-sosoh/'+world['kode'];cpu_before={p.pid:sum(p.cpu_times()[:2]) for p in rust};wall_start=time.monotonic();observe('parallel_reads_start')
    responses=await asyncio.gather(*(c.get(url) for _ in range(8)),return_exceptions=True)
    observe('parallel_reads_done',seconds=round(time.monotonic()-wall_start,3),responses=[dict(status=x.status_code,mode=x.headers.get('x-padiflow-qc-detail-reader')) if isinstance(x,httpx.Response) else dict(category=type(x).__name__) for x in responses])
    assert all(isinstance(x,httpx.Response) for x in responses),'Read request failure; see safe phase receipt'
    assert all(r.status_code==200 and r.headers.get('x-padiflow-qc-detail-reader')=='laravel-rust' for r in responses),[(r.status_code,r.headers.get('x-padiflow-qc-detail-reader')) for r in responses]
    (out/'reader-four-worker-resources.json').write_text(json.dumps(dict(workers=4,readers=len(rust),rss_bytes=[p.memory_info().rss for p in rust],read_requests=8,wall_seconds=round(time.monotonic()-wall_start,4),reader_cpu_seconds=[round(sum(p.cpu_times()[:2])-cpu_before[p.pid],4) for p in rust],pool_max_per_reader=2,synthetic_only=True,representative_performance_claim=False),indent=2)+'\n')
  finally:
   observe('shutdown_start');process.terminate()
   try:await asyncio.to_thread(process.wait,15)
   except subprocess.TimeoutExpired:
    for child in tracked:
     if child.is_running():child.kill()
    process.kill();await asyncio.to_thread(process.wait,5);raise AssertionError('Graceful shutdown failed')
 observe('shutdown_done',exit=process.returncode)
 await asyncio.sleep(.2)
 async with pg() as db:assert await db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-pelanggan-laravel-rust'"))==0
 assert not any(p.is_running() and p.status()!=psutil.STATUS_ZOMBIE for p in tracked)
 observe('flag_rollback_start');await reader.mulai();assert reader._KLIEN is not None
 with monkeypatch.context() as m:
  m.setenv('PADIFLOW_RUST_QC_DETAIL','0');response=await world['c'].get('/riwayat-qc/beras-hasil-sosoh/'+world['kode']);assert response.status_code==200 and response.headers['x-padiflow-qc-detail-reader']=='native'
  observe('flag_rollback_done',status=response.status_code,mode=response.headers['x-padiflow-qc-detail-reader'])
 assert await facts(pg)==before
 observe('complete')

async def test_entry_fixture_native_work_queue_has_canonical_qc_link(pg,world):
 await seed(pg,world);r=await world['c'].get('/api/halaman-bertahap/pekerjaan?tab=tindakan&jenis=qc');assert r.status_code==200,r.text[:1000]
 doc=r.json();out=Path(os.environ['BUKTI_QC_DETAIL']);out.mkdir(parents=True,exist_ok=True);(out/'entry-native.html').write_text(doc['html'])
 assert 'Buka QC penyosohan' in doc['html']

@pytest.mark.parametrize('kind,label',[('ks','KS'),('kl','KL'),(None,None)])
async def test_process_trace_keeps_historical_supplier_classification_and_weights(pg,world,kind,label):
 from app.services import koreksi_bahan_berjalan as source
 async with pg() as db:
  for b in await db.scalars(select(M.PkPurchaseBatch)):b.jenis_pk=kind
  for supplier in await db.scalars(select(M.Supplier)):supplier.nama_supplier='Pemasok <historis> & Co';supplier.deleted_at=FIXED
  await db.commit()
 await seed(pg,world);before=await facts(pg)
 async with pg() as db:
  context=await source.konteks(db,jenis='sosoh',kode=world['kode'],user=world['request'].state.akun.user)
  assert context['entries'] and all(e['asal_tampil']==dict(pemasok='Pemasok <historis> & Co',jenis_pk=label) for e in context['entries'])
 url='/proses-aktif/sosoh/'+world['kode'];r=await world['c'].get(url);assert r.status_code==200 and r.headers['x-padiflow-qc-detail-reader']=='laravel-rust'
 response=await world['c'].get('/api/actions/koreksi-bahan/sosoh/'+world['kode']);assert response.status_code==200;assert all(e['asal_tampil']==dict(pemasok='Pemasok <historis> & Co',jenis_pk=label) for e in response.json()['entries'])
 if label:
  from playwright.async_api import expect
  width=390 if kind=='ks' else 1280
  async with browser(world['c'],width) as page:
   page.set_default_timeout(10000);await page.goto(page.fixture_base+url);await page.locator('[data-sr-tab="bahan"]').click();sources=page.locator('[data-sr-source-details]').first;await sources.locator('summary').first.click();entry=page.locator('[data-kb-entry]').first;await expect(entry).to_contain_text('Pemasok: Pemasok <historis> & Co');await expect(entry).to_contain_text('PK · '+label);assert await entry.locator('script,img').count()==0
   out=Path(os.environ['BUKTI_QC_DETAIL']);out.mkdir(parents=True,exist_ok=True);await entry.screenshot(path=str(out/f'historical-source-{kind}-{width}.png'))
 assert await facts(pg)==before

async def test_existing_list_filter_pagination_returns_same_then_detail_reader(pg,world,monkeypatch):
 from bs4 import BeautifulSoup
 async with pg() as db:
  for i in range(21):
   p=M.PolishingProcess(kode_proses=f'POL-QC-HIST-{i:03}',waktu_mulai=FIXED-timedelta(days=1800),status='selesai',waktu_selesai=FIXED-timedelta(days=1799),created_by=world['uid']);db.add(p);await db.flush();db.add(M.SampelQcSosoh(polishing_process_id=p.id,jenis='medium',waktu_sampel=p.waktu_mulai+timedelta(minutes=i),dicatat_pada=p.waktu_mulai+timedelta(minutes=i),pengambil_id=world['uid']))
  await db.commit()
 before=await facts(pg)
 for page,search in [(1,''),(2,''),(3,''),(99,''),(1,'HIST-00'),(1,'%_\\')]:
  params=dict(batas=10,halaman=page,cari=search);r=await world['c'].get('/riwayat-qc/beras-hasil-sosoh',params=params);assert r.status_code==200 and r.headers['x-padiflow-qc-reader']=='laravel-rust'
  with monkeypatch.context() as m:m.setenv('PADIFLOW_RUST_QC','0');old=await world['c'].get('/riwayat-qc/beras-hasil-sosoh',params=params)
  assert old.status_code==200;assert str(BeautifulSoup(r.text,'html.parser').select_one('main[data-rqd-beras]'))==str(BeautifulSoup(old.text,'html.parser').select_one('main[data-rqd-beras]'))
 link=BeautifulSoup((await world['c'].get('/riwayat-qc/beras-hasil-sosoh?batas=10&halaman=3')).text,'html.parser').select_one('[data-dl-row] h2 a')['href'];r=await world['c'].get(link);assert r.status_code==200 and r.headers['x-padiflow-qc-detail-reader']=='laravel-rust';assert 'daftar_halaman=3' in link and 'halaman=3' in r.text
 assert await facts(pg)==before

async def test_extracted_projection_tail_matches_frozen_native_ast():
 import inspect
 def tail(function):
  body=ast.parse(inspect.getsource(function)).body[0].body
  index=next(i for i,n in enumerate(body) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='aktif' for t in n.targets))
  return [ast.dump(n,include_attributes=False) for n in body[index:]]
 assert tail(native.proyeksi_data)==tail(oracle.data_proses)

async def test_read_only_operator_shell_fetches_native_presentation_from_rust(pg,world):
 from playwright.async_api import expect
 await seed(pg,world);c=await _client(pg,'operator','Gudang 2');before=await facts(pg);url='/riwayat-qc/beras-hasil-sosoh/'+world['kode']
 try:
  async with browser(c,390) as page:
   page.set_default_timeout(10000)
   async with page.expect_response(lambda r:url in r.url and r.request.headers.get('x-pindah')=='1') as loaded:await page.goto(page.fixture_base+url)
   response=await loaded.value;assert response.status==200 and response.headers['x-padiflow-qc-detail-reader']=='laravel-rust';main=page.locator('main[data-rqd-beras]');await expect(main).to_contain_text('6 sampel');await page.locator('#qc-tab-sampel').click();await expect(main).to_contain_text('123,46');assert await main.locator('[data-qc-baru],[data-qc-editor],[data-qc-lengkapi]').count()==0
   await page.reload();await expect(main).to_contain_text('6 sampel');assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
   out=Path(os.environ['BUKTI_QC_DETAIL']);out.mkdir(parents=True,exist_ok=True);await page.screenshot(path=str(out/'operator-shell-390.png'),full_page=True)
 finally:await c.aclose()
 assert await facts(pg)==before

async def test_long_history_is_complete_not_a_page_of_samples(pg,world):
 async with pg() as db:
  parent=await db.get(M.PolishingProcess,world['pid']);parent.waktu_mulai=FIXED-timedelta(days=1825);parent.status='selesai';parent.waktu_selesai=FIXED-timedelta(days=1)
  for i in range(601):
   at=parent.waktu_mulai+timedelta(days=i*3);db.add(M.SampelQcSosoh(polishing_process_id=parent.id,jenis='premium' if i%37==0 else 'medium',waktu_sampel=at,dicatat_pada=at,pengambil_id=world['uid'],dibatalkan_pada=at+timedelta(hours=1) if i%11==0 else None,alasan_batal='Historis' if i%11==0 else None))
  for i in range(61):db.add(M.PolishingOutputLog(polishing_process_id=parent.id,jenis='medium',berat_kg=Decimal('100.01'),cara_input='tambahan',waktu_update=parent.waktu_mulai+timedelta(days=i*30+1),input_by=world['uid']))
  await db.commit()
 before=await facts(pg)
 async with pg() as db:
  parent=await db.get(M.PolishingProcess,world['pid']);expected=await oracle.data_proses(db,parent);actual=await bridge.baca(world['request'],parent);assert actual is not None and len(actual['sampel'])==601 and normalized(actual)==normalized(expected)
 assert await facts(pg)==before


async def test_source_guard_uses_only_files_installed_by_production_dockerfile(tmp_path,monkeypatch):
 from app.web.qc_sosoh_detail_contract import SOURCES,BUILD_SOURCES
 assert set(BUILD_SOURCES)-set(SOURCES)=={'backend/src/persistence/pembaca/qc_sql.json'}
 assert all(p.startswith('app/') for p in SOURCES)
 from shutil import copy2
 for name in SOURCES:
  target=tmp_path/name;target.parent.mkdir(parents=True,exist_ok=True);copy2(bridge.ROOT/name,target)
 assert not (tmp_path/'rust-reader').exists()
 try:
  with monkeypatch.context() as m:
   m.setattr(bridge,'ROOT',tmp_path);assert bridge.source_ok()
   (tmp_path/'app/services/qc_sosoh.py').write_text('changed source')
   assert not bridge.source_ok()
 finally:
  from shutil import rmtree
  rmtree(tmp_path)
 assert not tmp_path.exists()


@pytest.mark.parametrize('enabled',['0','1'])
async def test_native_detail_connection_released_before_navigation_render(pg,world,monkeypatch,enabled):
 from app.web import riwayat_qc_sosoh as route
 from starlette.responses import HTMLResponse
 await seed(pg,world);engine=pg.kw['bind'];seen=[]
 async def render(*args,**context):
  seen.append(engine.pool.checkedout());assert engine.pool.checkedout()==0,'Detail session must close before renderer acquires its own sessions'
  assert len(context['qc_sosoh']['sampel'])==6 and context['qc_kode']==world['kode'];return HTMLResponse('Canonical detail context ready')
 monkeypatch.setenv('PADIFLOW_RUST_QC_DETAIL',enabled);monkeypatch.setattr(route,'render_laci',render)
 response=await world['c'].get('/riwayat-qc/beras-hasil-sosoh/'+world['kode']);assert response.status_code==200 and seen==[0]
 assert response.headers['x-padiflow-qc-detail-reader']==('laravel-rust' if enabled=='1' else 'native')


async def test_operator_scope_reuses_detail_connection(pg,world,monkeypatch):
 from sqlalchemy.ext.asyncio import create_async_engine,async_sessionmaker
 from app import database
 await seed(pg,world);before=await facts(pg);c=await _client(pg,'operator','Gudang 2');request=await request_for(c)
 engine=create_async_engine(pg.kw['bind'].url,pool_size=1,max_overflow=0,pool_timeout=.25);sessions=async_sessionmaker(engine,expire_on_commit=False)
 from app.web import api
 monkeypatch.setattr(database,'SessionLocal',sessions);monkeypatch.setattr(api,'SessionLocal',sessions)
 try:
  async with sessions() as db:
   proc=await db.get(M.PolishingProcess,world['pid'])
   data=await bridge.data_proses(request,db,proc)
   assert data is not None and len(data['sampel'])==6 and request.state.qc_sosoh_detail_reader=='laravel-rust'
  assert await facts(pg)==before
 finally:await c.aclose();await engine.dispose()
