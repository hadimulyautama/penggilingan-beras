"""Complete QC PK Luar read: real PG/Rust/React, Native oracle, no production writes."""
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
from app.web import pelanggan_rust as reader,qc_pk_luar_detail_rust as bridge,qc_giling_react as view
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.test_qc_sosoh_detail_rust import request_for
from tests.pg.jeda_writer_browser import browser
from hmu_identitas.peran import SUPERADMIN,ADMIN,OPERATOR
pytestmark=pytest.mark.asyncio
URL='/riwayat-qc/pk-luar/PK-QC-UJI'
TABLES=('pk_purchase_batches','pk_purchase_qc_logs','pk_purchase_verifications','pk_gudang2_intakes','milling_process','silo_storage','finished_goods_stock','byproduct_stock','activity_logs','peristiwa','qc_pk_luar_kiriman','timbangan_transaksi')
async def facts(pg):
 async with pg() as db:return {t:(await db.execute(text(f'SELECT to_jsonb(t) FROM {t} t ORDER BY '+('kunci' if t=='qc_pk_luar_kiriman' else 'id')))).scalars().all() for t in TABLES}
def main(html):return BeautifulSoup(html,'html.parser').select_one('[data-riwayat-qc]')
def clean(node):
 for e in [node,*node.find_all(True)]:
  for k in list(e.attrs):
   if k.startswith('data-qc-giling-'):del e.attrs[k]
 return node
@pytest_asyncio.fixture
async def world(pg,monkeypatch,tmp_path):
 evidence=Path(os.environ.get('BUKTI_QC_REACT') or tmp_path/'qc-pk-luar');evidence.mkdir(parents=True,exist_ok=True);monkeypatch.setenv('BUKTI_QC_REACT',str(evidence))
 await seed_master()
 async with pg() as db:
  u=M.User(nama='Pencatat <uji> & QC',role=SUPERADMIN,status='aktif');sup=M.Supplier(nama_supplier='(UJI) Supplier <PK> & luar');db.add_all([u,sup]);await db.flush();stamp=now_local();wid=await db.scalar(select(M.Warehouse.id).where(M.Warehouse.kode_fungsi=='g2'))
  parents=[]
  for code in ('PK-QC-UJI','PK-QC-EMPTY'):
   b=M.PkPurchaseBatch(kode_batch=code,supplier_id=sup.id,warehouse_id=wid,berat_total_kg=2500,jenis_pk='kl',tanggal_pembelian=stamp.date(),waktu_pembelian=stamp,input_by=u.id,status_batch='diterima',sumber_berat='manual',no_polisi_truk='UJ PK XX');db.add(b);await db.flush();parents.append(b)
  proc=parents[0]
  db.add(M.PkPurchaseVerification(pk_purchase_batch_id=proc.id,kadar_air=99,harga_per_kg=1234,total_biaya=3085000,keputusan='terima'))
  for i in range(5):
   db.add(M.PkPurchaseQcLog(pk_purchase_batch_id=proc.id,kadar_air=None if i==1 else 0 if i==0 else 13+i/100,broken_persen=19.95 if i==1 else 20,susut_persen=None if i==2 else 12,butir_kuning=['bersih','sedikit',None,'sedang','lama'][i],gabah='bersih',merang=None if i==3 else 'sedikit',asal_lama=i==0,catatan_lab='Catatan <b>tetap teks</b> & uji' if i==1 else 'Catatan lebih baru' if i==3 else None,waktu=stamp-timedelta(days=5-i),input_by=None if i==0 else u.id))
  await db.commit();uid,pid,sid=u.id,proc.id,sup.id
 c=await _client(pg,ADMIN);await reader.mulai();assert reader._KLIEN is not None and bridge.source_ok()
 try:
  req=await request_for(c);yield dict(c=c,uid=uid,pid=pid,sid=sid,request=req,actor=req.state.akun.user.id)
 finally:await reader.tutup();await c.aclose()
