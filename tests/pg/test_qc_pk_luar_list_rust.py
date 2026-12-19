"""One existing QC PK luar operator workflow; real Rust/PG/WebKit and Native oracle."""
import copy,hashlib,hmac,json,os,time
from pathlib import Path
from datetime import timedelta
import httpx,pytest
from bs4 import BeautifulSoup
from sqlalchemy import select,text
from app import models as M
from app.database import now_local
from app.web import pelanggan_rust as reader,qc_pk_luar_list_rust as bridge
from tests.pg.test_qc_pk_luar_detail_rust import world,facts
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.jeda_writer_browser import browser
pytestmark=pytest.mark.asyncio
URL='/riwayat-qc/pk-luar';PICK='/api/actions/pk-luar-qc'
def root(html):return BeautifulSoup(html,'html.parser').select_one('[data-daftar-page]')
def clean(node):
 for el in [node,*node.find_all(True)]:
  for k in list(el.attrs):
   if k.startswith('data-qc-giling-') or k=='data-qc-pk-list':del el.attrs[k]
 return node
async def seed(pg,w,n=31):
 async with pg() as db:
  g2=await db.scalar(select(M.Warehouse.id).where(M.Warehouse.kode_fungsi=='g2'));stamp=now_local()
  for i in range(n):
   b=M.PkPurchaseBatch(kode_batch=f'PK-LIST-{i:03}',supplier_id=w['sid'],warehouse_id=g2,berat_total_kg=1000,jenis_pk=('ks','kl','campuran','semi_ks',None)[i%5],tanggal_pembelian=stamp.date(),waktu_pembelian=stamp,input_by=w['uid'],status_batch='diterima',sumber_berat='manual',no_polisi_truk='UJ LIST');db.add(b);await db.flush()
   for j in range(3):db.add(M.PkPurchaseQcLog(pk_purchase_batch_id=b.id,kadar_air=13+j,broken_persen=20-j,susut_persen=1,butir_kuning='sedikit',gabah='bersih',merang=None if j==0 else 'bersih',waktu=stamp+timedelta(seconds=i,microseconds=j),input_by=w['uid'],asal_lama=j==0))
  await db.commit()
async def pair(w,m,url=URL+'?batas=20'):
 a=await w['c'].get(url,headers={'X-Pindah':'1'});assert a.status_code==200 and a.headers.get('x-padiflow-qc-pk-luar-list')=='laravel-rust',a.text[:300]
 with m.context() as mm:
  mm.setenv('PADIFLOW_QC_PK_LUAR_LIST_RUST','0');mm.setenv('PADIFLOW_RUST_QC','0');b=await w['c'].get(url,headers={'X-Pindah':'1'})
 assert b.status_code==200 and str(clean(root(a.text)))==str(clean(root(b.text)))
 return a,b
async def params(w,kind='list',p=None,**changes):
 from hmu_identitas.ruang_data import klaim_sesi
 p=p or dict(page=1,size=20,cari='',all=True,warehouses=[],source=bridge.SOURCE);raw=bridge.b64(json.dumps(p,separators=(',',':')).encode());path='/qc-pk-luar/'+kind+'?baca='+hashlib.sha256(raw.encode()).hexdigest();claims={**klaim_sesi(),'actor':w['actor'],'exp':int(time.time())+2,'path':path,'ability':'qc-pk-luar-'+kind+':baca','contract':1,**changes};enc=bridge.b64(json.dumps(claims,separators=(',',':')).encode());return {'x-reader-params':raw,'x-reader-proof':enc,'x-reader-signature':bridge.b64(hmac.new(reader._KUNCI,enc.encode(),hashlib.sha256).digest())}
async def raw(w,kind='list',**kw):return await reader._KLIEN.get('/api/v1/qc-pk-luar-'+kind,headers=await params(w,kind,**kw))
@pytest.mark.parametrize('size',[10,20,50,100])
async def test_complete_pages_scores_filters_native_order(pg,world,monkeypatch,size):
 await seed(pg,world);before=await facts(pg);url=URL+f'?batas={size}&awal=2020-01-01&akhir=2030-01-01&gudang=g2';ids=[]
 while url:
  a,_=await pair(world,monkeypatch,url);r=root(a.text);ids.extend(x['data-dl-row'] for x in r.select('[data-dl-row]'));link=r.select_one('[data-dl-next]');url=link['href'] if link else None
 assert len(ids)==32 and len(set(ids))==32
 assert await facts(pg)==before
