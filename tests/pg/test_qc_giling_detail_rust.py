"""Complete QC Giling read: real PG/Rust/React, Native oracle, no production writes."""
import asyncio,copy,hashlib,hmac,json,os,time
from datetime import timedelta
from pathlib import Path
from bs4 import BeautifulSoup
import httpx,pytest,pytest_asyncio
from sqlalchemy import select,text
from app import models as M
from app.database import now_local
from app.services.seed import seed_master
from app.services.mutu_pk import penilaian_dari_log
from app.web import pelanggan_rust as reader,qc_giling_detail_rust as bridge,qc_giling_react as view
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.test_qc_sosoh_detail_rust import request_for
from tests.pg.jeda_writer_browser import browser
from hmu_identitas.peran import SUPERADMIN,ADMIN,OPERATOR
pytestmark=pytest.mark.asyncio
URL='/riwayat-qc/pk-hasil-giling/MG-QC-UJI'
TABLES=('milling_process','milling_qc_logs','milling_process_sources','purchase_batches','drying_lots','drying_lot_batches','silo_storage','finished_goods_stock','byproduct_stock','activity_logs','peristiwa','qc_gabah_kiriman')
async def facts(pg):
 async with pg() as db:return {t:(await db.execute(text(f'SELECT to_jsonb(t) FROM {t} t ORDER BY '+('kunci' if t=='qc_gabah_kiriman' else 'id')))).scalars().all() for t in TABLES}
def main(html):return BeautifulSoup(html,'html.parser').select_one('[data-riwayat-qc]')
def clean(node):
 for e in [node,*node.find_all(True)]:
  for k in list(e.attrs):
   if k.startswith('data-qc-giling-'):del e.attrs[k]
 return node
@pytest_asyncio.fixture
async def world(pg,monkeypatch,tmp_path):
 evidence=Path(os.environ.get('BUKTI_QC_REACT') or tmp_path/'qc-giling');evidence.mkdir(parents=True,exist_ok=True);monkeypatch.setenv('BUKTI_QC_REACT',str(evidence))
 await seed_master()
 async with pg() as db:
  u=M.User(nama='Pencatat <uji> & QC',role=SUPERADMIN,status='aktif');a=M.Supplier(nama_supplier='(UJI) Sumber <A> & langsung');b=M.Supplier(nama_supplier='(UJI) Sumber B lot');db.add_all([u,a,b]);await db.flush();stamp=now_local()
  batches=[]
  for i,sup in enumerate([a,b]):
   batch=M.PurchaseBatch(kode_batch='GB-GILING-'+str(i),supplier_id=sup.id,berat_total_kg=10000,kondisi_gabah='kering',tanggal_pembelian=stamp.date(),waktu_pembelian=stamp,input_by=u.id,status_batch='baru',no_polisi_truk='UJ '+str(i)+' XX',sumber_berat='manual');db.add(batch);await db.flush();batches.append(batch)
  g1=await db.scalar(select(M.Warehouse.id).where(M.Warehouse.kode_fungsi=='g1'));silo=await db.scalar(select(M.Silo).where(M.Silo.warehouse_id==g1).order_by(M.Silo.id))
  proc=M.MillingProcess(kode_proses='MG-QC-UJI',silo_id=silo.id,waktu_mulai=stamp-timedelta(days=6),status='proses',created_by=u.id);empty=M.MillingProcess(kode_proses='MG-QC-EMPTY',silo_id=silo.id,waktu_mulai=stamp,status='selesai',created_by=u.id)
  lot=M.DryingLot(kode_lot='PGR-QC-UJI',created_by=u.id,status='selesai');db.add_all([proc,empty,lot]);await db.flush();db.add(M.DryingLotBatch(drying_lot_id=lot.id,purchase_batch_id=batches[1].id))
  for i,source in enumerate([dict(purchase_batch_id=batches[0].id,tipe_masuk='langsung_kering'),dict(drying_lot_id=lot.id,tipe_masuk='dari_pengeringan')]):
   storage=M.SiloStorage(silo_id=silo.id,tanggal_masuk=stamp,input_by=u.id,status='kosong',**source);db.add(storage);await db.flush()
   db.add(M.MillingProcessSource(milling_process_id=proc.id,silo_storage_id=storage.id,berat_kg=500,**{k:v for k,v in source.items() if k!='tipe_masuk'}))
  for i in range(5):
   db.add(M.MillingQcLog(milling_process_id=proc.id,kadar_air=None if i==1 else 0 if i==0 else 13+i/100,broken_persen=19.95 if i==1 else 20,susut_persen=None if i==2 else 12,butir_kuning=['bersih','sedikit',None,'sedang','lama'][i],gabah='bersih',merang=None if i==3 else 'sedikit',kondisi=['KS','KL','MIX',None,''][i],catatan_lab='Catatan <b>tetap teks</b> & uji' if i==1 else 'Catatan lebih baru' if i==3 else None,waktu=stamp-timedelta(days=5-i),input_by=u.id))
  await db.commit();uid,pid,bid=u.id,proc.id,batches[1].id
 c=await _client(pg,ADMIN);await reader.mulai();assert reader._KLIEN is not None
 try:
  req=await request_for(c);yield dict(c=c,uid=uid,pid=pid,bid=bid,request=req,actor=req.state.akun.user.id)
 finally:await reader.tutup();await c.aclose()
