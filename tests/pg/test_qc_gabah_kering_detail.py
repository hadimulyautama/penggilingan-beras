"""Dry-paddy QC: real Rust/PG and canonical Native UI parity, synthetic only."""
import copy,hashlib,hmac,json,os,time
from datetime import timedelta
from pathlib import Path
import httpx,pytest,pytest_asyncio
from bs4 import BeautifulSoup
from sqlalchemy import select,text
from app import models as M
from app.database import now_local
from app.services.seed import seed_master
from app.web import pelanggan_rust as reader,qc_gabah_kering_detail_rust as bridge,qc_gabah_kering_react as view
from app.penggilingan.gudang1.services.qc_gabah import catat_qc_gabah
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.test_qc_sosoh_detail_rust import request_for
from tests.pg.jeda_writer_browser import browser
from hmu_identitas.peran import SUPERADMIN,ADMIN,OPERATOR
pytestmark=pytest.mark.asyncio
URL='/riwayat-qc/gabah-kering/GB-DRY-UJI'
TABLES=('purchase_batches','purchase_batch_qc','purchase_batch_qc_samples','activity_logs','peristiwa','silo_storage','finished_goods_stock','byproduct_stock')
async def facts(pg):
 async with pg() as db:return {t:(await db.execute(text(f'SELECT to_jsonb(t) FROM {t} t ORDER BY id'))).scalars().all() for t in TABLES}
def main(html):return BeautifulSoup(html,'html.parser').select_one('[data-riwayat-qc]')
def clean(node):
 for e in [node,*node.find_all(True)]:
  for k in list(e.attrs):
   if k.startswith('data-qc-dry-'):del e.attrs[k]
 return node
@pytest_asyncio.fixture
async def world(pg,monkeypatch):
 await seed_master()
 async with pg() as db:
  u=M.User(nama='Pencatat <uji> & QC',role=SUPERADMIN,status='aktif');s=M.Supplier(nama_supplier='(UJI) Pemasok <Gabah> & historis');db.add_all([u,s]);await db.flush()
  for kind,kode in [('kering','GB-DRY-UJI'),('kering','GB-EMPTY'),('basah','GB-WET')]:
   db.add(M.PurchaseBatch(kode_batch=kode,supplier_id=s.id,berat_total_kg=10000,kondisi_gabah=kind,tanggal_pembelian=now_local().date(),waktu_pembelian=now_local(),input_by=u.id,status_batch='baru',no_polisi_truk='UJ 1234 XX',sumber_berat='manual'))
  await db.commit();uid=u.id
 for i in range(5):
  async with pg() as db:await catat_qc_gabah(db,user=await db.get(M.User,uid),kode_batch='GB-DRY-UJI',kadar_air_1=20-i,kadar_air_2=20.5-i,biji_hijau='sedikit',densiti='padat',lamur=None,jumlah_sak_lamur=None)
 c=await _client(pg,ADMIN);await reader.mulai();assert reader._KLIEN is not None
 try:
  req=await request_for(c);yield dict(c=c,uid=uid,request=req,actor=req.state.akun.user.id)
 finally:await reader.tutup();await c.aclose()
def signed(w,p=None,**changes):
 from hmu_identitas.ruang_data import klaim_sesi
 p=p or dict(kode='GB-DRY-UJI',all=True,warehouses=[],source=bridge.SOURCE)
 raw=bridge.b64(json.dumps(p,separators=(',',':')).encode());path='/qc-gabah-kering/detail?baca='+hashlib.sha256(raw.encode()).hexdigest()
 proof={**klaim_sesi(),'actor':w['actor'],'exp':int(time.time())+2,'path':path,'ability':'qc-gabah-kering-detail:baca','contract':1,**changes};enc=bridge.b64(json.dumps(proof,separators=(',',':')).encode())
 return {'x-reader-params':raw,'x-reader-proof':enc,'x-reader-signature':bridge.b64(hmac.new(reader._KUNCI,enc.encode(),hashlib.sha256).digest())}
