import asyncio,json,os,sys
from pathlib import Path
from playwright.async_api import async_playwright
async def main():
 root=Path(os.environ['UJI_RUST_OUT']);cfg=json.loads((root/'private/browser.json').read_text());report=[];single=os.environ.get('UJI_LINI_SINGLE')=='1'
 async with async_playwright() as p:
  browser=await getattr(p,sys.argv[1]).launch()
  try:
   for width in (320,390,1440):
    context=await browser.new_context(viewport=dict(width=width,height=900));await context.add_cookies([dict(name=cfg['cookie_name'],value=cfg['cookie'],url=cfg['origin'])]);page=await context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    page.on('dialog',lambda d:d.accept())
    for kind,view,action in [('penggilingan','g1','mulai_giling'),('penyosohan','g2','mulai_penyosohan')]:
     await context.add_cookies([dict(name='produksi_lihat',value='operator:'+view,url=cfg['origin'])])
     await page.request.get(cfg['origin']+'/__fixture/rust')
     await page.goto(cfg['origin']+'/pekerjaan?buka='+action,wait_until='domcontentloaded')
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
     await page.reload(wait_until='domcontentloaded');await page.wait_for_function("document.querySelector('#f_lini_id') && (document.querySelector('#f_lini_id').value!=='' || document.querySelectorAll('#f_lini_id option').length>1)")
     await page.goto(cfg['origin']+'/pengaturan',wait_until='domcontentloaded');await page.go_back(wait_until='domcontentloaded')
     await page.wait_for_function("document.querySelector('#f_lini_id') && (document.querySelector('#f_lini_id').value!=='' || document.querySelectorAll('#f_lini_id option').length>1)")
     assert not errors,errors
     report.append(dict(width=width,kind=kind,warehouse=view,rows=len(data['rows']),reader='laravel-rust',native_equal=True,reload_back=True,no_submit=True))
    await context.close()
  finally:await browser.close()
 (root/'evidence'/('lini-browser-'+('single-' if single else 'multi-')+sys.argv[1]+'.json')).write_text(json.dumps(report,indent=2));print(sys.argv[1],len(report),'form profiles PASS')
asyncio.run(main())
