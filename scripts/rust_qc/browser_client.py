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
    ctx=await browser.new_context(viewport=dict(width=width,height=850),service_workers='allow',reduced_motion='reduce');page=await ctx.new_page();errors=[];observed=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.on('response',lambda r:observed.append(r) if '/qc-' in r.url or '/riwayat-qc/' in r.url else None)
    await ctx.add_cookies([dict(name=cfg['cookie_name'],value=cfg['cookie'],url=cfg['origin']),dict(name='produksi_lihat',value='operator:'+view,url=cfg['origin'])])
    for _ in range(2):assert (await ctx.request.get(cfg['origin']+'/api/sesi-formulir')).status==200
    await page.goto(cfg['origin']+'/pengaturan/peran',wait_until='domcontentloaded')
    await page.evaluate("async()=>{await navigator.serviceWorker.ready;if(!navigator.serviceWorker.controller)await new Promise(r=>navigator.serviceWorker.addEventListener('controllerchange',r,{once:true}));}")
    try:
     for kind in kinds:
      observed.clear();path=cfg['origin']+'/riwayat-qc/'+kind
      await page.goto(path,wait_until='domcontentloaded');await expect(page.locator('[data-daftar-page] [data-dl-row]')).to_have_count(20)
      assert any(r.headers.get('x-padiflow-qc-reader')=='laravel-rust' for r in observed),'No actual Rust QC response '+kind
      assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
      total=int(await page.locator('[data-daftar-page]').get_attribute('data-dl-total'));assert total>20
      if width<700:
       await ctx.request.get(cfg['origin']+'/__fixture/fail')
       await page.locator('[data-dl-more]').scroll_into_view_if_needed();await expect(page.locator('[data-dl-more-state]')).to_contain_text('belum dapat dibaca')
       await page.locator('[data-dl-more-button]').click();await expect(page.locator('[data-daftar-page] [data-dl-row]')).to_have_count(min(40,total))
       ids=await page.locator('[data-daftar-page] [data-dl-row]').evaluate_all('(xs)=>xs.map(x=>x.dataset.dlRow)');assert len(ids)==len(set(ids))
      else:
       await page.locator('[data-dl-size-form] select').select_option('10');await expect(page.locator('[data-daftar-page] [data-dl-row]')).to_have_count(10)
       await page.locator('[data-dl-next]').click();await page.wait_for_url(lambda u:'halaman=2' in u);await expect(page.locator('[data-daftar-page] [data-dl-row]')).to_have_count(min(10,total-10))
      # Search / empty / reload / Back use the real controls and reader.
      await page.locator('[data-dl-filter] input[name=cari]').fill('no-such-QC-fixture');await page.locator('[data-dl-filter] input[name=cari]').press('Enter')
      await expect(page.locator('[data-daftar-page] [data-dl-row]')).to_have_count(0);await expect(page.locator('[data-dl-range]')).to_contain_text('0 ')
      await page.reload(wait_until='domcontentloaded');await expect(page.locator('[data-dl-filter] input[name=cari]')).to_have_value('no-such-QC-fixture')
      await page.go_back(wait_until='domcontentloaded')
      await page.wait_for_url(lambda u:'no-such-QC-fixture' not in u)
      # A fresh document is legitimate native revalidation of a guarded cached frame.
      await page.reload(wait_until='domcontentloaded');await expect(page.locator('[data-daftar-page] [data-dl-row]').first).to_be_visible()
      # Preserve the same UI while the per-reader flag switches to native.
      native=await ctx.request.get(cfg['origin']+'/__fixture/native');assert native.status==204
      data=await page.evaluate("async k=>{let r=await fetch('/riwayat-qc/'+k+'?batas=20');return {status:r.status,reader:r.headers.get('X-PadiFlow-QC-Reader')}}",kind)
      assert data==dict(status=200,reader='native')
      await ctx.request.get(cfg['origin']+'/__fixture/rust')
      assert not errors,errors
      report.append(dict(width=width,kind=kind,effective_role='operator',warehouse=view,actual_rust=True,paging=True,filter_empty_reload_back=True,worker_controlled=True,native_fallback=True,retry_no_duplicates=width<700))
      print(sys.argv[1],width,kind,'PASS',flush=True)
     await page.screenshot(path=str(root/'evidence'/f'qc-{sys.argv[1]}-{width}-{view}.png'),full_page=False)
    except Exception:
     (root/'evidence'/f'qc-browser-failure-{sys.argv[1]}.html').write_text(await page.content());await page.screenshot(path=str(root/'evidence'/f'qc-browser-failure-{sys.argv[1]}.png'),full_page=True);raise
    finally:await ctx.close()
  finally:await browser.close()
 (root/'evidence'/f'qc-browser-{sys.argv[1]}.json').write_text(json.dumps(report,indent=2))
asyncio.run(main())