async def raw(w,**kw):return await reader._KLIEN.get('/api/v1/qc-gabah-kering-detail',headers=signed(w,**kw))
@pytest.mark.parametrize('mean',[None,0,12.345])
async def test_native_projection_parent_mean_and_read_only(pg,world,monkeypatch,mean):
 async with pg() as db:
  b=await db.scalar(select(M.PurchaseBatch).where(M.PurchaseBatch.kode_batch=='GB-DRY-UJI'));b.kadar_air_awal_persen=mean;await db.commit();await db.refresh(b);stored=b.kadar_air_awal_persen
 before=await facts(pg);r=await world['c'].get(URL);assert r.status_code==200 and r.headers.get('x-padiflow-qc-dry-reader')=='laravel-rust'
 with monkeypatch.context() as m:m.setenv('PADIFLOW_QC_GABAH_KERING_DETAIL_RUST','0');old=await world['c'].get(URL)
 assert str(main(r.text))==str(main(old.text));d=await raw(world);assert d.status_code==200,d.text;assert d.json()['read_only'] is True and d.json()['isolation']=='repeatable read'
 data=bridge.decode(d.json(),'GB-DRY-UJI');assert data['qc_detail']['air']==stored and len(data['k']['rounds'])==5
 assert await facts(pg)==before
@pytest.mark.parametrize('n',[1,5])
async def test_history_not_truncated_and_old_null_metadata(pg,world,monkeypatch,n):
 async with pg() as db:
  q=await db.scalar(select(M.PurchaseBatchQc));rows=(await db.scalars(select(M.PurchaseBatchQcSample).order_by(M.PurchaseBatchQcSample.id))).all()
  if n==1:
   for row in rows[1:]:await db.delete(row)
  else:
   for i in range(6,n+1):db.add(M.PurchaseBatchQcSample(purchase_batch_qc_id=q.id,nomor_sampel=i,kadar_air_1=0,kadar_air_2=0,biji_hijau='sedikit',densiti='padat',created_at=now_local()-timedelta(days=i),input_by=world['uid']))
  q.ditutup_pada=now_local();q.ditutup_by=None;await db.commit()
 r=await world['c'].get(URL);assert r.headers.get('x-padiflow-qc-dry-reader')=='laravel-rust'
 with monkeypatch.context() as m:m.setenv('PADIFLOW_QC_GABAH_KERING_DETAIL_RUST','0');old=await world['c'].get(URL)
 assert str(main(r.text))==str(main(old.text));assert len(main(r.text).select('.qc-history-round'))==n
 assert 'Ditutup lebih awal' in main(r.text).get_text()
@pytest.mark.parametrize('bad',['company','space','actor','ability','expired','source','warehouses','scope','parent','signature'])
async def test_signed_endpoint_denies_untrusted_scope(pg,world,bad):
 before=await facts(pg);p=dict(kode='GB-DRY-UJI',all=True,warehouses=[],source=bridge.SOURCE);changes={}
 if bad=='company':changes['company_id']=999999
 if bad=='space':changes['ruang_id']='00000000-0000-4000-8000-000000000999'
 if bad=='actor':changes['actor']=0
 if bad=='ability':changes['ability']='pelanggan-kledo:baca'
 if bad=='expired':changes['exp']=int(time.time())-1
 if bad=='source':p['source']='wrong'
 if bad=='warehouses':p.update(all=False,warehouses=[1,1])
 if bad=='scope':p.update(all=False,warehouses=[])
 if bad=='parent':p['kode']='GB-WET'
 h=signed(world,p,**changes)
 if bad=='signature':h['x-reader-signature']='wrong'
 r=await reader._KLIEN.get('/api/v1/qc-gabah-kering-detail',headers=h);assert r.status_code==(404 if bad in ('scope','parent') else 403),r.text
 assert await facts(pg)==before
@pytest.mark.parametrize('role,warehouse,allowed',[(ADMIN,None,True),(OPERATOR,'Gudang 1',True),(OPERATOR,'Gudang 2',False)])
async def test_same_permission_and_client_tenant_is_ignored(pg,world,monkeypatch,role,warehouse,allowed):
 c=await _client(pg,role,warehouse)
 try:
  r=await c.get(URL,headers={'X-HMU-Company':'999999','X-HMU-Actor':'1'});assert r.status_code==(200 if allowed else 403)
  with monkeypatch.context() as m:m.setenv('PADIFLOW_QC_GABAH_KERING_DETAIL_RUST','0');old=await c.get(URL)
  assert old.status_code==r.status_code
  if allowed:assert r.headers.get('x-padiflow-qc-dry-reader')=='laravel-rust' and str(main(r.text))==str(main(old.text))
 finally:await c.aclose()