@pytest.mark.parametrize('query',['PK-QC-UJI','PK-LIST','missing','%','_','\\','', 'PK%_'])
async def test_search_escaped_empty_and_page_clamp(pg,world,monkeypatch,query):
 await seed(pg,world,11);before=await facts(pg)
 from urllib.parse import urlencode
 await pair(world,monkeypatch,URL+'?'+urlencode(dict(cari=query,halaman=999,batas=10)));assert await facts(pg)==before
async def test_all_history_legacy_nulls_and_owner_supplier(pg,world,monkeypatch):
 async with pg() as db:
  b=await db.get(M.PkPurchaseBatch,world['pid']);b.jenis_pk='semi_ks'
  for i in range(202):db.add(M.PkPurchaseQcLog(pk_purchase_batch_id=b.id,kadar_air=14,broken_persen=None,susut_persen=1,butir_kuning='lama',gabah=None,merang=None,waktu=now_local()+timedelta(seconds=i),input_by=None))
  await db.commit()
 a,_=await pair(world,monkeypatch);assert root(a.text).select_one('[data-dl-row]')['data-dl-units']=='207'
 async with pg() as db:
  c=M.Pelanggan(nama_pelanggan='(UJI) Pemilik <A>');db.add(c);await db.flush();j=M.Jasa(kode='JAS-PK-LIST',pelanggan_id=c.id);db.add(j);await db.flush();b=await db.get(M.PkPurchaseBatch,world['pid']);b.jasa_id=j.id;b.supplier_id=None;await db.commit()
 a,_=await pair(world,monkeypatch);assert 'Pemilik jasa: JAS-PK-LIST' in root(a.text).get_text() and 'Supplier:' not in root(a.text).get_text()
async def test_ties_canceled_scope_and_detail_return(pg,world,monkeypatch):
 await seed(pg,world,13)
 async with pg() as db:
  await db.execute(text("UPDATE pk_purchase_qc_logs SET waktu=:t"),dict(t=now_local()));x=await db.scalar(select(M.PkPurchaseBatch).where(M.PkPurchaseBatch.kode_batch=='PK-LIST-012'));x.dibatalkan_pada=now_local();await db.commit()
 a,_=await pair(world,monkeypatch,URL+'?batas=10');link=root(a.text).select_one('[data-dl-row] a')['href'];detail=await world['c'].get(link);assert detail.headers['x-padiflow-qc-pk-luar-reader']=='laravel-rust' and 'kembali_qc=' in link
 assert 'PK-LIST-012' not in a.text
@pytest.mark.parametrize('role,warehouse,list_ok,picker_ok',[('admin',None,True,True),('superadmin',None,True,True),('operator','Gudang 2',True,False),('operator','Gudang 1',False,False)])
async def test_original_effective_permissions(pg,world,role,warehouse,list_ok,picker_ok):
 c=await _client(pg,'admin' if role=='superadmin' else role,warehouse)
 if role=='superadmin':
  async with pg() as db:
   account=await db.scalar(select(M.ProduksiAkun).order_by(M.ProduksiAkun.id.desc()));user=await db.get(M.User,account.user_id);user.role='superadmin';await db.commit()
 try:
  for url,allowed in [(URL+'?batas=20',list_ok),(PICK,picker_ok)]:
   r=await c.get(url,headers={'X-HMU-Company':'999','X-HMU-Actor':'999'});assert r.status_code==(200 if allowed else 403),r.text[:200]
 finally:await c.aclose()
