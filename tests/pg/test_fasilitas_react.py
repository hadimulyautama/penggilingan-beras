"""Native app delta only. QA owns ONE allocated PostgreSQL fixture and cleanup.
No CREATE DATABASE, service credentials, worker startup or cross-app requests.
Run per node after corrections; do not rerun passing nodes when scope is unchanged.
"""
import asyncio,json,os,re,time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
import pytest
import uvicorn
from sqlalchemy import select,func
from app.models import Dryer,LiniProduksi,Warehouse,AuditFasilitas
from app.main import app
from app.web import security
from hmu_identitas import peran as P,token
from hmu_identitas.ruang_data import pasang_pagar
from tests.pg.test_pengaturan_usulan import master,klien,cap
from tests.pg.test_qc_berjalan import giling
from tests.pg.test_pengaturan_terpadu import fisik
from tests.pg.test_pengaturan_simpan_terpisah import snapshot
from tests.pg.test_ruang_perusahaan import siapkan,aktifkan,konfigurasi,B
from tests.profil_browser import mesin,konteks
pytestmark=[pytest.mark.asyncio,pytest.mark.skipif(os.getenv('UJI_BROWSER_FASILITAS')!='1',reason='QA allocation and explicit scoped runner required')]

def evidence(name,value):
 out=Path(os.environ['BUKTI_FASILITAS']);out.mkdir(parents=True,exist_ok=True)
 (out/(name+'.json')).write_text(json.dumps(value,indent=2,default=str)+'\n')

async def ids(pg):
 async with pg() as db:
  d=await db.scalar(select(Dryer).order_by(Dryer.id));l=await db.scalar(select(LiniProduksi).where(LiniProduksi.dryer_id==d.id))
  # Null target reproduces the cross-form regression without modifying stock.
  d.target_kadar_air=None
  orphan=Dryer(warehouse_id=d.warehouse_id,nama='Dryer historis QA',kapasitas_kg=250,target_kadar_air=None,status='nonaktif');db.add(orphan)
  await db.commit()
  return d.id,l.id,d.nama,l.nama,orphan.id

@asynccontextmanager
async def browser(c,width,*,javascript=True):
 from playwright.async_api import async_playwright
 server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=0,lifespan='off',log_level='error'));task=asyncio.create_task(server.serve())
 try:
  for _ in range(500):
   if task.done():task.result()
   if server.started:break
   await asyncio.sleep(.01)
  assert server.started
  port=server.servers[0].sockets[0].getsockname()[1];base=f'http://127.0.0.1:{port}'
  async with async_playwright() as pw:
   b=await mesin(pw).launch();ctx=await b.new_context(**konteks(pw,width,1000),java_script_enabled=javascript,service_workers='block')
   await ctx.add_cookies([dict(name=x.name,value=x.value,url=base) for x in c.cookies.jar])
   async def fence(route):
    parsed=urlsplit(route.request.url)
    if parsed.scheme!='http' or parsed.netloc!=urlsplit(base).netloc:
     await route.abort();return
    await route.continue_()
   await ctx.route('**/*',fence)
   page=await ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(type(e).__name__))
   try:yield page,base,ctx,errors
   finally:await b.close()
 finally:
  server.should_exit=True;await asyncio.wait_for(task,10)

async def mounted(page):
 await page.locator('[data-fasilitas-react="1"]').wait_for()
 assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')