@pytest.mark.parametrize('failure',['flag','source','offline','old_reader','timeout','dto','too_large','ui_flag','seed_size'])
async def test_complete_native_fallback_without_write(pg,world,monkeypatch,failure):
 before=await facts(pg)
 with monkeypatch.context() as m:
  if failure=='flag':m.setenv('PADIFLOW_QC_GABAH_KERING_DETAIL_RUST','0')
  elif failure=='ui_flag':m.setenv('PADIFLOW_QC_GABAH_KERING_REACT','0')
  elif failure=='seed_size':m.setattr(view,'MAX_SEED',1)
  elif failure=='source':m.setattr(bridge,'source_ok',lambda:False)
  elif failure=='offline':m.setattr(reader,'_PROSES',None)
  else:
   original=reader._KLIEN.get
   async def fake(path,**kw):
    if path!='/api/v1/qc-gabah-kering-detail':return await original(path,**kw)
    if failure=='timeout':raise httpx.ReadTimeout('synthetic')
    return httpx.Response(404 if failure=='old_reader' else 200,json={} if failure=='dto' else None,content=b' '*(16*1024*1024+1) if failure=='too_large' else None)
   m.setattr(reader._KLIEN,'get',fake)
  r=await world['c'].get(URL);assert r.status_code==200;assert len(main(r.text).select('.qc-history-round'))==5
  assert '18,25%' in main(r.text).get_text() and 'Lamur' not in main(r.text).get_text()
  if failure in ('ui_flag','seed_size'):assert not main(r.text).get('data-qc-dry-seed')
  elif failure not in ('flag',):assert not r.headers.get('x-padiflow-qc-dry-reader')
 assert await facts(pg)==before
async def test_empty_invalid_and_other_categories_keep_original_routes(pg,world):
 for path in ['/riwayat-qc/gabah-kering/GB-EMPTY','/riwayat-qc/gabah-kering/GB-WET','/riwayat-qc/gabah-kering/GB-NONE']:
  assert (await world['c'].get(path)).status_code==404
 r=await world['c'].get('/riwayat-qc/gabah-basah');assert r.status_code==200 and not BeautifulSoup(r.text,'html.parser').select('[data-qc-dry-seed]')
async def test_decoder_rejects_mixed_partial_and_unordered(pg,world):
 d=(await raw(world)).json()
 for case in ('count','mean_mix','id','order','parent','readonly','extra'):
  x=copy.deepcopy(d)
  if case=='count':x['count']=0
  if case=='mean_mix':x['rows'][1]['parent']['kadar_air_awal_persen']=30
  if case=='id':x['rows'][1]['sample']['id']=x['rows'][0]['sample']['id']
  if case=='order':x['rows'].reverse()
  if case=='parent':x['rows'][0]['sample']['purchase_batch_qc_id']=999
  if case=='readonly':x['read_only']=False
  if case=='extra':x['extra']=True
  with pytest.raises((ValueError,TypeError,KeyError)):bridge.decode(x,'GB-DRY-UJI')

def canonical_part(node):
 from bs4 import NavigableString
 if isinstance(node,NavigableString):return ' '.join(str(node).split()) or None
 attrs={k:v for k,v in node.attrs.items() if not k.startswith('data-qc-dry-') and k!='style'}
 return [node.name,attrs,[x for child in node.children if (x:=canonical_part(child)) is not None]]