def signed(w,p=None,**changes):
 from hmu_identitas.ruang_data import klaim_sesi
 p=p or dict(kode='MG-QC-UJI',all=True,warehouses=[],source=bridge.SOURCE)
 raw=bridge.b64(json.dumps(p,separators=(',',':')).encode());path='/qc-giling/detail?baca='+hashlib.sha256(raw.encode()).hexdigest()
 proof={**klaim_sesi(),'actor':w['actor'],'exp':int(time.time())+2,'path':path,'ability':'qc-giling-detail:baca','contract':1,**changes};enc=bridge.b64(json.dumps(proof,separators=(',',':')).encode())
 return {'x-reader-params':raw,'x-reader-proof':enc,'x-reader-signature':bridge.b64(hmac.new(reader._KUNCI,enc.encode(),hashlib.sha256).digest())}
async def raw(w,**kw):return await reader._KLIEN.get('/api/v1/qc-giling-detail',headers=signed(w,**kw))
async def pair(w,monkeypatch,url=URL):
 a=await w['c'].get(url);assert a.headers.get('x-padiflow-qc-giling-reader')=='laravel-rust',a.text[:200]
 with monkeypatch.context() as m:m.setenv('PADIFLOW_QC_GILING_DETAIL_RUST','0');b=await w['c'].get(url)
 assert a.status_code==b.status_code==200 and str(clean(main(a.text)))==str(clean(main(b.text)))
 return a,b
async def test_complete_detail_all_scores_and_native_four_panel_parity(pg,world,monkeypatch):
 before=await facts(pg);a,_=await pair(world,monkeypatch);d=await raw(world);assert d.status_code==200,d.text;v=d.json();assert v['read_only'] is True and v['isolation']=='repeatable read' and v['count']==5
 async with pg() as db:
  logs=(await db.scalars(select(M.MillingQcLog).where(M.MillingQcLog.milling_process_id==world['pid']).order_by(M.MillingQcLog.waktu,M.MillingQcLog.id))).all()
  actual=bridge.checked_score(v['combined'],5);assert actual==json.loads(json.dumps(penilaian_dari_log(logs)))
  assert [bridge.checked_score(x,1) for x in v['rounds']]==[json.loads(json.dumps(penilaian_dari_log([q]))) for q in logs]
 assert all(x in main(a.text).get_text() for x in ('Ringkasan','Putaran','Perhitungan','Asal & catatan','KS','KL','MIX','Catatan lebih baru','Sumber B lot'))
 assert await facts(pg)==before