@pytest.mark.parametrize('width',[390,1280])
async def test_detail_dirty_navigation_native_draft(pg,master,giling,monkeypatch,width):
 monkeypatch.setenv('PADIFLOW_FASILITAS_REACT','1')
 did,lid,dname,lname,orphan_id=await ids(pg);before=await fisik(pg)
 c,aid,uid=await klien(pg,P.SUPERADMIN)
 async with c,browser(c,width) as (page,base,ctx,errors):
  await page.goto(base+f'/pengaturan/dryer/{orphan_id}');await mounted(page)
  assert await page.get_by_role('heading',level=1).inner_text()=='Dryer historis QA'
  await page.locator('.pg-kembali').click();await mounted(page)
  await page.locator(f'.pg-pintu[href="/pengaturan/mesin/{lid}"]').click();await mounted(page)
  field=page.locator('form[action="/pengaturan/alat/dryer/edit"] [name=nama]')
  await field.fill('Draf tetap di pengering')
  beforeid=await page.locator('form[action="/pengaturan/alat/dryer/edit"] [name=dryer_id]').input_value()
  evidence('navigation-pre-back-'+str(width),await field.evaluate('(e)=>({connected:e.isConnected,dirty:e.value!==e.defaultValue,guard_ready:e.closest("[data-fasilitas]").dataset.fasilitasGuardReady==="1",guard_active:!!window.pfPengaturanGuard&&!window.pfPengaturanGuard.signal.aborted})'))
  await page.locator('.pg-kembali').click()
  await page.get_by_role('button',name='Tetap di halaman ini',exact=True).click()
  assert await field.input_value()=='Draf tetap di pengering'
  assert await page.locator('form[action="/pengaturan/alat/dryer/edit"] [name=dryer_id]').input_value()==beforeid
  await page.locator('.pg-kembali').click();await page.get_by_role('button',name='Tinggalkan tanpa menyimpan',exact=True).click()
  await page.wait_for_url('**/pengaturan/mesin');await mounted(page)
  await page.goto(base+'/pengaturan/jenis-proses');await mounted(page)
  await page.goto(base+f'/pengaturan/mesin/{lid}');await mounted(page)
  await page.get_by_text('Hubungan proses & kode',exact=True).click()
  line=page.locator('form[action="/pengaturan/fasilitas"]');await line.locator('[name=nama]').fill('Draf hanya line')
  # Valid HTML input, server-side stale version is rejected before a write.
  async with pg() as db:
   row=await db.get(LiniProduksi,lid);row.versi+=1;await db.commit()
  audit_before=await snapshot(pg)
  await line.get_by_role('button',name='Simpan perubahan',exact=True).click();await page.wait_for_load_state('networkidle');await mounted(page)
  assert await page.get_by_role('alert').count()>=1
  assert await page.locator('form[action="/pengaturan/fasilitas"] [name=nama]').input_value()=='Draf hanya line'
  assert await page.locator('form[action="/pengaturan/alat/dryer/edit"] [name=nama]').input_value()==dname
  assert await page.locator('[name=target_umum]').is_checked()
  assert await snapshot(pg)==audit_before
  assert not errors,errors
  evidence('navigation-'+str(width),{'account_id':aid,'user_id':uid,'dryer_id':did,'line_id':lid,'draft_and_id':'PASS','stale_rejected_without_write':True,'errors':errors})
 assert await fisik(pg)==before