def signed(w,p=None,**changes):
 from hmu_identitas.ruang_data import klaim_sesi
 p=p or dict(kode='PK-QC-UJI',all=True,warehouses=[],source=bridge.SOURCE)
 raw=bridge.b64(json.dumps(p,separators=(',',':')).encode());path='/qc-pk-luar/detail?baca='+hashlib.sha256(raw.encode()).hexdigest()
 proof={**klaim_sesi(),'actor':w['actor'],'exp':int(time.time())+2,'path':path,'ability':'qc-pk-luar-detail:baca','contract':1,**changes};enc=bridge.b64(json.dumps(proof,separators=(',',':')).encode())
 return {'x-reader-params':raw,'x-reader-proof':enc,'x-reader-signature':bridge.b64(hmac.new(reader._KUNCI,enc.encode(),hashlib.sha256).digest())}
async def raw(w,**kw):return await reader._KLIEN.get('/api/v1/qc-pk-luar-detail',headers=signed(w,**kw))
async def pair(w,monkeypatch,url=URL):
 a=await w['c'].get(url);assert a.headers.get('x-padiflow-qc-pk-luar-reader')=='laravel-rust',a.text[:200]
 with monkeypatch.context() as m:m.setenv('PADIFLOW_QC_PK_LUAR_DETAIL_RUST','0');b=await w['c'].get(url)
 assert a.status_code==b.status_code==200 and str(clean(main(a.text)))==str(clean(main(b.text)))
 return a,b
async def test_complete_detail_all_scores_and_native_four_panel_parity(pg,world,monkeypatch):
 before=await facts(pg);a,_=await pair(world,monkeypatch);d=await raw(world);assert d.status_code==200,d.text;v=d.json();assert v['read_only'] is True and v['isolation']=='repeatable read' and v['count']==5
 async with pg() as db:
  logs=(await db.scalars(select(M.PkPurchaseQcLog).where(M.PkPurchaseQcLog.pk_purchase_batch_id==world['pid']).order_by(M.PkPurchaseQcLog.waktu,M.PkPurchaseQcLog.id))).all()
  actual=bridge.checked_score(v['combined'],5);assert actual==json.loads(json.dumps(penilaian_dari_log(logs)))
  assert [bridge.checked_score(x,1) for x in v['rounds']]==[json.loads(json.dumps(penilaian_dari_log([q]))) for q in logs]
 assert all(x in main(a.text).get_text() for x in ('Ringkasan','Putaran','Perhitungan','Asal & catatan','Catatan lebih baru','Supplier: (UJI) Supplier','Hasil QC lama yang masih tersimpan'))
 assert await facts(pg)==before
@pytest.mark.parametrize('kind',['ks','kl','campuran','semi_ks',None])
async def test_supplier_stored_classification_and_canonical_origin(pg,world,monkeypatch,kind):
 from tests.pg.test_pk_rejection import _tiket
 async with pg() as db:
  batch=await db.get(M.PkPurchaseBatch,world['pid']);batch.jenis_pk=kind;batch.timbangan_transaksi_id=await _tiket(db,'MSK-PK-READ-UJI',nopol='UJ PK XX',t1=5500,netto=2500,kosong=3000,supplier_id=world['sid']);await db.commit();tid=batch.timbangan_transaksi_id
 before=await facts(pg);a,_=await pair(world,monkeypatch);d=(await raw(world)).json()
 assert d['rows'][0]['parent']['jenis_pk']==kind and '/barang-masuk/'+str(tid) in str(main(a.text)) and 'Supplier: (UJI) Supplier' in main(a.text).get_text()
 assert await facts(pg)==before