@pytest.mark.parametrize('closed,cancelled',[(False,False),(True,True)])
async def test_origins_owner_precedence_historical_source_and_links(pg,world,monkeypatch,closed,cancelled):
 async with pg() as db:
  if cancelled:(await db.get(M.PurchaseBatch,world['bid'])).dibatalkan_pada=now_local()
  proc=await db.get(M.MillingProcess,world['pid'])
  if closed:proc.status='selesai'
  await db.commit()
 before=await facts(pg);a,_=await pair(world,monkeypatch);root=main(a.text);assert ('Sumber B lot' in root.get_text())== (not cancelled);assert ('/riwayat-giling/'+str(world['pid']) if closed else '/proses-aktif/giling/MG-QC-UJI') in str(root)
 async with pg() as db:
  customer=M.Pelanggan(nama_pelanggan='(UJI) Pemilik <A> & jasa');db.add(customer);await db.flush();job=M.Jasa(kode='JAS-QC-UJI',pelanggan_id=customer.id);db.add(job);await db.flush();proc=await db.get(M.MillingProcess,world['pid']);proc.jasa_id=job.id;await db.commit()
 before=await facts(pg);a,_=await pair(world,monkeypatch);root=main(a.text);assert 'Pemilik jasa: JAS-QC-UJI' in root.get_text() and 'Titipan jasa' in root.get_text() and 'Supplier: (UJI)' not in root.get_text();assert await facts(pg)==before
async def test_all_historical_rounds_beyond_old_list_limit(pg,world,monkeypatch):
 async with pg() as db:
  for i in range(5,207):db.add(M.MillingQcLog(milling_process_id=world['pid'],kadar_air=None,broken_persen=None,susut_persen=0,butir_kuning=None,gabah=None,merang=None,waktu=now_local()+timedelta(seconds=i),input_by=world['uid']))
  await db.commit()
 a,_=await pair(world,monkeypatch,URL+'?tab_qc=putaran&putaran=206');assert len(main(a.text).select('.qc-history-round'))==207;assert (await raw(world)).json()['count']==207
@pytest.mark.parametrize('role,warehouse,allowed',[(ADMIN,None,True),(OPERATOR,'Gudang 1',True),(OPERATOR,'Gudang 2',False)])
async def test_native_permissions_and_ignored_user_identity_headers(pg,world,role,warehouse,allowed):
 c=await _client(pg,role,warehouse)
 try:
  a=await c.get(URL,headers={'X-HMU-Company':'999999','X-HMU-Actor':'0'});assert a.status_code==(200 if allowed else 403)
  if allowed:assert a.headers.get('x-padiflow-qc-giling-reader')=='laravel-rust'
 finally:await c.aclose()
@pytest.mark.parametrize('bad',['company','space','actor','ability','expired','source','warehouses','scope','parent','signature'])
async def test_signed_read_denies_forged_scope_without_effect(pg,world,bad):
 before=await facts(pg);p=dict(kode='MG-QC-UJI',all=True,warehouses=[],source=bridge.SOURCE);changes={}
 if bad=='company':changes['company_id']=999999
 if bad=='space':changes['ruang_id']='00000000-0000-4000-8000-000000000999'
 if bad=='actor':changes['actor']=0
 if bad=='ability':changes['ability']='pelanggan-kledo:baca'
 if bad=='expired':changes['exp']=int(time.time())-1
 if bad=='source':p['source']='wrong'
 if bad=='warehouses':p.update(all=False,warehouses=[1,1])
 if bad=='scope':p.update(all=False,warehouses=[])
 if bad=='parent':p['kode']='MG-QC-EMPTY'
 h=signed(world,p,**changes)
 if bad=='signature':h['x-reader-signature']='wrong'
 r=await reader._KLIEN.get('/api/v1/qc-giling-detail',headers=h);assert r.status_code==(404 if bad in ('scope','parent') else 403),r.text;assert await facts(pg)==before