@pytest.mark.parametrize('kind',['list','picker'])
@pytest.mark.parametrize('bad',['company','space','actor','ability','expired','source','warehouses','scope','signature'])
async def test_signed_scope_fails_closed_without_write(pg,world,kind,bad):
 from hmu_identitas.ruang_data import klaim_sesi
 p=dict(page=1,size=20,cari='',all=True,warehouses=[],source=bridge.SOURCE);kw={};claims=klaim_sesi()
 if bad=='company':kw['company_id']=claims['company_id']+1
 if bad=='space':kw['ruang_id']='00000000-0000-0000-0000-000000000001'
 if bad=='actor':kw['actor']=0
 if bad=='ability':kw['ability']='qc-pk-luar-detail:baca'
 if bad=='expired':kw['exp']=int(time.time())-1
 if bad=='source':p['source']='wrong'
 if bad=='warehouses':p['warehouses']=[1,1]
 if bad=='scope':p['warehouses']=[1]
 headers=await params(world,kind,p,**kw)
 if bad=='signature':headers['x-reader-signature']='wrong'
 before=await facts(pg);r=await reader._KLIEN.get('/api/v1/qc-pk-luar-'+kind,headers=headers);assert r.status_code==403;assert await facts(pg)==before
@pytest.mark.parametrize('weight,source,estimate,bags,size',[(None,'menunggu',None,None,None),(0,'manual',None,None,None),(1000.5,'manual',None,None,None),(1001.5,'nota',None,20,50),(1234.56,'perkiraan',1234.56,None,None),(1234.56,'perkiraan',1000,None,None),(1000,'perkiraan',1000,20,50),(1000,'perkiraan',1000,20,None),(1000,'perkiraan',None,20,50),(1000,'unknown',None,None,None)])
async def test_picker_canonical_weight_labels_and_unknown_not_zero(pg,world,monkeypatch,weight,source,estimate,bags,size):
 async with pg() as db:
  b=await db.get(M.PkPurchaseBatch,world['pid']);b.berat_total_kg=weight;b.sumber_berat=source;b.berat_perkiraan_kg=estimate;b.jumlah_karung=bags;b.ukuran_karung_kg=size;await db.commit()
 before=await facts(pg);a=await world['c'].get(PICK);assert a.status_code==200 and a.headers.get('x-padiflow-qc-pk-luar-picker')=='laravel-rust',a.text
 with monkeypatch.context() as m:m.setenv('PADIFLOW_QC_PK_LUAR_LIST_RUST','0');b=await world['c'].get(PICK)
 assert a.json()==b.json() and await facts(pg)==before
async def test_picker_status_location_no_qc_first_cancellation(pg,world,monkeypatch):
 await seed(pg,world,5)
 async with pg() as db:
  b=await db.scalar(select(M.PkPurchaseBatch).where(M.PkPurchaseBatch.kode_batch=='PK-LIST-004'));b.dibatalkan_pada=now_local()
  b=await db.scalar(select(M.PkPurchaseBatch).where(M.PkPurchaseBatch.kode_batch=='PK-LIST-003'));b.status_batch='baru';await db.commit()
 a=await world['c'].get(PICK);assert a.headers.get('x-padiflow-qc-pk-luar-picker')=='laravel-rust'
 with monkeypatch.context() as m:m.setenv('PADIFLOW_QC_PK_LUAR_LIST_RUST','0');b=await world['c'].get(PICK)
 assert a.json()==b.json() and a.json()[0]['value']=='PK-QC-EMPTY'
@pytest.mark.parametrize('failure',['flag','source','old_reader','timeout','dto','offline'])
async def test_complete_fallback_both_reads(pg,world,monkeypatch,failure):
 before=await facts(pg);real=reader._KLIEN.get
 async def bad(url,**kw):
  if url not in ('/api/v1/qc-pk-luar-list','/api/v1/qc-pk-luar-picker'):return await real(url,**kw)
  if failure=='timeout':raise httpx.ReadTimeout('Synthetic')
  return httpx.Response(404 if failure=='old_reader' else 200,json={})
 with monkeypatch.context() as m:
  if failure=='flag':m.setenv('PADIFLOW_QC_PK_LUAR_LIST_RUST','0')
  elif failure=='source':m.setattr(bridge,'source_ok',lambda:False)
  elif failure=='offline':m.setattr(reader,'_PROSES',None)
  else:m.setattr(reader._KLIEN,'get',bad)
  a=await world['c'].get(URL+'?batas=20');pa=await world['c'].get(PICK);assert 'x-padiflow-qc-pk-luar-list' not in a.headers and 'x-padiflow-qc-pk-luar-picker' not in pa.headers
 with monkeypatch.context() as m:m.setenv('PADIFLOW_QC_PK_LUAR_LIST_RUST','0');b=await world['c'].get(URL+'?batas=20');pb=await world['c'].get(PICK)
 assert str(clean(root(a.text)))==str(clean(root(b.text))) and pa.json()==pb.json() and await facts(pg)==before
