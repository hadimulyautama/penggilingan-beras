"""Delta only: real Rust calculation, complete fallback, authorization and UI."""
import copy,hashlib,hmac,json,os,time
from decimal import Decimal
from pathlib import Path
import httpx,pytest
from app import models as M
from app.web import qc_sosoh_estimasi_rust as math, qc_sosoh_detail_rust as bridge,pelanggan_rust as reader
from app.services import qc_sosoh as native
from tests.pg.test_qc_sosoh_detail_rust import world,seed,facts,normalized,FIXED
from tests.pg.test_form_selesai_penyosohan import proses,gudang2
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.jeda_writer_browser import browser
pytestmark=pytest.mark.asyncio

def signed(value,claims,actor,**changes):
 raw=math.b64(json.dumps(value,separators=(',',':'),ensure_ascii=False).encode());fingerprint=hashlib.sha256(raw.encode()).hexdigest()
 p={**claims,'actor':actor,'exp':int(time.time())+2,'path':'/qc-sosoh/estimasi#baca-v1:'+fingerprint,'ability':'qc-sosoh-estimasi:baca','contract':1,**changes};enc=math.b64(json.dumps(p,separators=(',',':')).encode())
 return {'payload':raw},{'x-reader-proof':enc,'x-reader-signature':math.b64(hmac.new(reader._KUNCI,enc.encode(),hashlib.sha256).digest())},fingerprint

@pytest.mark.parametrize('state',['mixed','closed','no_output','empty'])
async def test_real_estimate_matches_native_complete_and_never_calls_native_math(pg,world,monkeypatch,state):
 if state!='empty':await seed(pg,world,state)
 before=await facts(pg)
 async with pg() as db:
  parent=await db.get(M.PolishingProcess,world['pid']);expected=await native.data_proses(db,parent)
  with monkeypatch.context() as m:
   def no_native(*a,**k):raise AssertionError('Rust success must not recompute Native estimate')
   m.setattr(native,'petakan',no_native)
   actual=await bridge.baca(world['request'],parent,db=db)
  assert actual is not None and world['request'].state.qc_sosoh_estimate_reader=='laravel-rust'
  assert normalized(actual)==normalized(expected)
 assert await facts(pg)==before

async def test_missing_zero_divisors_lab_units_and_cancelled_samples(pg,world):
 await seed(pg,world);before=await facts(pg)
 async with pg() as db:
  from sqlalchemy import select
  rows=list((await db.scalars(select(M.SampelQcSosoh).order_by(M.SampelQcSosoh.id))).all())
  rows[0].kadar_air=Decimal('0.00');rows[0].broken_persen=Decimal('0.01');rows[0].md=Decimal('100.01');rows[0].whiteness=None
  rows[1].kadar_air=Decimal('99.99') # cancelled value must not participate
  await db.commit()
 before=await facts(pg)
 async with pg() as db:
  parent=await db.get(M.PolishingProcess,world['pid']);expected=await native.data_proses(db,parent);actual=await bridge.baca(world['request'],parent,db=db)
  assert world['request'].state.qc_sosoh_estimate_reader=='laravel-rust' and normalized(actual)==normalized(expected)
  assert len(actual['sampel'])==6 and sum(q['q'].dibatalkan_pada is not None for q in actual['sampel'])==2
  averages=actual['sesi'][0]['rata'];assert ('Kadar air',Decimal('0.00'),1,'%') in averages and ('MD',Decimal('100.01'),1,'') in averages
 assert await facts(pg)==before

async def test_all_or_native_fallback_same_cutoff_and_no_write(pg,world,monkeypatch):
 await seed(pg,world);before=await facts(pg);original=reader._KLIEN.post
 async with pg() as db:
  parent=await db.get(M.PolishingProcess,world['pid']);expected=await native.data_proses(db,parent)
  for failure in ('disabled','old_reader','timeout','malformed','partial','fingerprint','oversize_input','oversize_response'):
   async def unavailable(*a,**k):
    if failure=='timeout':raise httpx.ReadTimeout('Synthetic unavailable')
    if failure=='old_reader':return httpx.Response(404)
    if failure=='oversize_response':return httpx.Response(200,content=b' '*(math.MAX_RESPONSE+1))
    if failure=='malformed':return httpx.Response(200,json={})
    response=await original(*a,**k);assert response.status_code==200;value=response.json()
    if failure=='partial':value['projection']['sesi']=[]
    if failure=='fingerprint':value['input_fingerprint']='wrong'
    return httpx.Response(200,json=value)
   with monkeypatch.context() as m:
    if failure=='disabled':m.setenv('PADIFLOW_RUST_QC_ESTIMATE','0')
    elif failure=='oversize_input':m.setattr(math,'MAX_INPUT',10)
    else:m.setattr(reader._KLIEN,'post',unavailable)
    actual=await bridge.baca(world['request'],parent,db=db)
    assert actual is not None and world['request'].state.qc_sosoh_estimate_reader=='native',failure
    assert normalized(actual)==normalized(expected),failure
 assert await facts(pg)==before