@pytest.mark.parametrize('width',[375,390,1280])
@pytest.mark.parametrize('role',[ADMIN,OPERATOR])
async def test_real_webkit_complete_native_dom_typography_and_navigation(pg,world,monkeypatch,tmp_path,width,role):
 from playwright.async_api import expect
 c=await _client(pg,role,'Gudang 1');before=await facts(pg);out=Path(os.environ.get('BUKTI_QC_REACT',str(tmp_path)));out.mkdir(parents=True,exist_ok=True)
 bundle=Path(__file__).parents[2]/'frontend/riwayat-navigasi/dist/riwayat-nav.js';label=('operator' if role==OPERATOR else 'admin')+'-'+str(width)
 try:
  async with browser(c,width) as page:
   page.set_default_timeout(12000)
   async def delayed(route):await route.fulfill(status=200,content_type='application/javascript',body='/* synthetic late module */')
   await page.route('**/riwayat-ui/**',delayed)
   await page.goto(page.fixture_base+'/riwayat-qc/gabah-kering',wait_until='domcontentloaded');await page.locator('[data-dl-row]').first.wait_for()
   await page.locator('[data-dl-row] a[href^="/riwayat-qc/gabah-kering/GB-DRY-UJI"]').first.click();root=page.locator('[data-riwayat-qc][data-qc-ref="GB-DRY-UJI"]');await expect(root).to_contain_text('5 putaran');await expect(root.locator('[data-qc-dry-part]')).to_have_count(4)
   await expect(root.locator('#qc-putaran')).to_have_value('5');await root.locator('#qc-putaran').evaluate('(e)=>window.__dryPicker=e');await page.locator('#qc-tab-ringkasan').click()
   def dom(html):return [canonical_part(e) for e in main(html).select('[data-qc-dry-part]')]
   native=dom(await page.content())
   async def shape():
    await page.evaluate('document.fonts.ready');await root.locator('#qc-panel-ringkasan').scroll_into_view_if_needed()
    return await root.locator('#qc-panel-ringkasan').evaluate("""r=>{const b=r.getBoundingClientRect();return Array.from(r.querySelectorAll('h2,p,dd,dt,a,strong,span'),e=>{const x=e.getBoundingClientRect(),s=getComputedStyle(e);return {tag:e.tagName,text:e.textContent,rect:[x.x-b.x,x.y-b.y,x.width,x.height],font:s.font,padding:s.padding,color:s.color,background:s.backgroundColor}})}""")
   old_shape=await shape();old_png=await root.locator('#qc-panel-ringkasan').screenshot();(out/(label+'-native.png')).write_bytes(old_png)
   await page.add_script_tag(content=bundle.read_text(),type='module');await expect(root.locator('[data-qc-dry-react="1"]')).to_have_count(4)
   assert dom(await page.content())==native,'Canonical four-panel structure, text or links changed'
   assert await root.locator('#qc-putaran').evaluate('(e)=>window.__dryPicker===e')
   new_shape=await shape();new_png=await root.locator('#qc-panel-ringkasan').screenshot();(out/(label+'-react.png')).write_bytes(new_png)
   (out/(label+'-visual.json')).write_text(json.dumps(dict(native=old_shape,react=new_shape,png_equal=old_png==new_png,dom_equal=True),indent=2))
   assert old_shape==new_shape,'Typography or layout changed'
   for tab in ('putaran','perhitungan','asal','ringkasan'):await page.locator('#qc-tab-'+tab).click();await expect(page.locator('#qc-panel-'+tab)).to_be_visible()
   await page.locator('#qc-tab-putaran').click()
   for n in ('1','3','5'):
    await root.locator('#qc-putaran').select_option(n);await root.get_by_role('button',name='Tampilkan',exact=True).click();await expect(root.locator('.qc-history-round:visible')).to_have_attribute('data-posisi',n)
   await page.locator('#qc-tab-ringkasan').focus();await page.keyboard.press('End');await expect(page.locator('#qc-tab-asal')).to_be_focused()
   await page.unroute('**/riwayat-ui/**',delayed);await page.reload(wait_until='domcontentloaded');await expect(root.locator('[data-qc-dry-react="1"]')).to_have_count(4)
   assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
   await root.locator('.riwayat-detail__back').click();await page.locator('[data-dl-row]').first.wait_for();assert not await page.locator('[data-qc-dry-react="1"]').count()
  assert await facts(pg)==before
 finally:await c.aclose()