@pytest.mark.parametrize('damage',['score_count','score_parent','score_nan','score_partial','list_parent','source'])
async def test_bad_nested_dto_does_not_partially_render(pg,world,monkeypatch,damage):
 d=(await raw(world)).json()
 if damage=='score_count':d['scores']=[]
 if damage=='score_parent':d['scores'][0]['id']+=999
 if damage=='score_nan':d['scores'][0]['score']['nilai']='NaN'
 if damage=='score_partial':d['list']['rows']=[]
 if damage=='list_parent':d['list']['rows'][0]['parent']['kode_batch']='wrong'
 if damage=='source':d['source']='wrong'
 real=reader._KLIEN.get
 async def fake(url,**kw):return httpx.Response(200,json=d) if url=='/api/v1/qc-pk-luar-list' else await real(url,**kw)
 with monkeypatch.context() as m:m.setattr(reader._KLIEN,'get',fake);a=await world['c'].get(URL+'?batas=20');assert 'x-padiflow-qc-pk-luar-list' not in a.headers
 with monkeypatch.context() as m:m.setenv('PADIFLOW_QC_PK_LUAR_LIST_RUST','0');b=await world['c'].get(URL+'?batas=20')
 assert str(clean(root(a.text)))==str(clean(root(b.text)))
@pytest.mark.parametrize('width',[375,390,1280])
@pytest.mark.parametrize('role',['admin','operator'])
async def test_browser_menu_list_filter_paging_keyboard_back_and_native_dom(pg,world,monkeypatch,width,role):
 from playwright.async_api import expect
 await seed(pg,world,31);c=world['c'] if role=='admin' else await _client(pg,'operator','Gudang 2');before=await facts(pg)
 try:
  async with browser(c,width) as page:
   await page.goto(page.fixture_base+'/riwayat-sosoh',wait_until='domcontentloaded');await page.locator('[data-tab-riwayat="qc"]').click()
   if width<=430:await page.locator('[data-jenis-riwayat]').select_option('/riwayat-qc/pk-luar')
   else:await page.locator('nav.laporan-nav__jenis a[href="/riwayat-qc/pk-luar"]').click()
   r=page.locator('[data-daftar-page]');await expect(r.locator('[data-dl-row]')).to_have_count(20);await expect(r.locator('[data-qc-giling-react="1"]')).to_have_count(20)
   snapshot='''(e)=>{const n=e.cloneNode(true);for(const s of n.querySelectorAll('[style]'))s.setAttribute('style',s.style.cssText);return n.outerHTML}'''
   actual=BeautifulSoup(await r.evaluate(snapshot),'html.parser').select_one('[data-daftar-page]')
   actual_box=await r.locator('[data-dl-row]').first.evaluate('(e)=>({w:e.getBoundingClientRect().width,h:e.getBoundingClientRect().height,font:getComputedStyle(e).font})')
   await page.screenshot(path=str(Path(os.environ['BUKTI_QC_REACT'])/f'list-filled-{role}-{width}.png'))
   options=await page.evaluate('({viewport:{width:innerWidth,height:innerHeight},screen:{width:screen.width,height:screen.height},user_agent:navigator.userAgent,device_scale_factor:devicePixelRatio})')
   native_context=await page.context.browser.new_context(**options,is_mobile=width<=430,has_touch=width<=430,reduced_motion='reduce');await native_context.add_cookies([dict(name=x.name,value=x.value,url=page.fixture_base) for x in c.cookies.jar]);native_page=await native_context.new_page()
   await native_page.route('**/*',lambda route:route.continue_() if route.request.url.startswith(page.fixture_base+'/') else route.abort())
   try:
    with monkeypatch.context() as m:
     m.setenv('PADIFLOW_QC_PK_LUAR_LIST_RUST','0');m.setenv('PADIFLOW_QC_PK_LUAR_LIST_REACT','0');await native_page.goto(page.fixture_base+URL+'?batas=20',wait_until='networkidle')
     expected=BeautifulSoup(await native_page.locator('[data-daftar-page]').evaluate(snapshot),'html.parser').select_one('[data-daftar-page]')
     native_box=await native_page.locator('[data-dl-row]').first.evaluate('(e)=>({w:e.getBoundingClientRect().width,h:e.getBoundingClientRect().height,font:getComputedStyle(e).font})')
   finally:await native_context.close()
   actual_rows=[str(x) for x in clean(actual).select('[data-dl-row]')];native_rows=[str(x) for x in clean(expected).select('[data-dl-row]')]
   if actual_rows!=native_rows:
    import difflib
    diff='\n'.join(difflib.unified_diff(native_rows[0].splitlines(),actual_rows[0].splitlines(),fromfile='Native',tofile='React'))
    (Path(os.environ['BUKTI_QC_REACT'])/f'list-dom-{role}-{width}.json').write_text(json.dumps({'native':native_rows,'actual':actual_rows,'diff_first_row':diff},indent=2))
    assert actual_rows==native_rows,diff
   assert actual_box==native_box,(actual_box,native_box)
   if width<650:
    await r.locator('[data-dl-more]').scroll_into_view_if_needed();await expect(r.locator('[data-dl-row]')).to_have_count(32);await expect(r.locator('[data-qc-giling-react="1"]')).to_have_count(32);await expect(r.locator('[data-dl-item-count]')).to_have_text('32')
   else:
    await r.locator('[data-dl-next]').click();await expect(r.locator('[data-dl-row]')).to_have_count(12);await expect(r.locator('[data-qc-giling-react="1"]')).to_have_count(12);await page.go_back();await expect(r.locator('[data-dl-row]')).to_have_count(20)
   await r.locator('[data-dl-filter] input[name=cari]').evaluate('(e)=>window.__listSearch=e');field=page.get_by_role('searchbox',name='Cari kode lot');await field.fill('PK-LIST-000');await field.press('Enter');await expect(r.locator('[data-dl-row]')).to_have_count(1);await expect(r.locator('[data-qc-giling-react="1"]')).to_have_count(1)
   assert await field.evaluate('(e)=>e===window.__listSearch');await r.locator('[data-dl-row] a').focus();await r.locator('[data-dl-row] a').press('Enter');detail=page.locator('[data-riwayat-qc][data-qc-ref="PK-LIST-000"]');await expect(detail.locator('[data-qc-giling-react="1"]')).to_have_count(4)
   await page.locator('a.riwayat-detail__back').click();await expect(page.locator('[data-dl-row]')).to_have_count(1);await expect(page.get_by_role('searchbox',name='Cari kode lot')).to_have_value('PK-LIST-000');await page.reload();await expect(page.locator('[data-dl-row]')).to_have_count(1)
   await page.get_by_role('searchbox',name='Cari kode lot').fill('notfound');await page.get_by_role('searchbox',name='Cari kode lot').press('Enter');await expect(page.locator('[data-dl-range]')).to_have_text('0 lot');await expect(page.locator('[data-dl-empty][data-qc-giling-react="1"]')).to_have_count(1)
   assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth');await page.screenshot(path=str(Path(os.environ['BUKTI_QC_REACT'])/f'list-{role}-{width}.png'),full_page=True)
 finally:
  if c is not world['c']:await c.aclose()
 assert await facts(pg)==before