async def test_owner_precedence_no_invented_supplier_or_metadata(pg,world,monkeypatch):
 async with pg() as db:
  c=M.Pelanggan(nama_pelanggan='(UJI) Pemilik <PK> & jasa');db.add(c);await db.flush();job=M.Jasa(kode='JAS-PK-QC-UJI',pelanggan_id=c.id);db.add(job);await db.flush();b=await db.get(M.PkPurchaseBatch,world['pid']);b.supplier_id=None;b.jasa_id=job.id;b.no_polisi_truk=None;b.jenis_pk=None;await db.commit()
 before=await facts(pg);a,_=await pair(world,monkeypatch);root=main(a.text);assert 'Pemilik jasa: JAS-PK-QC-UJI' in root.get_text() and 'Titipan jasa' in root.get_text() and 'Supplier: (UJI)' not in root.get_text();assert 'Tautan penerimaan belum tersedia' in root.get_text();assert await facts(pg)==before
async def test_cancelled_keeps_native_404(pg,world):
 async with pg() as db:await db.execute(text("UPDATE pk_purchase_batches SET dibatalkan_pada=now() WHERE id=:id"),dict(id=world['pid']));await db.commit()
 before=await facts(pg);assert (await world['c'].get(URL)).status_code==404;assert await facts(pg)==before
async def test_all_historical_rounds_beyond_old_list_limit(pg,world,monkeypatch):
 async with pg() as db:
  for i in range(5,207):db.add(M.PkPurchaseQcLog(pk_purchase_batch_id=world['pid'],kadar_air=None,broken_persen=None,susut_persen=0,butir_kuning=None,gabah=None,merang=None,waktu=now_local()+timedelta(seconds=i),input_by=world['uid']))
  await db.commit()
 a,_=await pair(world,monkeypatch,URL+'?tab_qc=putaran&putaran=206');assert len(main(a.text).select('.qc-history-round'))==207;assert (await raw(world)).json()['count']==207
@pytest.mark.parametrize('role,warehouse,allowed',[(ADMIN,None,True),(OPERATOR,'Gudang 2',True),(OPERATOR,'Gudang 1',False)])
async def test_native_permissions_and_ignored_user_identity_headers(pg,world,role,warehouse,allowed):
 c=await _client(pg,role,warehouse)
 try:
  a=await c.get(URL,headers={'X-HMU-Company':'999999','X-HMU-Actor':'0'});assert a.status_code==(200 if allowed else 403)
  if allowed:assert a.headers.get('x-padiflow-qc-pk-luar-reader')=='laravel-rust'
 finally:await c.aclose()
@pytest.mark.parametrize('bad',['company','space','actor','ability','expired','source','warehouses','scope','parent','signature'])
async def test_signed_read_denies_forged_scope_without_effect(pg,world,bad):
 before=await facts(pg);p=dict(kode='PK-QC-UJI',all=True,warehouses=[],source=bridge.SOURCE);changes={}
 if bad=='company':changes['company_id']=999999
 if bad=='space':changes['ruang_id']='00000000-0000-4000-8000-000000000999'
 if bad=='actor':changes['actor']=0
 if bad=='ability':changes['ability']='pelanggan-kledo:baca'
 if bad=='expired':changes['exp']=int(time.time())-1
 if bad=='source':p['source']='wrong'
 if bad=='warehouses':p.update(all=False,warehouses=[1,1])
 if bad=='scope':p.update(all=False,warehouses=[])
 if bad=='parent':p['kode']='PK-QC-EMPTY'
 h=signed(world,p,**changes)
 if bad=='signature':h['x-reader-signature']='wrong'
 r=await reader._KLIEN.get('/api/v1/qc-pk-luar-detail',headers=h);assert r.status_code==(404 if bad in ('scope','parent') else 403),r.text;assert await facts(pg)==before
