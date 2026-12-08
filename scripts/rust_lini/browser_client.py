import asyncio,json,os,sys
from pathlib import Path
from time import monotonic
from playwright.async_api import async_playwright
async def main():
 root=Path(os.environ['UJI_RUST_OUT']);cfg=json.loads((root/'private/browser.json').read_text());report=[];single=os.environ.get('UJI_LINI_SINGLE')=='1'
 async with async_playwright() as p:
  browser=await getattr(p,sys.argv[1]).launch()
  try:
   # Independent effective-warehouse profiles. Manually changing the view
   # cookie of a live tab correctly trips SESIFORM's scope-change guard.
   for width,kind,view,action in [(w,*entry) for w in (320,390,1440) for entry in [('penggilingan','g1','mulai_giling'),('penyosohan','g2','mulai_penyosohan')]]:
    context=await browser.new_context(viewport=dict(width=width,height=900));await context.add_cookies([dict(name=cfg['cookie_name'],value=cfg['cookie'],url=cfg['origin'])]);page=await context.new_page();errors=[];events=[];stage=['setup']
    trace=root/'evidence'/('lini-transport-'+('single-' if single else 'multi-')+sys.argv[1]+'-'+kind+'-'+str(width)+'.json')
    def record(event,**data):
     events.append(dict(event=event,stage=stage[0],elapsed=monotonic(),**data));trace.write_text(json.dumps(events,indent=2))
    def error(e):
     errors.append(str(e));record('pageerror',message=str(e),url=page.url)
    def response(r):
     if '/api/aliran' in r.url:record('sse-response',status=r.status,url=r.url)
    page.on('pageerror',error);page.on('response',response)
    page.on('requestfailed',lambda r:record('requestfailed',url=r.url,failure=r.failure))
    async def stream_ready(mark):
     # Observe the real stream response before cancelling a document.
     # Keep every pageerror assertion; this is not an error filter or SSE mock.
     for _ in range(200):
      if any(e['event']=='sse-response' and e['status']==200 for e in events[mark:]):return
      await asyncio.sleep(.05)
     raise AssertionError('Native SSE did not establish: '+str(events[mark:]))
    page.on('dialog',lambda d:d.accept())
    await context.add_cookies([dict(name='produksi_lihat',value='operator:'+view,url=cfg['origin'])])
    # A real login flow already has a server-issued double-submit cookie.
    # Signed fixture login alone omits it; prime it before any document or
    # parallel registry frame can be rendered with a different fresh nonce.
    primed=await context.request.get(cfg['origin']+'/api/sesi-formulir')
    assert primed.status==200 and (await primed.json())['aktif'] is True
    assert any(c['name']=='produksi_csrf' and c['value'] for c in await context.cookies())
    confirmed=await context.request.get(cfg['origin']+'/api/sesi-formulir')
    session=await confirmed.json()
    assert confirmed.status==200 and session['aktif'] is True and session['token']
    print(sys.argv[1],width,kind,'open',flush=True)
    await page.request.get(cfg['origin']+'/__fixture/rust')
    mark=len(events);stage[0]='open '+kind
    await page.goto(cfg['origin']+'/pekerjaan?buka='+action,wait_until='domcontentloaded');await stream_ready(mark)
    await page.locator('#lembar').wait_for(state='visible')
    if single:await page.locator('#alat_otomatis_lini_id').wait_for(state='visible')
    else:await page.wait_for_function("document.querySelector('#f_lini_id') && (document.querySelector('#f_lini_id').value!=='' || document.querySelectorAll('#f_lini_id option').length>1)")
    data=await page.evaluate("async k=>{let r=await fetch('/api/actions/lini-produksi?jenis='+k);return {status:r.status,reader:r.headers.get('X-PadiFlow-Lini-Reader'),rows:await r.json()}}",kind)
    assert data['status']==200 and data['reader']=='laravel-rust'
    if single:
     assert len(data['rows'])==1
     assert await page.locator('#f_lini_id').input_value()==str(data['rows'][0]['value'])
     assert data['rows'][0]['label'] in await page.locator('#alat_otomatis_lini_id').inner_text()
    else:
     values=await page.locator('#f_lini_id option').evaluate_all("xs=>xs.filter(x=>x.value).map(x=>Number(x.value))")
     assert values==[r['value'] for r in data['rows']]
     await page.locator('#f_lini_id').select_option(str(data['rows'][0]['value']))
    await page.request.get(cfg['origin']+'/__fixture/native')
    native=await page.evaluate("async k=>{let r=await fetch('/api/actions/lini-produksi?jenis='+k);return {reader:r.headers.get('X-PadiFlow-Lini-Reader'),rows:await r.json()}}",kind)
    assert native['reader']=='native' and native['rows']==data['rows']
    # Refresh and Back use the same real remote field without saving a process.
    await page.request.get(cfg['origin']+'/__fixture/rust')
    mark=len(events);stage[0]='reload '+kind
    await page.reload(wait_until='domcontentloaded');await stream_ready(mark);await page.wait_for_function("document.querySelector('#f_lini_id') && (document.querySelector('#f_lini_id').value!=='' || document.querySelectorAll('#f_lini_id option').length>1)")
    # Native dialogs own one history entry: Back closes the form first.
    # Close explicitly before page navigation, then reopen through its real URL.
    # Do not assume Chromium/WebKit restore the same live modal from bfcache.
    print(sys.argv[1],width,kind,'close then Back',flush=True)
    stage[0]='close '+kind
    await page.evaluate("window.__liniClosePopped=false;window.addEventListener('popstate',()=>window.__liniClosePopped=true,{once:true})")
    await page.keyboard.press('Escape')
    await page.locator('#lembar').wait_for(state='hidden')
    await page.wait_for_function('window.__liniClosePopped===true')
    assert '/pekerjaan' in page.url
    stage[0]='leave via user navigation '+kind
    home=page.locator('a[href="/"]:visible').first
    if not await home.count():await page.locator('#buka-laci').click()
    await page.locator('a[href="/"]:visible').first.click()
    await page.wait_for_url(cfg['origin']+'/')
    await page.locator('[data-halaman-isi=beranda]').wait_for(state='visible')
    stage[0]='back '+kind
    await page.go_back(wait_until='domcontentloaded')
    await page.wait_for_url('**/pekerjaan*')
    # Native Back may restore a scoped snapshot which intentionally refuses
    # hydration. Exercise its advertised reload recovery, never override the
    # guard or reuse the rejected form/snapshot as successful data.
    await page.wait_for_function("document.querySelector('[data-halaman-isi=pekerjaan]') || document.getElementById('sesi-berubah')")
    guarded_back=False
    if await page.locator('#sesi-berubah').count():
     await page.locator('[data-shell-status]').filter(has_text='Konteks sesi atau gudang berubah').wait_for(state='visible')
     assert await page.locator('#f_lini_id').count()==0 and await page.locator('dialog[open]').count()==0
     check=await page.request.get(cfg['origin']+'/api/sesi-formulir');check_data=await check.json()
     assert check.status==200 and check_data['aktif'] is True and check_data['token']
     current=await page.evaluate("()=>{const n=document.getElementById('formulir-sesi');const c=Object.fromEntries(document.cookie.split('; ').map(x=>[x.slice(0,x.indexOf('=')),x.slice(x.indexOf('=')+1)]));return {view:c.produksi_lihat||'',nonce_matches:!!n&&n.dataset.nonce===c.produksi_csrf}}")
     assert current['view']=='operator:'+view,'Do not recover a different warehouse context'
     record('native-guarded-back',session_active=True,view_matches=True,nonce_matches=current['nonce_matches'],form_blocked=True)
     guarded_back=True;mark=len(events);stage[0]='native guarded reload '+kind
     await page.reload(wait_until='domcontentloaded');await stream_ready(mark)
    await page.locator('[data-halaman-isi=pekerjaan]').wait_for(state='visible')
    assert await page.locator('#sesi-berubah').count()==0,'Fresh native GET must validate its own scope'
    assert '/pekerjaan' in page.url
    mark=len(events);stage[0]='reopen '+kind
    await page.goto(cfg['origin']+'/pekerjaan?buka='+action,wait_until='domcontentloaded');await stream_ready(mark)
    await page.locator('#lembar').wait_for(state='visible')
    await page.wait_for_function("document.querySelector('#f_lini_id') && (document.querySelector('#f_lini_id').value!=='' || document.querySelectorAll('#f_lini_id option').length>1)")
    restored=await page.evaluate("async k=>{let r=await fetch('/api/actions/lini-produksi?jenis='+k);return {reader:r.headers.get('X-PadiFlow-Lini-Reader'),rows:await r.json()}}",kind)
    assert restored['reader']=='laravel-rust' and restored['rows']==data['rows']
    print(sys.argv[1],width,kind,'restored',flush=True)
    assert await page.locator('#sesi-berubah').count()==0,'Native session guard reported a stale fixture'
    assert not errors,errors
    report.append(dict(width=width,kind=kind,warehouse=view,rows=len(data['rows']),reader='laravel-rust',native_equal=True,reload_back=True,back_native_reload=guarded_back,no_submit=True))
    await context.close()
  except Exception:
   if not page.is_closed():
    (root/'evidence'/('lini-failure-'+sys.argv[1]+'.html')).write_text(await page.content())
    await page.screenshot(path=str(root/'evidence'/('lini-failure-'+sys.argv[1]+'.png')),full_page=True)
   raise
  finally:await browser.close()
 (root/'evidence'/('lini-browser-'+('single-' if single else 'multi-')+sys.argv[1]+'.json')).write_text(json.dumps(report,indent=2));print(sys.argv[1],len(report),'form profiles PASS')
asyncio.run(main())