@pytest.mark.parametrize('failure',['no_js','missing_bundle','wrong_context','react_flag'])
async def test_browser_complete_ssr_fallback_and_empty(pg,world,monkeypatch,failure):
 from playwright.async_api import expect
 async with browser(world['c'],390) as holder:
  extra=None;page=holder
  try:
   if failure=='no_js':
    extra=await holder.context.browser.new_context(viewport={'width':390,'height':1000},java_script_enabled=False);await extra.add_cookies([dict(name=x.name,value=x.value,url=holder.fixture_base) for x in world['c'].cookies.jar]);page=await extra.new_page()
   if failure=='missing_bundle':await page.route('**/riwayat-ui/**',lambda r:r.abort())
   if failure=='wrong_context':
    async def damaged(route):
     res=await route.fetch();body=await res.text();body=body.replace('data-qc-giling-context="','data-qc-giling-context="wrong-');await route.fulfill(response=res,body=body)
    await page.route('**/riwayat-qc/pk-luar?*',damaged)
   if failure=='react_flag':monkeypatch.setenv('PADIFLOW_QC_PK_LUAR_LIST_REACT','0')
   await page.goto(holder.fixture_base+URL+('' if failure=='no_js' else '?batas=20'),wait_until='networkidle');await expect(page.locator('[data-dl-row]')).to_have_count(1);await expect(page.locator('[data-dl-row]')).to_contain_text('PK-QC-UJI');assert not await page.locator('[data-qc-giling-react="1"]').count()
   await page.get_by_role('searchbox',name='Cari kode lot').fill('missing');await page.get_by_role('searchbox',name='Cari kode lot').press('Enter');await expect(page.locator('[data-dl-range]')).to_have_text('0 lot')
  finally:
   if extra:await extra.close()