@pytest.mark.parametrize('failure',['flag','source','offline','old_reader','timeout','dto','too_large','ui_flag'])
async def test_complete_native_fallback_read_only(pg,world,monkeypatch,failure):
 before=await facts(pg)
 with monkeypatch.context() as m:
  if failure=='flag':m.setenv('PADIFLOW_QC_PK_LUAR_DETAIL_RUST','0')
  elif failure=='ui_flag':m.setenv('PADIFLOW_QC_PK_LUAR_REACT','0')
  elif failure=='source':m.setattr(bridge,'source_ok',lambda:False)
  elif failure=='offline':m.setattr(reader,'_PROSES',None)
  else:
   async def fail(*args,**kw):
    if failure=='timeout':raise httpx.ReadTimeout('Synthetic timeout')
    return httpx.Response(404 if failure=='old_reader' else 200,json={'contract':999} if failure=='dto' else None,content=b'x'*(16*1024*1024+1) if failure=='too_large' else None)
   m.setattr(reader._KLIEN,'get',fail)
  a=await world['c'].get(URL);assert a.status_code==200 and len(main(a.text).select('.qc-history-round'))==5
  assert (a.headers.get('x-padiflow-qc-pk-luar-reader')=='laravel-rust')==(failure=='ui_flag')
 assert await facts(pg)==before
async def test_empty_and_unknown_keep_native_404(pg,world):
 for code in ('PK-QC-EMPTY','NOT-FOUND'):
  assert (await world['c'].get('/riwayat-qc/pk-luar/'+code)).status_code==404
async def test_actual_readonly_repeatable_snapshot(pg,world):
 async with pg() as db:
  c=M.Pelanggan(nama_pelanggan='(UJI) Pemilik snapshot');db.add(c);await db.flush();j=M.Jasa(kode='JAS-SNAP-UJI',pelanggan_id=c.id);db.add(j);await db.flush();p=await db.get(M.PkPurchaseBatch,world['pid']);p.supplier_id=None;p.jasa_id=j.id;await db.commit();customer=c.id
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
    q=await db.scalar(select(M.PkPurchaseQcLog).where(M.PkPurchaseQcLog.pk_purchase_batch_id==world['pid']).order_by(M.PkPurchaseQcLog.id));q.kadar_air=99;(await db.get(M.Pelanggan,customer)).nama_pelanggan='(UJI) Diubah sesudah snapshot';await db.commit()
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
 c=await _client(pg,role,'Gudang 2');before=await facts(pg);out=Path(os.environ.get('BUKTI_QC_REACT',str(tmp_path)));out.mkdir(parents=True,exist_ok=True)
 bundle=Path(__file__).parents[2]/'frontend/riwayat-navigasi/dist/riwayat-nav.js';label='giling-'+('operator' if role==OPERATOR else 'admin')+'-'+str(width)
 try:
  async with browser(c,width) as page:
   page.set_default_timeout(15000)
   async def delayed(route):await route.fulfill(status=200,content_type='application/javascript',body='/* synthetic late module */')
   await page.route('**/riwayat-ui/**',delayed)
   await page.goto(page.fixture_base+'/riwayat-qc/pk-luar',wait_until='domcontentloaded');await page.locator('[data-dl-row] a[href^="'+URL+'"]').first.wait_for();await page.locator('[data-dl-row] a[href^="'+URL+'"]').first.click()
   root=page.locator('[data-riwayat-qc][data-qc-ref="PK-QC-UJI"]');await expect(root.locator('[data-qc-giling-part]')).to_have_count(4)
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
   root=page.locator('[data-riwayat-qc][data-qc-ref="PK-QC-UJI"]');await expect(root.locator('.qc-history-round')).to_have_count(5);await expect(root.locator('.qc-history-round:visible')).to_have_attribute('data-posisi','2')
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
 if failure=='reference':data['rows'][0]['parent']['kode_batch']='OTHER'
 real=reader._KLIEN.get
 async def damaged(url,**kw):
  if url=='/api/v1/qc-pk-luar-detail':return httpx.Response(200,json=data)
  return await real(url,**kw)
 with monkeypatch.context() as m:
  m.setattr(reader._KLIEN,'get',damaged);a=await world['c'].get(URL);assert a.status_code==200 and a.headers.get('x-padiflow-qc-pk-luar-reader') is None
 with monkeypatch.context() as m:m.setenv('PADIFLOW_QC_PK_LUAR_DETAIL_RUST','0');b=await world['c'].get(URL)
 assert str(clean(main(a.text)))==str(clean(main(b.text))) and await facts(pg)==before