@pytest.mark.parametrize('failure',['bad_seed','missing_bundle','no_js'])
async def test_browser_native_fallback_canonical_url(pg,world,monkeypatch,failure):
 from playwright.async_api import expect
 original=view.siapkan
 def bad(req,name,ctx):
  original(req,name,ctx)
  if 'QC_DRY_SEED' in ctx:ctx['QC_DRY_SEED']['context']='wrong-session'
 if failure=='bad_seed':monkeypatch.setattr(view,'siapkan',bad)
 async with browser(world['c'],390) as holder:
  page=holder;extra=None
  try:
   if failure=='missing_bundle':await page.route('**/riwayat-ui/**',lambda r:r.abort())
   if failure=='no_js':
    from urllib.parse import urlsplit
    extra=await holder.context.browser.new_context(viewport={'width':390,'height':1000},java_script_enabled=False);await extra.add_cookies([dict(name=x.name,value=x.value,url=holder.fixture_base) for x in world['c'].cookies.jar]);page=await extra.new_page()
    await page.route('**/*',lambda r:r.continue_() if urlsplit(r.request.url).netloc==urlsplit(holder.fixture_base).netloc else r.abort())
   r=await page.goto(holder.fixture_base+URL+'?daftar_batas=20&daftar_halaman=1&daftar_cari=&tab_qc=putaran&putaran=2',wait_until='domcontentloaded');assert r.status==200
   root=page.locator('[data-riwayat-qc][data-qc-ref="GB-DRY-UJI"]');await expect(root.locator('.qc-history-round')).to_have_count(5);await expect(root.locator('.qc-history-round:visible')).to_have_attribute('data-posisi','2')
   assert not await root.locator('[data-qc-dry-react="1"]').count();await expect(root.locator('#qc-putaran')).to_have_value('2')
  finally:
   if extra:await extra.close()

async def test_jasa_priority_supplier_closure_actor_reason_and_source_link(pg,world,monkeypatch):
 async with pg() as db:
  customer=M.Pelanggan(nama_pelanggan='(UJI) Pemilik jasa <A> & B');db.add(customer);await db.flush()
  job=M.Jasa(kode='JAS-UJI-QC',pelanggan_id=customer.id);db.add(job);await db.flush()
  b=await db.scalar(select(M.PurchaseBatch).where(M.PurchaseBatch.kode_batch=='GB-DRY-UJI'));b.jasa_id=job.id;b.supplier_id=None
  q=await db.scalar(select(M.PurchaseBatchQc).where(M.PurchaseBatchQc.purchase_batch_id==b.id));q.ditutup_pada=now_local();q.ditutup_by=world['uid']
  for reason in ('Alasan lama','Alasan terakhir <uji> & lengkap'):db.add(M.ActivityLog(table_name='purchase_batch_qc',record_id=q.id,action='UPDATE',field_name='ditutup_pada',changed_by=world['uid'],alasan_perubahan=reason))
  await db.commit()
 before=await facts(pg);r=await world['c'].get(URL);assert r.headers.get('x-padiflow-qc-dry-reader')=='laravel-rust'
 with monkeypatch.context() as m:m.setenv('PADIFLOW_QC_GABAH_KERING_DETAIL_RUST','0');old=await world['c'].get(URL)
 assert str(main(r.text))==str(main(old.text));body=main(r.text).get_text();assert 'Pemilik jasa: JAS-UJI-QC' in body and 'Titipan jasa' in body and 'Alasan terakhir <uji> & lengkap' in body
 assert await facts(pg)==before

async def test_actual_repeatable_read_snapshot_across_metadata_query(pg,world):
 import asyncio
 expected=(await raw(world)).json();assert expected['rows']
 async with pg() as lock:
  await lock.execute(text('LOCK TABLE activity_logs IN ACCESS EXCLUSIVE MODE'))
  task=asyncio.create_task(raw(world))
  try:
   blocked=False
   for _ in range(80):
    async with pg() as observer:blocked=bool(await observer.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE wait_event_type='Lock' AND application_name='padiflow-pelanggan-laravel-rust' AND query LIKE 'SELECT jsonb_build_object(%warehouse%')")))
    if blocked:break
    await asyncio.sleep(.01)
   assert blocked,'Actual metadata query must reach the snapshot barrier'
   async with pg() as update:
    b=await update.scalar(select(M.PurchaseBatch).where(M.PurchaseBatch.kode_batch=='GB-DRY-UJI'));b.kadar_air_awal_persen=77
    q=await update.scalar(select(M.PurchaseBatchQc).where(M.PurchaseBatchQc.purchase_batch_id==b.id));q.ditutup_pada=now_local();q.ditutup_by=world['uid'];await update.commit()
  finally:await lock.rollback()
  response=await task
 assert response.status_code==200,response.text
 assert response.json()==expected,'Parent, samples and closure metadata must come from one snapshot'
 assert (await raw(world)).json()!=expected