async def test_browser_offline_keeps_display_then_read_error_retry(pg,world,monkeypatch):
 from playwright.async_api import expect
 before=await facts(pg)
 async with browser(world['c'],390) as page:
  await page.goto(page.fixture_base+URL+'?batas=20',wait_until='networkidle');await expect(page.locator('[data-qc-giling-react="1"]')).to_have_count(1)
  await page.context.set_offline(True);await expect(page.locator('[data-dl-row]')).to_contain_text('PK-QC-UJI');await expect(page.locator('[data-dl-filter] button[type=submit]')).to_be_disabled()
  await page.context.set_offline(False);await expect(page.locator('[data-dl-filter] button[type=submit]')).to_be_enabled()
  real=bridge.baca;attempts=[]
  async def unavailable(request,*args,**kwargs):
   from fastapi import HTTPException
   if request.query_params.get('cari')=='PK-QC-UJI':attempts.append('list');raise HTTPException(503,'Synthetic read unavailable')
   return await real(request,*args,**kwargs)
  # Server-side fixture fault traverses the real HTTP/client path, independently of SW routing.
  with monkeypatch.context() as m:
   m.setattr(bridge,'baca',unavailable)
   await page.get_by_role('searchbox',name='Cari kode lot').fill('PK-QC-UJI');await page.get_by_role('searchbox',name='Cari kode lot').press('Enter');await expect(page.locator('[data-dl-retry]')).to_be_visible();await expect(page.locator('[data-dl-row]')).to_contain_text('PK-QC-UJI');assert attempts
  await page.locator('[data-dl-retry]').click();await expect(page.locator('[data-dl-row]:visible')).to_have_count(1);await expect(page.locator('[data-qc-giling-react="1"]')).to_have_count(1)
 assert await facts(pg)==before

async def test_catat_picker_detail_reuses_atomic_writer_and_replay(pg,world):
 from tests.pg.test_qc_pk_luar_detail_rust import test_browser_existing_catat_rust_then_complete_detail_and_replay as original
 response=await world['c'].get(PICK);assert response.headers.get('x-padiflow-qc-pk-luar-picker')=='laravel-rust'
 await original(pg,world)

async def test_portal_and_token_without_web_account_keep_native_path(pg,world,monkeypatch):
 from app.web.portal import scope
 from types import SimpleNamespace
 async def forbidden(*a,**kw):raise AssertionError('No new RPC for portal')
 with monkeypatch.context() as m:m.setattr(scope,'is_customer_read',lambda request:True);m.setattr(reader._KLIEN,'get',forbidden);assert await bridge.baca(world['request'],'list') is None
 req=SimpleNamespace(state=SimpleNamespace(),scope=world['request'].scope)
 with monkeypatch.context() as m:m.setattr(reader._KLIEN,'get',forbidden);m.setattr(scope,'is_customer_read',lambda request:False);assert await bridge.baca(req,'picker',world['request'].state.akun.user) is None

async def test_list_module_loader_does_not_require_other_qc_flags(pg,world):
 import subprocess,sys
 e={**os.environ,'PADIFLOW_RIWAYAT_REACT':'0','PADIFLOW_QC_SOSOH_REACT':'0','PADIFLOW_QC_GABAH_KERING_REACT':'0','PADIFLOW_QC_PK_LUAR_LIST_REACT':'1'}
 r=subprocess.run([sys.executable,'-c',"from app.main import app;assert any(getattr(r,'path',None)=='/riwayat-ui' for r in app.routes)"],env=e,capture_output=True,timeout=15)
 assert r.returncode==0,'New PK list must not depend on other QC React flags'