async def test_new_endpoint_auth_and_input_denials_without_effects(pg,world):
 await seed(pg,world);before=await facts(pg)
 from hmu_identitas.ruang_data import klaim_sesi
 from sqlalchemy import select
 async with pg() as db:
  parent=await db.get(M.PolishingProcess,world['pid']);samples=list((await db.scalars(select(M.SampelQcSosoh).where(M.SampelQcSosoh.polishing_process_id==parent.id))).all());outputs=list((await db.scalars(select(M.PolishingOutputLog).where(M.PolishingOutputLog.polishing_process_id==parent.id))).all());pauses=list((await db.scalars(select(M.JedaProses).where(M.JedaProses.polishing_process_id==parent.id,M.JedaProses.dibatalkan_pada.is_(None)))).all())
 value=math.payload(parent,samples,outputs,pauses,FIXED)
 for bad in ('company','room','expired','ability','actor','signature','tamper','source','missing_kg','null_kg','unknown_field'):
  v=copy.deepcopy(value);claims=klaim_sesi();changes={};actor=world['uid']
  if bad=='company':claims={**claims,'company_id':99999}
  elif bad=='room':claims={**claims,'ruang_id':'00000000-0000-4000-8000-000000000999'}
  elif bad=='expired':changes['exp']=int(time.time())-1
  elif bad=='ability':changes['ability']='qc-sosoh-hasil:simpan'
  elif bad=='actor':actor=0
  elif bad=='source':v['source']='wrong'
  elif bad=='missing_kg':del v['outputs'][0]['kg']
  elif bad=='null_kg':v['outputs'][0]['kg']=None
  elif bad=='unknown_field':v['tenant']=99999
  body,h,_=signed(v,claims,actor,**changes)
  if bad=='signature':h['x-reader-signature']='invalid'
  if bad=='tamper':body['payload']=body['payload'][:-1]+'x'
  r=await reader._KLIEN.post('/api/v1/qc-sosoh-estimasi',json=body,headers=h)
  assert r.status_code in (400,403,422),(bad,r.status_code)
 assert await facts(pg)==before

@pytest.mark.parametrize('role,warehouse,allowed',[('admin','Gudang 2',True),('operator','Gudang 2',True),('operator','Gudang 1',False)])
async def test_ui_exact_dom_math_rollback_and_same_permissions(pg,world,monkeypatch,role,warehouse,allowed):
 from bs4 import BeautifulSoup
 await seed(pg,world);before=await facts(pg);c=await _client(pg,role,warehouse)
 try:
  url='/riwayat-qc/beras-hasil-sosoh/'+world['kode'];active=await c.get(url,headers={'X-HMU-Company':'9999'})
  assert active.status_code==(200 if allowed else 403)
  with monkeypatch.context() as m:m.setenv('PADIFLOW_RUST_QC_ESTIMATE','0');fallback=await c.get(url)
  assert fallback.status_code==active.status_code
  if allowed:
   assert active.headers['x-padiflow-qc-estimate-reader']=='laravel-rust' and fallback.headers['x-padiflow-qc-estimate-reader']=='native'
   assert str(BeautifulSoup(active.text,'html.parser').select_one('main[data-rqd-beras]'))==str(BeautifulSoup(fallback.text,'html.parser').select_one('main[data-rqd-beras]'))
 finally:await c.aclose()
 assert await facts(pg)==before

@pytest.mark.parametrize('width',[390,1280])
async def test_real_webkit_estimate_from_existing_menu_refresh_and_native_fallback(pg,world,width,monkeypatch,tmp_path):
 from playwright.async_api import expect
 await seed(pg,world);before=await facts(pg);out=Path(os.environ.get('BUKTI_QC_DETAIL',str(tmp_path/'ui')));out.mkdir(parents=True,exist_ok=True)
 async with browser(world['c'],width) as page:
  await page.goto(page.fixture_base+'/riwayat-qc/beras-hasil-sosoh');await page.locator('[data-dl-row]').first.wait_for()
  async with page.expect_response(lambda r:'/riwayat-qc/beras-hasil-sosoh/'+world['kode'] in r.url) as nav:await page.get_by_role('link',name=world['kode'],exact=True).first.click()
  response=await nav.value;assert response.headers['x-padiflow-qc-estimate-reader']=='laravel-rust'
  main=page.locator('main[data-rqd-beras]');await expect(main).to_contain_text('6 sampel');await page.locator('#qc-tab-sesi').click();await expect(main).to_contain_text('Sesi');await page.screenshot(path=str(out/f'estimate-{width}.png'),full_page=True)
  await page.locator('#qc-tab-sampel').click();await expect(main).to_contain_text('123,46');await expect(main).to_contain_text('Identitas lama tetap')
  response=await page.reload();assert response.headers['x-padiflow-qc-estimate-reader']=='laravel-rust';await expect(main).to_contain_text('6 sampel')
  with monkeypatch.context() as m:
   m.setenv('PADIFLOW_RUST_QC_ESTIMATE','0');response=await page.reload();assert response.headers['x-padiflow-qc-estimate-reader']=='native';await expect(main).to_contain_text('6 sampel');await page.locator('#qc-tab-sesi').click();await expect(main).to_contain_text('Sesi')
  assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
 assert await facts(pg)==before