async def test_late_module_focus_cached_back_and_offline_tabs(pg,world):
 from playwright.async_api import expect
 before=await facts(pg);bundle=Path(__file__).parents[2]/'frontend/riwayat-navigasi/dist/riwayat-nav.js'
 async with browser(world['c'],390) as page:
  async def delayed(route):await route.fulfill(status=200,content_type='application/javascript',body='/* synthetic late module */')
  await page.route('**/riwayat-ui/**',delayed)
  await page.goto(page.fixture_base+URL+'?daftar_batas=20&tab_qc=putaran&putaran=3',wait_until='domcontentloaded')
  root=page.locator('[data-riwayat-qc][data-qc-ref="PK-QC-UJI"]');picker=root.locator('#qc-putaran');await expect(picker).to_have_value('3');await picker.focus();await picker.evaluate('(e)=>window.__millingFocus=e')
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

async def test_existing_list_reader_filter_page_and_origin_link_remain_rust(pg,world,monkeypatch):
 before=await facts(pg);url='/riwayat-qc/pk-luar?batas=10&cari=PK-QC-UJI&halaman=1'
 a=await world['c'].get(url);assert a.status_code==200 and a.headers.get('x-padiflow-qc-reader')=='laravel-rust'
 with monkeypatch.context() as m:m.setenv('PADIFLOW_RUST_QC','0');b=await world['c'].get(url)
 def rows(html):return str(BeautifulSoup(html,'html.parser').select_one('[data-daftar-page]'))
 assert rows(a.text)==rows(b.text)
 root=BeautifulSoup(a.text,'html.parser');href=root.select_one('[data-dl-row] a')['href'];assert 'kembali_qc=' in href
 await pair(world,monkeypatch,href);assert await facts(pg)==before

async def test_metadata_damage_uses_whole_native(pg,world,monkeypatch):
 data=(await raw(world)).json();data['suppliers']=['Supplier: unrelated synthetic source'];real=reader._KLIEN.get
 async def damaged(url,**kw):return httpx.Response(200,json=data) if url=='/api/v1/qc-pk-luar-detail' else await real(url,**kw)
 with monkeypatch.context() as m:
  m.setattr(reader._KLIEN,'get',damaged);a=await world['c'].get(URL);assert a.status_code==200 and 'x-padiflow-qc-pk-luar-reader' not in a.headers
 with monkeypatch.context() as m:m.setenv('PADIFLOW_QC_PK_LUAR_DETAIL_RUST','0');b=await world['c'].get(URL)
 assert str(clean(main(a.text)))==str(clean(main(b.text)))

async def test_portal_never_dispatches_new_reader(pg,world,monkeypatch):
 from app.web.portal import scope
 async def forbidden(*a,**kw):raise AssertionError('No new reader for portal')
 monkeypatch.setattr(scope,'is_customer_read',lambda request:True);monkeypatch.setattr(reader._KLIEN,'get',forbidden)
 assert await bridge.baca(world['request'],'PK-QC-UJI') is None

