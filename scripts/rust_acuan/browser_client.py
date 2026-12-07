import asyncio,json,os,sys
from pathlib import Path
from playwright.async_api import async_playwright
async def main():
 root=Path(os.environ['UJI_RUST_OUT']);cfg=json.loads((root/'private/browser.json').read_text());out=[]
 # Putuskan koneksi ke server melalui proxy loopback sungguhan. API offline
 # WebKit lama menghasilkan internal error; kegagalan browser tidak disaring.
 from urllib.parse import urlsplit
 cfg['backend']=cfg['origin'];backend=urlsplit(cfg['origin']);network={'online':True};sockets=set()
 async def forward(reader,writer):
  sockets.add(writer);up=None
  try:
   if not network['online']:return
   remote,up=await asyncio.open_connection(backend.hostname,backend.port);sockets.add(up)
   async def pump(src,dst):
    while network['online']:
     block=await src.read(65536)
     if not block:
      if not dst.is_closing() and dst.can_write_eof():dst.write_eof()
      return
     dst.write(block);await dst.drain()
   tasks=[asyncio.create_task(pump(reader,up)),asyncio.create_task(pump(remote,writer))]
   try:await asyncio.gather(*tasks)
   finally:
    for task in tasks:task.cancel()
    await asyncio.gather(*tasks,return_exceptions=True)
  except (OSError,ConnectionError):pass
  finally:
   for item in (up,writer):
    if item:item.close();sockets.discard(item)
 proxy=await asyncio.start_server(forward,'127.0.0.1',0)
 cfg['origin']='http://127.0.0.1:'+str(proxy.sockets[0].getsockname()[1])
 async with async_playwright() as p:
  browser=await getattr(p,sys.argv[1]).launch()
  try:
   for width in (320,390,1440):
    context=await browser.new_context(viewport=dict(width=width,height=900));await context.add_cookies([dict(name=cfg['cookie_name'],value=cfg['cookie'],url=cfg['origin'])]);page=await context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)));events=[]
    page.on('console',lambda m:events.append(dict(console=m.type,text=m.text)) if m.type in ('error','warning') else None)
    page.on('requestfailed',lambda r:events.append(dict(url=r.url,failure=r.failure)))
    page.on('response',lambda r:events.append(dict(url=r.url,status=r.status)) if r.status>=400 else None)
    await page.goto(cfg['origin']+'/pekerjaan',wait_until='domcontentloaded')
    await page.wait_for_function("JSON.parse(localStorage.getItem('hmu_acuan')||'null')?.daftar?.length===5")
    data=await page.evaluate("async()=>{let r=await fetch('/api/acuan');return {reader:r.headers.get('X-PadiFlow-Acuan-Reader'),body:await r.json()}}")
    assert data['reader']=='laravel-rust'
    await page.request.get(cfg['backend']+'/__fixture/native')
    native=await page.evaluate("async()=>{let r=await fetch('/api/acuan');return {reader:r.headers.get('X-PadiFlow-Acuan-Reader'),body:await r.json()}}")
    assert native['reader']=='native' and native['body']['daftar']==data['body']['daftar']
    await page.request.get(cfg['backend']+'/__fixture/rust')
    await page.goto(cfg['origin']+'/luring',wait_until='domcontentloaded');await page.locator('[data-acuan] li').first.wait_for();assert await page.locator('[data-acuan] h3').count()>=3
    await page.reload(wait_until='domcontentloaded');assert await page.locator('[data-acuan] li').count()>1000
    await page.go_back(wait_until='domcontentloaded')
    try:
     await page.wait_for_function("navigator.serviceWorker.controller && caches.match('/luring').then(Boolean)")
    except Exception:
     state=await page.evaluate("""async()=>({url:location.href,secure:isSecureContext,supported:'serviceWorker' in navigator,controller:navigator.serviceWorker?.controller?.scriptURL,registrations:'serviceWorker' in navigator?(await navigator.serviceWorker.getRegistrations()).map(r=>({scope:r.scope,active:r.active?.state,waiting:r.waiting?.state,installing:r.installing?.state})):[],cacheKeys:await caches.keys(),offlineCached:!!(await caches.match('/luring'))})""")
     (root/'evidence'/('worker-failure-'+sys.argv[1]+'-'+str(width)+'.json')).write_text(json.dumps(dict(state=state,errors=errors,events=events),indent=2))
     raise
    network['online']=False
    for sock in list(sockets):sock.close()
    await page.goto(cfg['origin']+'/pekerjaan?offline=1',wait_until='domcontentloaded')
    await page.locator('[data-acuan] li').first.wait_for()
    assert await page.locator('[data-acuan] li').count()>1000
    network['online']=True
    await page.goto(cfg['origin']+'/pekerjaan',wait_until='domcontentloaded')
    assert not errors,errors
    out.append(dict(width=width,reader=data['reader'],offline_reference_rendered=True,actual_offline_fallback=True,reconnected=True,refresh_back=True));await context.close()
  finally:
   await browser.close();proxy.close();await proxy.wait_closed()
 (root/'evidence'/('acuan-browser-'+sys.argv[1]+'.json')).write_text(json.dumps(out,indent=2));print(sys.argv[1],'3 profiles PASS')
asyncio.run(main())