async def test_new_math_real_four_worker_lifecycle_resources(pg,world,tmp_path):
 import asyncio,socket,subprocess,sys,psutil
 from sqlalchemy import text
 await seed(pg,world);before=await facts(pg);await reader.tutup()
 with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
 out=Path(os.environ.get('BUKTI_QC_DETAIL',str(tmp_path/'ui'))).parent;out.mkdir(parents=True,exist_ok=True);tracked=[];ready=False
 with (out/'estimate-lifecycle.log').open('wb') as log:
  process=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port),'--workers','4','--log-level','warning'],env={**os.environ,'PERAN_PROSES':'web','PADIFLOW_RUST_QC_ESTIMATE':'1'},stdout=log,stderr=log)
  try:
   async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}',timeout=10,trust_env=False) as c:
    c.cookies.update({x.name:x.value for x in world['c'].cookies.jar})
    for _ in range(300):
     assert process.poll() is None
     async with pg() as db:n=await db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-pelanggan-laravel-rust'"))
     if n==4:ready=True;break
     await asyncio.sleep(.1)
    assert ready,n;tracked=psutil.Process(process.pid).children(recursive=True);rust=[p for p in tracked if p.is_running() and 'padiflow-pelanggan-reader' in p.cmdline()[0]];assert len(rust)==4
    # Reader SQL pools can be ready before ASGI finishes the writer lifecycles.
    deadline=time.monotonic()+30;health=None
    while time.monotonic()<deadline:
     assert process.poll() is None
     try:
      health=await c.get('/health',timeout=1)
      if health.status_code==200:break
     except httpx.ConnectError:pass
     await asyncio.sleep(.1)
    assert health is not None and health.status_code==200,'ASGI HTTP readiness not established'
    cpu0={p.pid:sum(p.cpu_times()[:2]) for p in rust};timings=[]
    for _ in range(4):
     start=time.monotonic();r=await c.get('/riwayat-qc/beras-hasil-sosoh/'+world['kode']);timings.append(round(time.monotonic()-start,4))
     assert r.status_code==200 and r.headers['x-padiflow-qc-estimate-reader']=='laravel-rust' and '123,46' in r.text
    resource=dict(workers=4,readers=4,requests=4,request_seconds=timings,reader_cpu_seconds=[round(sum(p.cpu_times()[:2])-cpu0[p.pid],4) for p in rust],reader_rss_bytes=[p.memory_info().rss for p in rust],synthetic_only=True,representative_performance_claim=False)
  finally:
   process.terminate()
   try:await asyncio.to_thread(process.wait,15)
   except subprocess.TimeoutExpired:
    for p in tracked:
     if p.is_running():p.kill()
    process.kill();await asyncio.to_thread(process.wait,5);raise AssertionError('Reader lifecycle shutdown failed')
 await asyncio.sleep(.1)
 async with pg() as db:assert await db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-pelanggan-laravel-rust'"))==0
 assert not any(p.is_running() and p.status()!=psutil.STATUS_ZOMBIE for p in tracked)
 resource['shutdown_exit']=process.returncode;resource['remaining_reader_connections']=0
 (out/'estimate-resources.json').write_text(json.dumps(resource,indent=2))
 assert await facts(pg)==before

async def test_live_cutoff_keeps_native_timezone_and_allocation_boundaries(pg,world,monkeypatch):
 from zoneinfo import ZoneInfo
 await seed(pg,world);before=await facts(pg);cutoff=FIXED.astimezone(ZoneInfo('Asia/Jakarta'));monkeypatch.setattr(native,'now_local',lambda:cutoff)
 async with pg() as db:
  parent=await db.get(M.PolishingProcess,world['pid']);expected=await native.data_proses(db,parent);actual=await bridge.baca(world['request'],parent,db=db)
  assert world['request'].state.qc_sosoh_estimate_reader=='laravel-rust' and normalized(actual)==normalized(expected)
  for i,s in enumerate(actual['sesi']):
   for k in ('estimasi_mulai','estimasi_sampai'):assert s[k].isoformat()==expected['sesi'][i][k].isoformat()
  for identity,a in actual['alokasi'].items():
   for k in ('estimasi_mulai','estimasi_sampai'):assert a[k].isoformat()==expected['alokasi'][identity][k].isoformat()
 assert await facts(pg)==before