@pytest.mark.parametrize('width',[390,1280])
@pytest.mark.parametrize('failure',['lost','timeout'])
async def test_save_lost_reply_one_token_and_replay(pg,master,giling,monkeypatch,width,failure):
 monkeypatch.setenv('PADIFLOW_FASILITAS_REACT','1')
 did,lid,_,_,_=await ids(pg);stock=await fisik(pg);c,_,_=await klien(pg,P.SUPERADMIN)
 sent=[];status=[]
 async with c,browser(c,width) as (page,base,ctx,errors):
  await page.goto(base+f'/pengaturan/mesin/{lid}');await mounted(page)
  # Same mount hook may be called again by instant navigation; one listener only.
  await page.evaluate('window.pfPengaturanAlat.mount()');await page.evaluate('window.pfPengaturanAlat.mount()')
  form=page.locator('form[action="/pengaturan/alat/dryer/edit"]')
  op=await form.locator('[name=_operasi_alat]').input_value()
  started=time.monotonic()
  async def lost(route):
   from playwright.async_api import Error as BrowserError
   target=urlsplit(route.request.url)
   assert target.scheme=='http' and target.netloc==urlsplit(base).netloc and target.path=='/pengaturan/alat/dryer/edit' and route.request.method=='POST'
   sent.append((route.request.post_data_buffer,route.request.headers['content-type']))
   response=await route.fetch(max_redirects=0);assert response.status==200
   if failure=='timeout':await asyncio.sleep(16) # real 15s AbortController budget, raw server commit already succeeded
   try:await route.abort()
   except BrowserError:pass # client timeout may have already closed the request

  await page.route('**/pengaturan/alat/dryer/edit',lost)
  page.on('request',lambda req:status.append(req.url.rsplit('/',1)[-1]) if '/status-simpan/' in req.url else None)
  await form.locator('[name=nama]').fill('Dryer tersimpan '+str(width))
  await form.get_by_role('button',name='Simpan pengering',exact=True).click()
  await page.get_by_role('button',name='Buka hasil tersimpan',exact=True).wait_for()
  elapsed=time.monotonic()-started
  assert len(sent)==1 and status==[op]
  if failure=='timeout':assert elapsed>=14
  assert await form.locator('[name=_operasi_alat]').input_value()==op
  after=await snapshot(pg)
  # Replay the exact browser payload through the same canonical endpoint.
  replay=await c.post('/pengaturan/alat/dryer/edit',content=sent[0][0],headers={'content-type':sent[0][1],'X-Pengaturan-Alat':'1'})
  assert replay.status_code==200 and replay.json()['status']=='tersimpan'
  assert await snapshot(pg)==after
  async with pg() as db:
   receipts=list((await db.scalars(select(AuditFasilitas).where(AuditFasilitas.objek=='operasi_alat'))).all())
   assert len(receipts)==1 and receipts[0].sesudah['operasi_id']==op
  await page.get_by_role('button',name='Buka hasil tersimpan',exact=True).click();await page.wait_for_load_state('networkidle');await mounted(page)
  fresh=await page.locator('form[action="/pengaturan/alat/dryer/edit"] [name=_operasi_alat]').input_value();assert fresh!=op
  assert await snapshot(pg)==after
  assert not errors,errors
  evidence('reply-'+failure+'-'+str(width),{'operation_id':op,'next_intent_id':fresh,'failure_mode':failure,'seconds_until_status':round(elapsed,2),'browser_post_count':len(sent),'explicit_canonical_replay_count':1,'status_ids':status,'receipt_count':1,'errors':errors})
 assert await fisik(pg)==stock

async def test_scope_roles_and_flag_off(pg,master,monkeypatch):
 monkeypatch.setenv('PADIFLOW_FASILITAS_REACT','1')
 superc,_,_=await klien(pg,P.SUPERADMIN,username='super_fasilitas')
 # Legacy session still valid in scope A; the foreign signed claim is denied before data read.
 room=await siapkan(pg);await aktifkan(pg,room);konfigurasi(monkeypatch,room)
 async with pg() as db:pasang_pagar(db.bind,wajib=True)
 before=await snapshot(pg)
 async with superc:
  assert (await superc.get('/pengaturan/mesin')).status_code==200
  old=superc.cookies.get(security.NAMA_COOKIE);aid,versi=security.baca_token(old)
  bad=token.buat_token(security._kunci(),akun_id=aid,versi=versi,umur_detik=3600,ekstra={'company_id':room.company_id+1,'ruang_id':B})
  superc.cookies.set(security.NAMA_COOKIE,bad)
  response=await superc.get('/pengaturan/mesin',follow_redirects=False);assert response.status_code in (302,303)
  superc.cookies.set(security.NAMA_COOKIE,old)
  monkeypatch.setenv('PADIFLOW_FASILITAS_REACT','0')
  page=await superc.get('/pengaturan/mesin');assert page.status_code==200 and 'id="fasilitas-props"' not in page.text and 'Tambah mesin / line' in page.text
 for role in (P.ADMIN,P.OPERATOR):
  c,_,_=await klien(pg,role,gd='Gudang 1' if role==P.OPERATOR else None,username='fasilitas_'+role)
  async with c:assert (await c.get('/pengaturan/mesin')).status_code==403
 assert await snapshot(pg)==before
 evidence('scope',{'company_id':room.company_id,'room_id':room.ruang_id,'foreign_company_claim':'DENIED','flag_off_native':'PASS','roles':['admin denied','operator denied']})