async def test_late_module_preserves_picker_focus_selection_and_cached_dom(pg,world):
 from playwright.async_api import expect
 bundle=Path(__file__).parents[2]/'frontend/riwayat-navigasi/dist/riwayat-nav.js';before=await facts(pg)
 async with browser(world['c'],390) as page:
  async def delayed(route):await route.fulfill(status=200,content_type='application/javascript',body='/* late arrival */')
  await page.route('**/riwayat-ui/**',delayed)
  await page.goto(page.fixture_base+URL+'?daftar_batas=20&tab_qc=putaran',wait_until='domcontentloaded');root=page.locator('[data-riwayat-qc][data-qc-ref="GB-DRY-UJI"]');picker=root.locator('#qc-putaran');await picker.select_option('2');await root.get_by_role('button',name='Tampilkan',exact=True).click();await picker.focus();await picker.evaluate('(e)=>window.__picker=e')
  await page.add_script_tag(content=bundle.read_text(),type='module');await expect(root.locator('[data-qc-dry-react="1"]')).to_have_count(4);await expect(picker).to_be_focused();await expect(picker).to_have_value('2');await expect(root.locator('.qc-history-round:visible')).to_have_attribute('data-posisi','2');assert await picker.evaluate('(e)=>window.__picker===e')
  # Existing same-request page cache detaches the exact authorized DOM.
  # No new request, tenant/context or browser storage is introduced here.
  await root.evaluate('(e)=>{window.__dryRoot=e;window.__dryParent=e.parentNode;window.__dryNext=e.nextSibling;e.remove()}')
  await page.wait_for_function('window.__dryRoot.querySelectorAll("[data-qc-dry-react]").length===0')
  await page.evaluate('window.__dryParent.insertBefore(window.__dryRoot,window.__dryNext)')
  await expect(root.locator('[data-qc-dry-react="1"]')).to_have_count(4);await expect(picker).to_have_value('2');await expect(root.locator('.qc-history-round:visible')).to_have_attribute('data-posisi','2')
  await picker.select_option('4');await root.get_by_role('button',name='Tampilkan',exact=True).click();await expect(root.locator('.qc-history-round:visible')).to_have_attribute('data-posisi','4')
 assert await facts(pg)==before

async def test_source_guards_writer_and_other_qc_code_unchanged():
 import ast,inspect
 assert bridge.source_ok()
 r=Path(__file__).parents[2]
 # Exact live #183 paths outside this read package remain byte-identical.
 expected={'app/penggilingan/gudang1/services/qc_gabah.py':'34725070d2062e29bd5ad229aa7d89e05dcc3a2cc07ff9f5ade246716825d7e1'}
 for p,h in expected.items():assert hashlib.sha256((r/p).read_bytes()).hexdigest()==h
 tree=ast.parse(inspect.getsource(view));assert not any(isinstance(n,(ast.AsyncFunctionDef,ast.Await)) for n in ast.walk(tree))

async def test_portal_never_gets_internal_reader_or_react_seed(monkeypatch):
 from starlette.requests import Request
 from app.web.portal.scope import ReadScope
 req=Request({'type':'http','method':'GET','path':URL,'headers':[]});req.state.portal_scope=ReadScope(reader=None,jasa_ids=frozenset(),codes=frozenset(),resources={})
 def never():raise AssertionError('Internal reader must not be entered for Portal')
 monkeypatch.setattr(bridge,'source_ok',never);assert await bridge.baca(req,'GB-DRY-UJI') is None
 context={'jenis':'gabah-kering','k':{'untrusted':'not a data grant'}};view.siapkan(req,'riwayat_qc_detail.html',context);assert 'QC_DRY_SEED' not in context
