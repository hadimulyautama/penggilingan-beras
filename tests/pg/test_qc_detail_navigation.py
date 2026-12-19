"""Delta QC detail only: permission reads keep their owning session, not a cache."""
import asyncio,json,os,time
from pathlib import Path
from types import SimpleNamespace
import httpx,pytest
from sqlalchemy import select,update
from sqlalchemy.ext.asyncio import create_async_engine,async_sessionmaker
from app import models as M
from app.web import api,nav,qc_navigasi_sesi as scope
from tests.pg.test_qc_sosoh_detail_rust import world,seed,facts,request_for
from tests.pg.test_form_selesai_penyosohan import proses,gudang2
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.jeda_writer_browser import browser
pytestmark=pytest.mark.asyncio

async def test_scope_never_crosses_actor_task_exit_or_exception():
 user=SimpleNamespace(id=1,role='operator',default_warehouse_id=2)
 db=SimpleNamespace(new=(),dirty=(),deleted=());owned=[]
 from contextlib import asynccontextmanager
 @asynccontextmanager
 async def factory():
  marker=object();owned.append(marker);yield marker
 async def read(actor=user):
  async with scope.baca_gudang(actor,factory) as actual:return actual
 assert await read() is owned[-1]
 with scope.pinjam(db,user):
  assert await read() is db
  assert await asyncio.create_task(read()) is owned[-1]
  assert await read(SimpleNamespace(**vars(user))) is owned[-1]
  user.default_warehouse_id=3;assert await read() is owned[-1];user.default_warehouse_id=2
  db.dirty=(object(),);assert await read() is owned[-1];db.dirty=()
 assert await read() is owned[-1]
 with pytest.raises(RuntimeError):
  with scope.pinjam(db,user):raise RuntimeError('synthetic')
 assert await read() is owned[-1]
 assert scope._lingkup.get() is None

async def test_real_warehouse_query_is_fresh_not_memoized(pg,world):
 c=await _client(pg,'operator','Gudang 2');request=await request_for(c);user=request.state.akun.user
 try:
  async with pg() as db:
   with scope.pinjam(db,user):
    assert await api._is_g2_operator(user)
    await db.execute(update(M.Warehouse).where(M.Warehouse.id==user.default_warehouse_id).values(aktif=False))
    assert not await api._is_g2_operator(user)
   await db.rollback()
  assert await api._is_g2_operator(user)
 finally:await c.aclose()

async def test_actual_badges_match_with_one_connection_no_nested_checkout(pg,world,monkeypatch):
 await seed(pg,world);c=await _client(pg,'operator','Gudang 2');request=await request_for(c);user=request.state.akun.user;before=await facts(pg)
 from app.services import navigasi_cache
 monkeypatch.setattr(navigasi_cache,'boleh_memo',lambda:False)
 expected=await nav.lencana(user)
 engine=create_async_engine(pg.kw['bind'].url,pool_size=1,max_overflow=0,pool_timeout=.25)
 sessions=async_sessionmaker(engine,expire_on_commit=False)
 monkeypatch.setattr(nav,'SessionLocal',sessions);monkeypatch.setattr(api,'SessionLocal',sessions)
 from sqlalchemy import event
 peaks=[];event.listen(engine.sync_engine,'checkout',lambda *a:peaks.append(engine.pool.checkedout()))
 try:
  started=time.perf_counter();actual=await nav.lencana(user,qc_detail=True);elapsed=time.perf_counter()-started
  assert actual==expected and actual!=nav._KOSONG()
  assert peaks and max(peaks)==1 and engine.pool.checkedout()==0
  assert scope._lingkup.get() is None
  out=Path(os.environ.get('BUKTI_QC_NAV','/tmp'))
  if 'BUKTI_QC_NAV' in os.environ:
   out.mkdir(parents=True,exist_ok=True);(out/'single-connection.json').write_text(json.dumps(dict(badges_equal=True,peak_checkedout=max(peaks),remaining_checkedout=0,seconds=elapsed,synthetic_only=True),indent=2)+'\n')
 finally:await c.aclose();await engine.dispose()
 assert await facts(pg)==before