async def test_no_javascript_save_existing_writer(pg,master,giling,monkeypatch):
 monkeypatch.setenv('PADIFLOW_FASILITAS_REACT','1');did,lid,_,_,_=await ids(pg);before=await fisik(pg)
 c,_,_=await klien(pg,P.SUPERADMIN)
 async with c,browser(c,390,javascript=False) as (page,base,ctx,errors):
  await page.goto(base+f'/pengaturan/mesin/{lid}')
  form=page.locator('form[action="/pengaturan/alat/dryer/edit"]');await form.locator('[name=nama]').fill('Dryer Native tanpa JS')
  await form.get_by_role('button',name='Simpan pengering',exact=True).click();await page.wait_for_load_state('networkidle')
  assert await page.locator('form[action="/pengaturan/alat/dryer/edit"] [name=nama]').input_value()=='Dryer Native tanpa JS'
  assert await page.get_by_role('status').count()>=1
  assert not errors
 assert await fisik(pg)==before
 evidence('no-js',{'native_form_save':'PASS','writer':'canonical existing','stock_changed':False})


async def test_cached_get_opens_new_intent(pg,master,giling,monkeypatch):
 """Prove cached DOM before revalidation, with real Back/link and no forced action."""
 monkeypatch.setenv('PADIFLOW_FASILITAS_REACT','1');did,lid,_,_,_=await ids(pg)
 c,_,_=await klien(pg,P.SUPERADMIN);stock=await fisik(pg)
 async with c,browser(c,390) as (page,base,ctx,errors):
  await page.goto(base+'/pengaturan/mesin');await mounted(page)
  link=f'.pg-pintu[href="/pengaturan/mesin/{lid}"]'
  await page.locator(link).click();await mounted(page);await page.wait_for_load_state('networkidle')
  first=await page.locator('form[action="/pengaturan/alat/dryer/edit"] [name=_operasi_alat]').input_value()
  await page.locator('.pg-kembali').click();await mounted(page);await page.wait_for_load_state('networkidle')
  release=asyncio.Event();requested=asyncio.Event()
  async def revalidation(route):
   target=urlsplit(route.request.url)
   assert target.scheme=='http' and target.netloc==urlsplit(base).netloc and route.request.method=='GET'
   requested.set();await release.wait();await route.continue_()
  await page.route('**/pengaturan/mesin/'+str(lid),revalidation)
  try:
   await page.locator(link).click()
   await page.locator('form[action="/pengaturan/alat/dryer/edit"] [name=dryer_id][value="'+str(did)+'"]').wait_for(state='attached')
   await page.locator('form[action="/pengaturan/alat/dryer/edit"] [name=nama]').wait_for(state='visible')
   await mounted(page);await asyncio.wait_for(requested.wait(),10)
   # The network response is still held, so this detail can only be the cache.
   assert not release.is_set()
   form=page.locator('form[action="/pengaturan/alat/dryer/edit"]')
   second=await form.locator('[name=_operasi_alat]').input_value();assert second!=first
   await form.locator('[name=nama]').fill('Draf sesudah cache')
   async with page.expect_response(lambda r:r.url==base+'/pengaturan/mesin/'+str(lid) and r.request.method=='GET') as awaited:
    release.set()
   refreshed=await awaited.value
   assert refreshed.status==200
   await refreshed.finished()
   await page.evaluate("()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done(true))))")
   await page.wait_for_load_state('networkidle')
   assert await form.locator('[name=nama]').input_value()=='Draf sesudah cache'
   assert await form.locator('[name=_operasi_alat]').input_value()==second
   await page.locator('.pg-kembali').click();await page.get_by_role('button',name='Tetap di halaman ini',exact=True).click()
   assert await form.locator('[name=nama]').input_value()=='Draf sesudah cache'
   assert not errors
   evidence('cached-get',{'distinct_operations':2,'cached_detail_before_network':True,'draft_kept_after_revalidation':True,'dirty_back_guard':'PASS','writer_posts':0,'errors':errors})
  finally:release.set()
 assert await fisik(pg)==stock