@pytest.mark.parametrize('failure',['flag','source','offline','old_reader','timeout','dto','too_large','ui_flag'])
async def test_complete_native_fallback_read_only(pg,world,monkeypatch,failure):
 before=await facts(pg)
 with monkeypatch.context() as m:
  if failure=='flag':m.setenv('PADIFLOW_QC_GILING_DETAIL_RUST','0')
  elif failure=='ui_flag':m.setenv('PADIFLOW_QC_GILING_REACT','0')
  elif failure=='source':m.setattr(bridge,'source_ok',lambda:False)
  elif failure=='offline':m.setattr(reader,'_PROSES',None)
  else:
   async def fail(*args,**kw):
    if failure=='timeout':raise httpx.ReadTimeout('Synthetic timeout')
    return httpx.Response(404 if failure=='old_reader' else 200,json={'contract':999} if failure=='dto' else None,content=b'x'*(16*1024*1024+1) if failure=='too_large' else None)
   m.setattr(reader._KLIEN,'get',fail)
  a=await world['c'].get(URL);assert a.status_code==200 and len(main(a.text).select('.qc-history-round'))==5
  assert (a.headers.get('x-padiflow-qc-giling-reader')=='laravel-rust')==(failure=='ui_flag')
 assert await facts(pg)==before
async def test_empty_and_unknown_keep_native_404(pg,world):
 for code in ('MG-QC-EMPTY','NOT-FOUND'):
  assert (await world['c'].get('/riwayat-qc/pk-hasil-giling/'+code)).status_code==404
async def test_actual_readonly_repeatable_snapshot(pg,world):
 async with pg() as db:
  c=M.Pelanggan(nama_pelanggan='(UJI) Pemilik snapshot');db.add(c);await db.flush();j=M.Jasa(kode='JAS-SNAP-UJI',pelanggan_id=c.id);db.add(j);await db.flush();p=await db.get(M.MillingProcess,world['pid']);p.jasa_id=j.id;await db.commit();customer=c.id
 expected=(await raw(world)).json()
 async with pg() as lock:
  await lock.execute(text('LOCK TABLE jasa IN ACCESS EXCLUSIVE MODE'));task=asyncio.create_task(raw(world))
  try:
   blocked=False
   for _ in range(100):
    async with pg() as observer:blocked=bool(await observer.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE wait_event_type='Lock' AND application_name='padiflow-pelanggan-laravel-rust' AND query LIKE 'SELECT jsonb_build_object(%warehouse%')")))
    if blocked:break
    await asyncio.sleep(.01)
   assert blocked,'Real metadata query must reach snapshot barrier'
   async with pg() as db:
    q=await db.scalar(select(M.MillingQcLog).where(M.MillingQcLog.milling_process_id==world['pid']).order_by(M.MillingQcLog.id));q.kadar_air=99;(await db.get(M.Pelanggan,customer)).nama_pelanggan='(UJI) Diubah sesudah snapshot';await db.commit()
  finally:await lock.rollback()
  response=await task
 assert response.status_code==200 and response.json()==expected
 assert (await raw(world)).json()!=expected
def canonical(node):
 if getattr(node,'name',None) is None:return ' '.join(str(node).split()) or None
 attrs={k:v for k,v in node.attrs.items() if not k.startswith('data-qc-giling-') and k!='style'}
 return [node.name,attrs,[x for child in node.children if (x:=canonical(child)) is not None]]