async def test_browser_existing_catat_rust_then_complete_detail_and_replay(pg,world):
 from app.web import jeda_kondisi_rust as writer,qc_pk_luar_write
 from tests.pg.formulir import cap_formulir
 from playwright.async_api import expect
 assert qc_pk_luar_write.source_ok();world['c'].headers['X-CSRF-Token']=cap_formulir(world['c'])
 await writer.mulai();assert writer.siap_qc_pk_luar()
 protected=lambda rows:{k:v for k,v in rows.items() if k not in ('pk_purchase_qc_logs','pk_purchase_verifications','activity_logs','qc_pk_luar_kiriman')}
 before=protected(await facts(pg))
 try:
  async with browser(world['c'],390) as page:
   await page.goto(page.fixture_base+'/pekerjaan?asal=mutu',wait_until='networkidle')
   link=page.locator('a[href*="buka=qc_pk_luar"][href*="nilai=PK-QC-EMPTY"]').first;await link.wait_for(state='attached')
   if not await link.is_visible():await link.locator('xpath=ancestor::details[1]').locator(':scope > summary').click()
   await link.click();el=page.locator('#lembar[open] [data-name="kode_batch"]');await el.wait_for(state='attached')
   if await el.evaluate('(e)=>e.tagName')=='SELECT':await el.locator('option[value="PK-QC-EMPTY"]').wait_for(state='attached');await el.select_option('PK-QC-EMPTY')
   else:assert await el.input_value()=='PK-QC-EMPTY'
   for field,value in [('kadar_air','13.45'),('broken','2.675'),('penyusutan','1.005'),('catatan_lab','Integrasi <uji> & aman')]:await page.locator('#f_'+field).fill(value)
   for field,value in [('butir_kuning','sedikit'),('gabah','bersih'),('merang','banyak')]:await page.locator('#f_'+field).select_option(value)
   async with page.expect_response(lambda r:'/api/actions/qc-pk-luar' in r.url and r.request.method=='POST') as response:await page.locator('#lembar #simpan').click()
   res=await response.value;assert res.status==200 and res.headers['x-padiflow-writer'].endswith('qc-pk-luar-write-v1');payload=res.request.post_data_json;first=await res.json()
   await page.wait_for_function("!document.querySelector('#lembar').open")
   await page.goto(page.fixture_base+'/riwayat-qc/pk-luar',wait_until='domcontentloaded');await page.locator('[data-dl-row] a[href^="/riwayat-qc/pk-luar/PK-QC-EMPTY"]').first.click()
   root=page.locator('[data-riwayat-qc][data-qc-ref="PK-QC-EMPTY"]');await expect(root.locator('[data-qc-giling-react="1"]')).to_have_count(4)
   await page.locator('#qc-tab-putaran').click();await expect(root).to_contain_text('Integrasi <uji> & aman');assert await root.locator('.qc-history-round').count()==1
   replay=await world['c'].post('/api/actions/qc-pk-luar',json=payload);assert replay.status_code==200 and replay.json()==first
   a=await world['c'].get('/riwayat-qc/pk-luar/PK-QC-EMPTY');assert a.headers.get('x-padiflow-qc-pk-luar-reader')=='laravel-rust' and len(main(a.text).select('.qc-history-round'))==1
   await page.screenshot(path=str(Path(os.environ['BUKTI_QC_REACT'])/'catat-rust-detail-react.png'),full_page=True)
 finally:await writer.tutup()
 assert protected(await facts(pg))==before
 async with pg() as db:
  assert await db.scalar(text("SELECT count(*) FROM qc_pk_luar_kiriman"))==1
  assert await db.scalar(text("SELECT count(*) FROM activity_logs WHERE table_name='pk_purchase_qc_logs'"))==1

async def test_shared_presenter_ignores_other_templates_and_unhashable_context(pg,world):
 from types import SimpleNamespace
 for name in ('stock.html','laporan.html','riwayat_qc_detail.html'):
  for kind in ([],{},None,'gabah-basah','gabah-kering','beras-hasil-sosoh'):
   ctx={'jenis':kind,'PINDAH_KONTEKS':'test','k':{'rounds':[1]}};before=copy.deepcopy(ctx)
   view.siapkan(SimpleNamespace(method='GET',state=SimpleNamespace()),name,ctx);assert ctx==before
