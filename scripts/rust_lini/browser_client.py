import asyncio,json,os,sys
from pathlib import Path
from time import monotonic
from playwright.async_api import async_playwright
async def main():
 root=Path(os.environ['UJI_RUST_OUT']);cfg=json.loads((root/'private/browser.json').read_text());report=[];single=os.environ.get('UJI_LINI_SINGLE')=='1'
 diag=os.environ.get('UJI_LINI_DIAG')=='1';baseline=os.environ.get('UJI_LINI_NATIVE_BASELINE')=='1'
 assert not baseline or diag
 expected_reader=None if baseline else 'laravel-rust';native_reader=None if baseline else 'native'
 assert os.environ.get('UJI_LINI_SW_BLOCK')!='1' or diag,'Worker contrast is diagnostic only'
 variant='baseline' if baseline else 'candidate';tag=('diagnostic-'+variant+'-') if diag else ''
 cases=[(w,*entry) for w in (320,390,1440) for entry in [('penggilingan','g1','mulai_giling'),('penyosohan','g2','mulai_penyosohan')]]
 if diag:cases=[(1440,'penggilingan','g1','mulai_giling')]*3
 async with async_playwright() as p:
  browser=await getattr(p,sys.argv[1]).launch()
  try:
   # Independent effective-warehouse profiles. Manually changing the view
   # cookie of a live tab correctly trips SESIFORM's scope-change guard.
   for case_no,(width,kind,view,action) in enumerate(cases):
    context=await browser.new_context(viewport=dict(width=width,height=900),service_workers='block' if os.environ.get('UJI_LINI_SW_BLOCK')=='1' else 'allow');page=await context.new_page();errors=[];events=[];stage=['setup']
    trace=root/'evidence'/(tag+'lini-transport-'+('single-' if single else 'multi-')+sys.argv[1]+'-'+kind+'-'+str(width)+'-'+str(case_no)+'.json')
    def record(event,**data):
     events.append(dict(event=event,stage=stage[0],elapsed=monotonic(),**data));trace.write_text(json.dumps(events,indent=2))
    def error(e):
     errors.append(str(e));record('pageerror',message=str(e),url=page.url)
    def response(r):
     if '/api/aliran' in r.url:record('sse-response',status=r.status,url=r.url)
     if r.request.resource_type=='document':record('document-response',status=r.status,url=r.url,from_service_worker=getattr(r,'from_service_worker',False))
    page.on('pageerror',error);page.on('response',response)
    page.on('framenavigated',lambda frame:record('main-navigation',url=frame.url) if frame==page.main_frame else None)
    pending=set()
    page.on('request',lambda r:pending.add(r) if r.resource_type in ('fetch','xhr') and '/api/aliran' not in r.url else None)
    page.on('requestfinished',lambda r:pending.discard(r))
    page.on('requestfailed',lambda r:(pending.discard(r),record('requestfailed',url=r.url,failure=r.failure)))
    async def settled():
     # Wait actual finite native reads to finish, not networkidle (SSE stays open).
     for _ in range(200):
      if not pending:
       await asyncio.sleep(.1)
       if not pending:return
      await asyncio.sleep(.05)
     raise AssertionError('Native finite requests still active: '+str([r.url for r in pending]))
    async def stream_ready(mark):
     # Observe the real stream response before cancelling a document.
     # Keep every pageerror assertion; this is not an error filter or SSE mock.
     for _ in range(200):
      if any(e['event']=='sse-response' and e['status']==200 for e in events[mark:]):return
      await asyncio.sleep(.05)
     raise AssertionError('Native SSE did not establish: '+str(events[mark:]))
    page.on('dialog',lambda d:d.accept())
    if 'login' in cfg:
     stage[0]='native login'
     await page.goto(cfg['origin']+'/masuk?next=/pengaturan/peran',wait_until='domcontentloaded')
     await page.locator('#username').fill(cfg['login']['username']);await page.locator('#sandi').fill(cfg['login']['password'])
     async with page.expect_navigation(wait_until='domcontentloaded'):
      await page.get_by_role('button',name='Masuk',exact=True).click()
     await page.wait_for_url('**/pengaturan/peran')
     form=page.locator('form[action="/lihat-sebagai"]')
     await form.locator('select[name=peran]').select_option('operator:'+view)
     async with page.expect_navigation(wait_until='domcontentloaded'):
      await form.locator('button[type=submit]').click()
     await page.wait_for_url('**/pengaturan/peran')
     await page.wait_for_function("!document.getElementById('sesi-berubah')")
     cookies={c['name']:c['value'] for c in await context.cookies()}
     assert cookies.get('produksi_lihat')=='operator:'+view
     check=await page.request.get(cfg['origin']+'/api/sesi-formulir');assert check.status==200 and (await check.json())['aktif'] is True
    else:
     await context.add_cookies([dict(name=cfg['cookie_name'],value=cfg['cookie'],url=cfg['origin'])])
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
    if os.environ.get('UJI_LINI_WORKER_READY')=='1':
     stage[0]='worker readiness'
     mark=len(events)
     await page.goto(cfg['origin']+'/pengaturan/peran',wait_until='domcontentloaded');await stream_ready(mark)
     await page.evaluate("async()=>{await navigator.serviceWorker.ready;if(!navigator.serviceWorker.controller)await new Promise(r=>navigator.serviceWorker.addEventListener('controllerchange',r,{once:true}));}")
     await settled()
     record('worker-installed-and-controlled')
    print(sys.argv[1],width,kind,'open',flush=True)
    await page.request.get(cfg['origin']+'/__fixture/rust')
    mark=len(events);stage[0]='open '+kind
    await page.goto(cfg['origin']+'/pekerjaan?buka='+action,wait_until='domcontentloaded');await stream_ready(mark)
    await page.locator('#lembar').wait_for(state='visible')
    if single:await page.locator('#alat_otomatis_lini_id').wait_for(state='visible')
    else:await page.wait_for_function("document.querySelector('#f_lini_id') && (document.querySelector('#f_lini_id').value!=='' || document.querySelectorAll('#f_lini_id option').length>1)")
    data=await page.evaluate("async k=>{let r=await fetch('/api/actions/lini-produksi?jenis='+k);return {status:r.status,reader:r.headers.get('X-PadiFlow-Lini-Reader'),rows:await r.json()}}",kind)
    assert data['status']==200 and data['reader']==expected_reader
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
    assert native['reader']==native_reader and native['rows']==data['rows']
    # Refresh and Back use the same real remote field without saving a process.
    await page.request.get(cfg['origin']+'/__fixture/rust')
    await settled()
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
    await settled()
    stage[0]='back '+kind
    await page.go_back(wait_until='domcontentloaded')
    await page.wait_for_url('**/pekerjaan*')
    # Back preserves the destination. Scoped cached documents may fail closed
    # or start native navigation themselves. Do not treat either cached frame
    # as fresh data; revalidate the same session/view and reopen the real form
    # through a new native GET. Automatic cached-list hydration is not asserted.
    assert page.url.split('?')[0]==cfg['origin']+'/pekerjaan'
    check=await page.request.get(cfg['origin']+'/api/sesi-formulir');check_data=await check.json()
    assert check.status==200 and check_data['aktif'] is True and check_data['token']
    cookies={c['name']:c['value'] for c in await context.cookies()}
    assert cookies.get('produksi_lihat')=='operator:'+view
    await page.locator('[data-halaman-isi=pekerjaan]').wait_for(state='visible')
    await settled()
    record('back-native-revalidation',session_active=True,view_matches=True,fresh_form_get=True)
    guarded_back=True
    mark=len(events);stage[0]='reopen '+kind
    await page.goto(cfg['origin']+'/pekerjaan?buka='+action,wait_until='domcontentloaded');await stream_ready(mark)
    await page.locator('#lembar').wait_for(state='visible')
    await page.wait_for_function("document.querySelector('#f_lini_id') && (document.querySelector('#f_lini_id').value!=='' || document.querySelectorAll('#f_lini_id option').length>1)")
    restored=await page.evaluate("async k=>{let r=await fetch('/api/actions/lini-produksi?jenis='+k);return {reader:r.headers.get('X-PadiFlow-Lini-Reader'),rows:await r.json()}}",kind)
    assert restored['reader']==expected_reader and restored['rows']==data['rows']
    print(sys.argv[1],width,kind,'restored',flush=True)
    assert await page.locator('#sesi-berubah').count()==0,'Native session guard reported a stale fixture'
    assert not errors,errors
    report.append(dict(width=width,kind=kind,warehouse=view,rows=len(data['rows']),reader='native-baseline' if baseline else 'laravel-rust',native_equal=True,reload_back=True,back_fresh_form_get=guarded_back,no_submit=True))
    await context.close()
  except Exception:
   if not page.is_closed():
    try:
     check=await page.request.get(cfg['origin']+'/api/sesi-formulir');server_session=await check.json()
     failure_scope=await page.evaluate("token=>{const n=document.getElementById('formulir-sesi');const c=Object.fromEntries(document.cookie.split('; ').map(x=>[x.slice(0,x.indexOf('=')),x.slice(x.indexOf('=')+1)]));return {url:location.href,nonce_matches:!!n&&n.dataset.nonce===c.produksi_csrf,token_matches:!!n&&n.dataset.token===token,meta_token_length:n?.dataset.token?.length||0,marker_token_length:token.length,view:c.produksi_lihat||'',guard:!!document.getElementById('sesi-berubah')}}",server_session.get('token',''))
     failure_scope.update(server_active=server_session.get('aktif'),source_variant=variant,csrf_cookie_count=sum(c['name']=='produksi_csrf' for c in await context.cookies()))
     record('failure-scope',**failure_scope)
    except Exception as capture_error:record('failure-scope-capture',error=type(capture_error).__name__)

    (root/'evidence'/(tag+'lini-failure-'+sys.argv[1]+'.html')).write_text(await page.content())
    await page.screenshot(path=str(root/'evidence'/(tag+'lini-failure-'+sys.argv[1]+'.png')),full_page=True)
   raise
  finally:await browser.close()
 (root/'evidence'/(tag+'lini-browser-'+('single-' if single else 'multi-')+sys.argv[1]+'.json')).write_text(json.dumps(report,indent=2));print(sys.argv[1],len(report),'form profiles PASS')
asyncio.run(main())