@pytest.mark.parametrize('role,warehouse,allowed',[('operator','Gudang 2',True),('operator','Gudang 1',False),('admin','Gudang 2',True)])
async def test_real_detail_dom_links_forms_permissions_and_rollback(pg,world,monkeypatch,role,warehouse,allowed):
 from bs4 import BeautifulSoup
 await seed(pg,world);before=await facts(pg);c=await _client(pg,role,warehouse);url='/riwayat-qc/beras-hasil-sosoh/'+world['kode']
 seen=[];original=nav.lencana
 async def observe(user,**kw):seen.append(kw.get('qc_detail'));return await original(user,**kw)
 monkeypatch.setattr(nav,'lencana',observe)
 try:
  await c.get(url) # establish the same session/CSRF before exact comparison
  with monkeypatch.context() as m:
   m.setenv('PADIFLOW_QC_DETAIL_NAV_SESSION','0');baseline=await c.get(url)
  active=await c.get(url,headers={'X-HMU-Company':'999'})
  assert active.status_code==baseline.status_code==(200 if allowed else 403)
  if allowed:
   a=BeautifulSoup(active.text,'html.parser');b=BeautifulSoup(baseline.text,'html.parser')
   assert str(a.select_one('main[data-rqd-beras]'))==str(b.select_one('main[data-rqd-beras]'))
   for selector in ('#laci','form','input','a[href]','button','script[type="application/json"]'):
    assert [str(x) for x in a.select(selector)]==[str(x) for x in b.select(selector)],selector
   assert seen and all(seen)
   assert active.headers['x-padiflow-qc-estimate-reader']=='laravel-rust'
  assert scope._lingkup.get() is None
 finally:await c.aclose()
 assert await facts(pg)==before

async def test_only_qc_detail_get_activates_binding(pg,world,monkeypatch):
 await seed(pg,world);seen=[];original=nav.lencana
 async def observe(user,**kw):seen.append(kw.get('qc_detail'));return await original(user,**kw)
 monkeypatch.setattr(nav,'lencana',observe)
 for path in ('/riwayat-qc/beras-hasil-sosoh','/barang-keluar'):
  seen.clear();response=await world['c'].get(path);assert response.status_code==200 and seen and not any(seen)

@pytest.mark.parametrize('width',[390,1280])
async def test_operator_real_webkit_existing_entry_refresh_nojs(pg,world,width,tmp_path):
 from playwright.async_api import expect
 await seed(pg,world);before=await facts(pg);c=await _client(pg,'operator','Gudang 2');url='/riwayat-qc/beras-hasil-sosoh/'+world['kode']
 try:
  async with browser(c,width) as page:
   await page.goto(page.fixture_base+'/riwayat-qc/beras-hasil-sosoh')
   link=page.get_by_role('link',name=world['kode'],exact=True).first
   async with page.expect_response(lambda r:url in r.url) as navigated:await link.click()
   assert (await navigated.value).headers['x-padiflow-qc-estimate-reader']=='laravel-rust'
   await page.wait_for_url('**'+url+'**')
   await expect(page.locator('main[data-rqd-beras]')).to_contain_text('6 sampel')
   await page.locator('#qc-tab-sampel').click()
   await expect(page.locator('main[data-rqd-beras]')).to_contain_text('Identitas lama tetap')
   refreshed=await page.reload();assert refreshed.headers['x-padiflow-qc-estimate-reader']=='laravel-rust'
   await page.locator('#qc-tab-sampel').click()
   await expect(page.locator('main[data-rqd-beras]')).to_contain_text('Identitas lama tetap')
   out=Path(os.environ.get('BUKTI_QC_NAV',str(tmp_path)));out.mkdir(parents=True,exist_ok=True)
   await page.screenshot(path=str(out/f'operator-{width}.png'),full_page=True)
   context=await page.context.browser.new_context(viewport={'width':width,'height':1000},java_script_enabled=False)
   try:
    await context.add_cookies([dict(name=x.name,value=x.value,url=page.fixture_base) for x in c.cookies.jar]);nojs=await context.new_page();response=await nojs.goto(page.url)
    assert response.status==200 and '123,46' in await nojs.locator('main[data-rqd-beras]').inner_text()
   finally:await context.close()
 finally:await c.aclose()
 assert await facts(pg)==before