@pytest.mark.parametrize('width',[375,390,1280])
@pytest.mark.parametrize('role',[ADMIN,OPERATOR])
async def test_browser_existing_entrypoint_four_parts_dom_and_layout(pg,world,monkeypatch,tmp_path,width,role):
 from playwright.async_api import expect
 c=await _client(pg,role,'Gudang 1');before=await facts(pg);out=Path(os.environ.get('BUKTI_QC_REACT',str(tmp_path)));out.mkdir(parents=True,exist_ok=True)
 bundle=Path(__file__).parents[2]/'frontend/riwayat-navigasi/dist/riwayat-nav.js';label='giling-'+('operator' if role==OPERATOR else 'admin')+'-'+str(width)
 try:
  async with browser(c,width) as page:
   page.set_default_timeout(15000)
   async def delayed(route):await route.fulfill(status=200,content_type='application/javascript',body='/* synthetic late module */')
   await page.route('**/riwayat-ui/**',delayed)
   await page.goto(page.fixture_base+'/riwayat-qc/pk-hasil-giling',wait_until='domcontentloaded');await page.locator('[data-dl-row] a[href^="'+URL+'"]').first.wait_for();await page.locator('[data-dl-row] a[href^="'+URL+'"]').first.click()
   root=page.locator('[data-riwayat-qc][data-qc-ref="MG-QC-UJI"]');await expect(root.locator('[data-qc-giling-part]')).to_have_count(4)
   await root.locator('#qc-putaran').evaluate('(e)=>window.__millingPicker=e')
   def dom(html):return [canonical(e) for e in main(html).select('[data-qc-giling-part]')]
   native=dom(await page.content())
   async def shape():
    await page.evaluate('document.fonts.ready');await root.locator('#qc-panel-ringkasan').scroll_into_view_if_needed()
    return await root.locator('#qc-panel-ringkasan').evaluate("r=>{const b=r.getBoundingClientRect();return Array.from(r.querySelectorAll('h2,p,dd,dt,a,strong,span,small'),e=>{const x=e.getBoundingClientRect(),s=getComputedStyle(e);return {tag:e.tagName,text:e.textContent,rect:[x.x-b.x,x.y-b.y,x.width,x.height],font:s.font,padding:s.padding,color:s.color,background:s.backgroundColor}})}")
   old_shape=await shape();old_png=await root.locator('#qc-panel-ringkasan').screenshot();(out/(label+'-native.png')).write_bytes(old_png)
   await page.add_script_tag(content=bundle.read_text(),type='module');await expect(root.locator('[data-qc-giling-react="1"]')).to_have_count(4)
   assert dom(await page.content())==native
   assert await root.locator('#qc-putaran').evaluate('(e)=>window.__millingPicker===e')
   new_shape=await shape();new_png=await root.locator('#qc-panel-ringkasan').screenshot();(out/(label+'-react.png')).write_bytes(new_png);assert old_shape==new_shape
   (out/(label+'-visual.json')).write_text(json.dumps(dict(dom_equal=True,png_equal=old_png==new_png,native=old_shape,react=new_shape),indent=2))
   for tab in ('putaran','perhitungan','asal','ringkasan'):await page.locator('#qc-tab-'+tab).click();await expect(page.locator('#qc-panel-'+tab)).to_be_visible()
   await page.locator('#qc-tab-putaran').click()
   for n in ('1','3','5'):
    await root.locator('#qc-putaran').select_option(n);await root.get_by_role('button',name='Tampilkan',exact=True).click();await expect(root.locator('.qc-history-round:visible')).to_have_attribute('data-posisi',n)
   await page.unroute('**/riwayat-ui/**',delayed);await page.reload(wait_until='domcontentloaded');await expect(root.locator('[data-qc-giling-react="1"]')).to_have_count(4)
   assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
   await root.locator('.riwayat-detail__back').click();await page.locator('[data-dl-row]').first.wait_for()
  assert await facts(pg)==before
 finally:await c.aclose()
@pytest.mark.parametrize('failure',['wrong_context','missing_bundle','no_js'])
async def test_browser_canonical_fallback(pg,world,monkeypatch,failure):
 from playwright.async_api import expect
 original=view.siapkan
 def bad(req,name,ctx):
  original(req,name,ctx)
  if 'QC_GILING_CONTEXT' in ctx:ctx['QC_GILING_CONTEXT']='wrong-session'
 if failure=='wrong_context':monkeypatch.setattr(view,'siapkan',bad)
 async with browser(world['c'],390) as holder:
  page=holder;extra=None
  try:
   if failure=='missing_bundle':await page.route('**/riwayat-ui/**',lambda r:r.abort())
   if failure=='no_js':
    from urllib.parse import urlsplit
    extra=await holder.context.browser.new_context(viewport={'width':390,'height':1000},java_script_enabled=False);await extra.add_cookies([dict(name=x.name,value=x.value,url=holder.fixture_base) for x in world['c'].cookies.jar]);page=await extra.new_page()
    await page.route('**/*',lambda r:r.continue_() if urlsplit(r.request.url).netloc==urlsplit(holder.fixture_base).netloc else r.abort())
   a=await page.goto(holder.fixture_base+URL+'?daftar_batas=20&tab_qc=putaran&putaran=2',wait_until='domcontentloaded');assert a.status==200
   root=page.locator('[data-riwayat-qc][data-qc-ref="MG-QC-UJI"]');await expect(root.locator('.qc-history-round')).to_have_count(5);await expect(root.locator('.qc-history-round:visible')).to_have_attribute('data-posisi','2')
   assert not await root.locator('[data-qc-giling-react="1"]').count();await expect(root.locator('#qc-putaran')).to_have_value('2')
  finally:
   if extra:await extra.close()

