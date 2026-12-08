import asyncio,json,os,sys
from pathlib import Path
from playwright.async_api import async_playwright,expect
KINDS=('gabah-basah','gabah-kering','pk-hasil-giling','pk-luar','beras-hasil-sosoh')
async def main():
 root=Path(os.environ['UJI_RUST_OUT']);cfg=json.loads((root/'private/browser.json').read_text());report=[]
 async with async_playwright() as p:
  browser=await getattr(p,sys.argv[1]).launch()
  try:
   for width,view,kinds in [(w,v,ks) for w in (320,390,1440) for v,ks in [('g1',KINDS[:3]),('g2',KINDS[3:])]]:
    ctx=await browser.new_context(viewport=dict(width=width,height=850),service_workers='allow',reduced_motion='reduce');page=await ctx.new_page();errors=[];observed=[];pending=set();streams=[];transport=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.on('response',lambda r:observed.append(r) if '/qc-' in r.url or '/riwayat-qc/' in r.url else None)
    def request(r):
     if r.resource_type!='eventsource' and '/api/aliran' not in r.url:pending.add(r)
    def finished(r):pending.discard(r)
    def failed(r):pending.discard(r);transport.append(dict(event='requestfailed',url=r.url,error=r.failure))
    def response(r):
     if '/api/aliran' in r.url:streams.append(r.status)
     if r.request.resource_type in ('script','stylesheet','document'):transport.append(dict(event='response',url=r.url,status=r.status))
    page.on('request',request);page.on('requestfinished',finished);page.on('requestfailed',failed);page.on('response',response)
    async def settled():
     # Native finite reads/assets must finish before the harness leaves a
     # document. SSE remains real and open; never use networkidle or filter errors.
     for _ in range(200):
      if not pending:
       await asyncio.sleep(.5)
       if not pending:return
      await asyncio.sleep(.05)
     raise AssertionError('Native finite requests did not settle: '+str([r.url for r in pending]))
    async def stream_ready(mark):
     for _ in range(200):
      if 200 in streams[mark:]:return
      await asyncio.sleep(.05)
     raise AssertionError('Native event stream did not establish')
    async def document(url=None):
     await settled();mark=len(streams)
     r=await page.goto(url,wait_until='domcontentloaded') if url else await page.reload(wait_until='domcontentloaded')
     await stream_ready(mark);await settled();return r

    try:
     await ctx.add_cookies([dict(name=cfg['cookie_name'],value=cfg['cookie'],url=cfg['origin']),dict(name='produksi_lihat',value='operator:'+view,url=cfg['origin'])])
     for _ in range(2):
      primed=await ctx.request.get(cfg['origin']+'/api/sesi-formulir');assert primed.status==200,('fixture session status',primed.status)
     await document(cfg['origin']+'/pengaturan/peran')
     await page.evaluate("async()=>{await navigator.serviceWorker.ready;if(!navigator.serviceWorker.controller)await new Promise(r=>navigator.serviceWorker.addEventListener('controllerchange',r,{once:true}));}")
     for kind in kinds:
      observed.clear();path=cfg['origin']+'/riwayat-qc/'+kind
      await document(path);await expect(page.locator('[data-daftar-page] [data-dl-row]')).to_have_count(20)
      assert any(r.headers.get('x-padiflow-qc-reader')=='laravel-rust' for r in observed),'No actual Rust QC response '+kind
      assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
      total=int(await page.locator('[data-daftar-page]').get_attribute('data-dl-total'));assert total>20
      await settled()
      if width<700:
       await ctx.request.get(cfg['origin']+'/__fixture/fail')
       await page.locator('[data-dl-more]').scroll_into_view_if_needed();await expect(page.locator('[data-dl-more-state]')).to_contain_text('belum dapat dibaca')
       await page.locator('[data-dl-more-button]').click();await expect(page.locator('[data-daftar-page] [data-dl-row]')).to_have_count(min(40,total))
       ids=await page.locator('[data-daftar-page] [data-dl-row]').evaluate_all('(xs)=>xs.map(x=>x.dataset.dlRow)');assert len(ids)==len(set(ids))
      else:
       await page.locator('[data-dl-size-form] select').select_option('10');await expect(page.locator('[data-daftar-page] [data-dl-row]')).to_have_count(10)
       await page.locator('[data-dl-next]').click();await page.wait_for_url(lambda u:'halaman=2' in u);await expect(page.locator('[data-daftar-page] [data-dl-row]')).to_have_count(min(10,total-10))
      await settled()
      # Search / empty / reload / Back use the real controls and reader.
      await page.locator('[data-dl-filter] input[name=cari]').fill('no-such-QC-fixture');await page.locator('[data-dl-filter] input[name=cari]').press('Enter')
      await expect(page.locator('[data-daftar-page] [data-dl-row]')).to_have_count(0);await expect(page.locator('[data-dl-range]')).to_contain_text('0 ')
      await document();await expect(page.locator('[data-dl-filter] input[name=cari]')).to_have_value('no-such-QC-fixture')
      await settled();await page.go_back(wait_until='domcontentloaded');await settled()
      await page.wait_for_url(lambda u:'no-such-QC-fixture' not in u)
      # A fresh document is legitimate native revalidation of a guarded cached frame.
      await document();await expect(page.locator('[data-daftar-page] [data-dl-row]').first).to_be_visible()
      # Preserve the same UI while the per-reader flag switches to native.
      native=await ctx.request.get(cfg['origin']+'/__fixture/native');assert native.status==204
      data=await page.evaluate("async k=>{let r=await fetch('/riwayat-qc/'+k+'?batas=20');const body=await r.text();return {status:r.status,reader:r.headers.get('X-PadiFlow-QC-Reader'),bytes:body.length}}",kind)
      assert data['status']==200 and data['reader']=='native' and data['bytes']>1000
      await ctx.request.get(cfg['origin']+'/__fixture/rust')
      await settled();assert not errors,errors
      report.append(dict(width=width,kind=kind,effective_role='operator',warehouse=view,actual_rust=True,paging=True,filter_empty_reload_back=True,worker_controlled=True,native_fallback=True,retry_no_duplicates=width<700))
      print(sys.argv[1],width,kind,'PASS',flush=True)
     await page.screenshot(path=str(root/'evidence'/f'qc-{sys.argv[1]}-{width}-{view}.png'),full_page=False)
    except Exception:
     (root/'evidence'/f'qc-browser-failure-{sys.argv[1]}.html').write_text(await page.content());await page.screenshot(path=str(root/'evidence'/f'qc-browser-failure-{sys.argv[1]}.png'),full_page=True);raise
    finally:
     (root/'evidence'/f'qc-transport-{sys.argv[1]}-{width}-{view}.json').write_text(json.dumps(dict(events=transport,pageerrors=errors),indent=2))
     await ctx.close()
  finally:await browser.close()
 (root/'evidence'/f'qc-browser-{sys.argv[1]}.json').write_text(json.dumps(report,indent=2))
asyncio.run(main())
