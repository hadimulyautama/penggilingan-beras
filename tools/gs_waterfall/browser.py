COLLECT="() => {\n const finite = x => Number.isFinite(x) && x >= 0 ? x : null;\n const completed = x => Number.isFinite(x) && x > 0 ? x : null;\n const nav = performance.getEntriesByType('navigation')[0];\n const resources = performance.getEntriesByType('resource');\n const rows = [];\n let excluded = 0;\n for (const e of resources) {\n  let u; try {u = new URL(e.name, location.href);} catch {excluded++;continue;}\n  let category;\n  if (u.origin === location.origin && /^\\/api\\/padiflow\\/v1\\/riwayat\\/(giling|sosoh)\\/[1-9]\\d*\\/jeda$/.test(u.pathname)) category = 'jeda_rest';\n  else if (u.origin === location.origin && u.pathname === '/riwayat-ui/riwayat-nav.js') category = 'react_bundle';\n  else if (u.origin === location.origin && u.pathname === '/static/keadaan-baca.js') category = 'parser_read_state_js';\n  else if (u.origin === location.origin && u.pathname === '/static/pindah.js') category = 'parser_pindah_js';\n  else if (u.origin === location.origin && u.pathname === '/static/riwayat-giling-desain.js') category = 'detail_giling_js';\n  else if (u.origin === location.origin && u.pathname === '/static/riwayat-sosoh-desain.js') category = 'detail_sosoh_js';\n  else if (u.origin === location.origin && u.pathname.startsWith('/static/') && u.pathname.endsWith('.js')) category = 'native_js';\n  else if (u.origin === location.origin && u.pathname.startsWith('/static/') && u.pathname.endsWith('.css')) category = 'native_css';\n  else if (['fonts.googleapis.com','fonts.gstatic.com'].includes(u.hostname)) category = 'font';\n  else {excluded++;continue;}\n  if (rows.length === 64) {excluded++;continue;}\n  rows.push({category,initiator:['script','link','fetch','css'].includes(e.initiatorType)?e.initiatorType:'other',start_ms:finite(e.startTime),request_start_ms:completed(e.requestStart),response_start_ms:completed(e.responseStart),response_end_ms:completed(e.responseEnd),duration_ms:finite(e.duration),transfer_bytes:finite(e.transferSize)});\n }\n const marks = {};\n for (const k of ['ready','data','commit']) marks[k] = performance.getEntriesByName('padiflow:jeda-'+k).map(e=>finite(e.startTime));\n return {navigation:nav?{start_ms:finite(nav.startTime),request_start_ms:completed(nav.requestStart),response_start_ms:completed(nav.responseStart),response_end_ms:completed(nav.responseEnd),ttfb_ms:nav.requestStart>0&&nav.responseStart>=nav.requestStart?nav.responseStart-nav.requestStart:null,HTML_transfer_ms:nav.responseStart>0&&nav.responseEnd>=nav.responseStart?nav.responseEnd-nav.responseStart:null,dom_interactive_ms:completed(nav.domInteractive),DOMContentLoaded_end_ms:completed(nav.domContentLoadedEventEnd),transfer_bytes:finite(nav.transferSize)}:null,resources:rows,excluded_resources:excluded,product_marks:marks,shell_marker_ms:window.__gsRenderDelta?.shell??null,scope:'one browser navigation clock; zero timings may be unavailable, not proof of cache; no raw URL/ID/query/header/body; fresh context does not imply first worker request'};\n}"
"""Two fresh-context navigation diagnostics only, not a benchmark or gate."""
import asyncio,hashlib,json,os,re
from pathlib import Path
from urllib.parse import urlsplit
PROGRESS={"stage":"INITIALIZE","kind":None}
INIT="""(()=>{window.__gsRenderDelta={shell:null};new MutationObserver(()=>{if(window.__gsRenderDelta.shell===null&&document.querySelector('[data-riwayat-giling],[data-riwayat-sosoh]'))window.__gsRenderDelta.shell=performance.now()}).observe(document,{subtree:true,childList:true})})()"""
VISIBLE="""e=>{const n=document.querySelector('#riwayat-jeda');if(!n||n.hidden||getComputedStyle(n).display==='none'||getComputedStyle(n).visibility!=='visible'||n.querySelector('[aria-busy=true]'))return false;const rows=[...n.querySelectorAll('li')];if(rows.length!==e.items.length||!rows.length)return false;return rows.every((r,i)=>{const x=e.items[i],rect=r.getBoundingClientRect(),v=[x.waktu,x.dicatat,x.sebab,...(x.catatan?[x.catatan]:[]),...(x.alasan?[x.alasan]:[])];return rect.width>0&&rect.height>0&&getComputedStyle(r).visibility==='visible'&&r.querySelector('h3')?.textContent.trim()===x.aksi+(x.dibatalkan?' · Dibatalkan':'')&&r.querySelector('strong')?.textContent.trim()===x.petugas&&JSON.stringify([...r.querySelectorAll('dd')].map(x=>x.textContent))===JSON.stringify(v)})}"""
async def execute(cfg,oracle,origin):
 from playwright.async_api import async_playwright
 owner=cfg['owner'];assert re.fullmatch('gs-[0-9a-f]{16}',owner) and cfg['company']==oracle['company']==141 and oracle['owner']==owner,'DIAG_BROWSER_IDENTITY'
 assert cfg['shape']=={'name':'small','processes_per_kind':2,'jeda_per_process':22},'DIAG_BROWSER_SHAPE'
 assert origin=='http://'+owner+'-app-141-small-on:8080','DIAG_BROWSER_ORIGIN'
 rows=[];writes=[];errors=[]
 async with async_playwright() as p:
  PROGRESS["stage"]="LAUNCH";browser=await p.webkit.launch(headless=True)
  try:
   for kind in ('giling','sosoh'):
    PROGRESS.update(stage='NAVIGATE',kind=kind)
    context=await browser.new_context(viewport={'width':390,'height':1000},is_mobile=True,has_touch=True,service_workers='block')
    await context.add_cookies([{'name':cfg['cookie_name'],'value':cfg['cookies']['admin'],'url':origin}])
    async def allowed(route):
     q=route.request;u=urlsplit(q.url)
     if u.scheme!='http' or u.netloc!=urlsplit(origin).netloc:return await route.abort()
     if q.method=='POST' and u.path.startswith('/monitoring/'):return await route.fulfill(status=204)
     if q.method not in ('GET','HEAD','OPTIONS'):writes.append(1);return await route.abort()
     await route.continue_()
    await context.route('**/*',allowed);page=await context.new_page();page.on('pageerror',lambda _:errors.append(1));await page.add_init_script(INIT)
    try:
     response=await page.goto(origin+'/riwayat-'+kind+'/'+str(cfg['ids'][kind])+'?tab_detail=riwayat',wait_until='commit',timeout=25000);assert response.status==200,'DIAG_HTML_STATUS'
     PROGRESS['stage']='VISIBLE_CANONICAL';expected=oracle['initial'][kind];await page.wait_for_function(VISIBLE,arg=expected,timeout=15000)
     loc=page.locator('#riwayat-jeda');await loc.scroll_into_view_if_needed()
     # Semantic contents must remain exact through two render opportunities.
     for _ in range(2):
      await page.evaluate('()=>new Promise(requestAnimationFrame)');assert await page.evaluate(VISIBLE,expected),'DIAG_CANONICAL_UNSTABLE'
     PROGRESS['stage']='CAPTURE';stable=await page.evaluate('performance.now()');pixels=await page.screenshot(full_page=False);assert len(pixels)>100,'DIAG_CAPTURE_EMPTY';capture=await page.evaluate('performance.now()');assert await page.evaluate(VISIBLE,expected),'DIAG_CAPTURE_CHANGED'
     # This is after the data timestamp; never make data wait for React-ready.
     PROGRESS['stage']='REACT_READY';await page.locator('[data-react-jeda-ready="1"]').wait_for(state='attached',timeout=5000);PROGRESS['stage']='TIMELINE';timeline=await page.evaluate(COLLECT)
     assert not writes and not errors,'DIAG_BROWSER_ERRORS_OR_WRITES'
     rows.append({'kind':kind,'width':390,'role':'admin','n':1,'browser_fresh':True,'worker_first_request':'see matched ASGI trace, not inferred from context','visible_canonical_rows':len(expected['items']),'visible_stable_frames_ms':stable,'render_capture_upper_ms':capture,'timeline':timeline,'data_scope':'SSR canonical initial data; capture completion includes overhead, not physical-paint timestamp'})
    finally:await context.close()
   return {'status':'DIAGNOSIS_SAMPLES_COMPLETE','company':141,'browser':'webkit','version':browser.version,'samples':rows,'business_writes':len(writes),'page_errors':len(errors),'representative':False,'strict_status':'HOLD','p95':None,'release_authorized':False}
  finally:await browser.close()
def main():
 result={'status':'STOP','code':'DIAG_BROWSER_NOT_COMPLETE'}
 try:
  path=Path(os.environ['GS_CFG']);assert path.parent==Path('/proof') and not path.is_symlink() and path.stat().st_size<=65536,'DIAG_CFG'
  result=asyncio.run(asyncio.wait_for(execute(json.loads(path.read_text()),json.loads(Path('/proof/oracle.json').read_text()),os.environ['GS_ORIGIN']),timeout=90))
 except Exception as e:result={'status':'STOP','code':str(e) if isinstance(e,AssertionError) and re.fullmatch('DIAG_[A-Z0-9_]+',str(e)) else 'DIAG_BROWSER_EXECUTION_FAILED','strict_status':'HOLD','stage':PROGRESS['stage'],'kind':PROGRESS['kind']}
 fd=os.open('/proof/browser-diag.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'w') as f:json.dump(result,f)
 print(result['status']);return 0 if result['status']=='DIAGNOSIS_SAMPLES_COMPLETE' else 2
if __name__=='__main__':raise SystemExit(main())
