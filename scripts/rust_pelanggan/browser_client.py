import asyncio,json,os,sys
from pathlib import Path
from playwright.async_api import async_playwright
async def main():
 root=Path(os.environ['UJI_RUST_OUT']);cfg=json.loads((root/'private/browser.json').read_text());report=[]
 async with async_playwright() as p:
  browser=await getattr(p,sys.argv[1]).launch()
  try:
   for width in (320,390,1440):
    context=await browser.new_context(viewport=dict(width=width,height=900));await context.add_cookies([dict(name=cfg['cookie_name'],value=cfg['cookie'],url=cfg['origin'])])
    page=await context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    # Real native form and existing widget, no simulated HTML.
    await page.request.get(cfg['origin']+'/__fixture/rust')
    await page.goto(cfg['origin']+'/barang-keluar/baru',wait_until='domcontentloaded')
    await page.screenshot(path=str(root/'evidence'/f'form-{sys.argv[1]}-{width}.png'),full_page=False)
    payload=await page.evaluate("async()=>{let r=await fetch('/api/actions/pelanggan-kledo');return {status:r.status,reader:r.headers.get('X-PadiFlow-Pelanggan-Reader'),data:await r.json()}}")
    assert payload['status']==200 and payload['reader']=='laravel-rust' and len(payload['data'])==1005
    # Capture widget structure before choosing selectors; native selector must exist.
    await page.locator('[data-pelanggan]').wait_for(state='visible',timeout=15000)
    fields=await page.locator('input,select').evaluate_all("xs=>xs.map(x=>({tag:x.tagName,name:x.name,placeholder:x.placeholder,role:x.getAttribute('role')}))")
    (root/'evidence'/f'fields-{sys.argv[1]}-{width}.json').write_text(json.dumps(fields))
    customer=page.locator('[data-pelanggan]').first
    if await customer.count():
     await customer.fill(cfg['tenant']+' Pelanggan 0001')
     await page.wait_for_timeout(200)
     await page.keyboard.press('ArrowDown');await page.keyboard.press('Enter')
     await page.wait_for_function("document.querySelector('[data-pelanggan-id]').value!==''")
     await page.wait_for_function("location.pathname.includes('/barang-keluar/draf/')")
    else:
     # The current form uses a native select enhanced by its own JS.
     select=page.locator('select[name="pelanggan_id"],select[name="pelanggan"]').first
     assert await select.count(),'Customer widget absent'
     await select.select_option(label=cfg['tenant']+' Pelanggan 0001')
    await page.reload(wait_until='domcontentloaded')
    await page.request.get(cfg['origin']+'/__fixture/native')
    native=await page.evaluate("async()=>{let r=await fetch('/api/actions/pelanggan-kledo');return {reader:r.headers.get('X-PadiFlow-Pelanggan-Reader'),data:await r.json()}}")
    assert native['reader']=='native' and native['data']==payload['data']
    page.on('dialog',lambda d:d.accept())
    await page.goto(cfg['origin']+'/pengaturan',wait_until='domcontentloaded');await page.go_back(wait_until='domcontentloaded')
    assert '/barang-keluar/' in page.url
    assert not errors,errors
    report.append(dict(width=width,rows=1005,reader='laravel-rust',fallback_equal=True,reload_back=True))
    await context.close()
  finally:await browser.close()
 (root/'evidence'/f'browser-{sys.argv[1]}.json').write_text(json.dumps(report,indent=2));print(sys.argv[1],len(report),'browser profiles PASS',flush=True)
asyncio.run(main())