async def test_eight_operator_reads_four_workers_finish_and_shutdown(pg,world,tmp_path):
 import socket,subprocess,sys,psutil
 from sqlalchemy import text
 from app.web import pelanggan_rust as reader
 await seed(pg,world);before=await facts(pg);operator=await _client(pg,'operator','Gudang 2');await reader.tutup()
 with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
 out=Path(os.environ.get('BUKTI_QC_NAV',str(tmp_path)));out.mkdir(parents=True,exist_ok=True)
 tracked=[];resource=dict(synthetic_only=True,representative_performance_claim=False,company=int(os.environ['HMU_COMPANY_ID']),workers=4,requests=8,timeout_seconds=10,pool_configuration_changed=False)
 process=None
 try:
  with (out/'capacity-private.log').open('wb') as log:
   process=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port),'--workers','4','--log-level','warning'],env={**os.environ,'PERAN_PROSES':'web','PADIFLOW_QC_DETAIL_NAV_SESSION':'1'},stdout=log,stderr=log)
   try:
    async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}',timeout=10,trust_env=False) as client:
     client.cookies.update({x.name:x.value for x in operator.cookies.jar})
     deadline=time.monotonic()+30;health=None
     while time.monotonic()<deadline:
      assert process.poll() is None
      try:
       health=await client.get('/health',timeout=1)
       if health.status_code==200:
        tracked=psutil.Process(process.pid).children(recursive=True)
        rust=[p for p in tracked if p.is_running() and 'padiflow-pelanggan-reader' in p.cmdline()[0]]
        async with pg() as db:ready_readers=await db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-pelanggan-laravel-rust'"))
        if len(rust)==4 and ready_readers==4:break
      except httpx.ConnectError:pass
      await asyncio.sleep(.1)
     assert health is not None and health.status_code==200
     assert len(rust)==ready_readers==4
     cpu0={p.pid:sum(p.cpu_times()[:2]) for p in tracked if p.is_running()}
     async def one():
      start=time.perf_counter();response=await client.get('/riwayat-qc/beras-hasil-sosoh/'+world['kode'])
      return dict(status=response.status_code,reader=response.headers.get('x-padiflow-qc-detail-reader'),estimate=response.headers.get('x-padiflow-qc-estimate-reader'),seconds=round(time.perf_counter()-start,4),all_samples='6 sampel' in response.text,lab='123,46' in response.text)
     start=time.perf_counter();responses=await asyncio.gather(*(one() for _ in range(8)),return_exceptions=True)
     resource['wall_seconds']=round(time.perf_counter()-start,4)
     resource['responses']=[dict(category=type(x).__name__) if isinstance(x,BaseException) else x for x in responses]
     resource['cpu_seconds']=[round(sum(p.cpu_times()[:2])-cpu0[p.pid],4) for p in tracked if p.pid in cpu0 and p.is_running()]
     resource['rss_bytes']=[p.memory_info().rss for p in tracked if p.is_running()]
     assert all(isinstance(x,dict) and x['status']==200 and x['reader']=='laravel-rust' and x['estimate'] in ('laravel-rust','native') and x['all_samples'] and x['lab'] for x in responses),resource['responses']
   finally:
    process.terminate()
    try:await asyncio.to_thread(process.wait,15)
    except subprocess.TimeoutExpired:
     for p in tracked:
      if p.is_running():p.kill()
     process.kill();await asyncio.to_thread(process.wait,5);raise AssertionError('Graceful shutdown exceeded15s')
  resource['shutdown_exit']=process.returncode
  await asyncio.sleep(.1)
  async with pg() as db:resource['remaining_reader_connections']=await db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-pelanggan-laravel-rust'"))
  assert resource['remaining_reader_connections']==0 and not any(p.is_running() and p.status()!=psutil.STATUS_ZOMBIE for p in tracked)
  assert await facts(pg)==before
 finally:
  await operator.aclose();(out/'capacity.json').write_text(json.dumps(resource,indent=2)+'\n')

async def test_frame_metadata_reuses_one_connection_and_keeps_values(pg,world,monkeypatch):
 from starlette.requests import Request
 from app import database
 from app.web.halaman_bertahap import konteks_kerangka
 c=await _client(pg,'operator','Gudang 2');original=await request_for(c)
 request=Request({**original.scope,'path':'/riwayat-qc/beras-hasil-sosoh/'+world['kode']})
 request.state.view='polesan';before=await facts(pg)
 try:
  with monkeypatch.context() as m:
   m.setenv('PADIFLOW_QC_DETAIL_NAV_SESSION','0');expected=await konteks_kerangka(request,request.state.akun)
  engine=create_async_engine(pg.kw['bind'].url,pool_size=1,max_overflow=0,pool_timeout=.25)
  sessions=async_sessionmaker(engine,expire_on_commit=False)
  with monkeypatch.context() as m:
   m.setattr(database,'SessionLocal',sessions);m.setattr(api,'SessionLocal',sessions)
   try:
    actual=await konteks_kerangka(request,request.state.akun)
    assert actual==expected and engine.pool.checkedout()==0 and scope._lingkup.get() is None
   finally:await engine.dispose()
 finally:await c.aclose()
 assert await facts(pg)==before

@pytest.mark.parametrize('method,path,portal,flag,allowed',[
 ('GET','/riwayat-qc/beras-hasil-sosoh/POL-UJI',False,'1',True),
 ('GET','/riwayat-qc/beras-hasil-sosoh',False,'1',False),
 ('GET','/proses-aktif/sosoh/POL-UJI',False,'1',False),
 ('GET','/barang-keluar',False,'1',False),
 ('POST','/riwayat-qc/beras-hasil-sosoh/POL-UJI',False,'1',False),
 ('GET','/riwayat-qc/beras-hasil-sosoh/POL-UJI',True,'1',False),
 ('GET','/riwayat-qc/beras-hasil-sosoh/POL-UJI',False,'0',False),
])
async def test_route_gate_never_enables_other_surfaces(monkeypatch,method,path,portal,flag,allowed):
 from starlette.requests import Request
 from app.web.portal.scope import ReadScope
 request=Request({'type':'http','method':method,'path':path,'headers':[]})
 if portal:request.state.portal_scope=ReadScope(None,frozenset(),frozenset(),{})
 monkeypatch.setenv('PADIFLOW_QC_DETAIL_NAV_SESSION',flag)
 assert scope.untuk_detail(request) is allowed