@pytest.mark.parametrize('failure',['mixed_parent','duplicate','order','score_count','score_nan','isolation','partial','reference'])
async def test_nested_contract_damage_uses_complete_native(pg,world,monkeypatch,failure):
 before=await facts(pg);data=(await raw(world)).json()
 if failure=='mixed_parent':data['rows'][1]['parent']['id']+=1
 if failure=='duplicate':data['rows'][1]['qc']['id']=data['rows'][0]['qc']['id']
 if failure=='order':data['rows'][1],data['rows'][0]=data['rows'][0],data['rows'][1]
 if failure=='score_count':data['combined']['n']=True
 if failure=='score_nan':data['combined']['nilai']='nan'
 if failure=='isolation':data['isolation']='read committed'
 if failure=='partial':data['rounds'].pop()
 if failure=='reference':data['rows'][0]['parent']['kode_proses']='OTHER'
 real=reader._KLIEN.get
 async def damaged(url,**kw):
  if url=='/api/v1/qc-giling-detail':return httpx.Response(200,json=data)
  return await real(url,**kw)
 with monkeypatch.context() as m:
  m.setattr(reader._KLIEN,'get',damaged);a=await world['c'].get(URL);assert a.status_code==200 and a.headers.get('x-padiflow-qc-giling-reader') is None
 with monkeypatch.context() as m:m.setenv('PADIFLOW_QC_GILING_DETAIL_RUST','0');b=await world['c'].get(URL)
 assert str(clean(main(a.text)))==str(clean(main(b.text))) and await facts(pg)==before

async def test_late_module_focus_cached_back_and_offline_tabs(pg,world):
 from playwright.async_api import expect
 before=await facts(pg);bundle=Path(__file__).parents[2]/'frontend/riwayat-navigasi/dist/riwayat-nav.js'
 async with browser(world['c'],390) as page:
  async def delayed(route):await route.fulfill(status=200,content_type='application/javascript',body='/* synthetic late module */')
  await page.route('**/riwayat-ui/**',delayed)
  await page.goto(page.fixture_base+URL+'?daftar_batas=20&tab_qc=putaran&putaran=3',wait_until='domcontentloaded')
  root=page.locator('[data-riwayat-qc][data-qc-ref="MG-QC-UJI"]');picker=root.locator('#qc-putaran');await expect(picker).to_have_value('3');await picker.focus();await picker.evaluate('(e)=>window.__millingFocus=e')
  await page.add_script_tag(content=bundle.read_text(),type='module');await expect(root.locator('[data-qc-giling-react="1"]')).to_have_count(4)
  assert await picker.evaluate('(e)=>document.activeElement===e&&window.__millingFocus===e')
  await root.locator('.riwayat-detail__back').click();await page.locator('[data-dl-row]').first.wait_for()
  await page.go_back(wait_until='domcontentloaded');await expect(root.locator('#qc-putaran')).to_have_value('3')
  await expect(root.locator('.qc-history-round:visible')).to_have_attribute('data-posisi','3')
  await page.unroute('**/riwayat-ui/**',delayed)
  await page.reload(wait_until='domcontentloaded');await expect(root.locator('[data-qc-giling-react="1"]')).to_have_count(4)
  await page.context.set_offline(True)
  try:
   for tab in ('perhitungan','asal','putaran'):
    await page.locator('#qc-tab-'+tab).click();await expect(page.locator('#qc-panel-'+tab)).to_be_visible()
   await expect(root.locator('.qc-history-round:visible')).to_have_attribute('data-posisi','3')
  finally:await page.context.set_offline(False)
 assert await facts(pg)==before
