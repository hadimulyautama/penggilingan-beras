"""Owned same-image WebKit read smoke; no public ports, data or screenshots."""
from pathlib import Path
from urllib.parse import urlsplit
import asyncio,json,os,re,sys,time
STAGES=('INITIALIZE','LAUNCH','NATIVE','REACT_INITIAL','PAGINATION','BACK','REFRESH','FALLBACK','COMPLETE')
PROGRESS={'stage':'INITIALIZE'}
BUNDLE='127da952a2b9d8a553e67ac95ef82faaa721ab3835f42c69117cdd0a5fd8205d'
SNAP="""n=>({rows:Array.from(n.querySelectorAll('li')).map(x=>({title:x.querySelector('h3').textContent.trim(),person:x.querySelector('strong').textContent.trim(),values:Array.from(x.querySelectorAll('dd'),d=>d.textContent)})),paging:Array.from(n.querySelectorAll('nav a'),a=>({text:a.textContent,query:(()=>{const q=new URL(a.href).searchParams;q.delete('tab_detail');return '?'+q.toString()})(),hash:new URL(a.href).hash})),page:n.querySelector('nav span')?.textContent||'',dom:Array.from(n.querySelectorAll('*'),e=>[e.tagName.toLowerCase(),e.getAttribute('class')||'',e.getAttribute('aria-label')||'',e.tagName==='DT'?e.textContent:''])})"""
INIT="""(()=>{window.__gsBrowser={shell:null,data:null,commit:null,removed:0,added:0};new MutationObserver(rs=>{const d=window.__gsBrowser,t=performance.now();if(d.shell===null&&document.querySelector('[data-riwayat-giling],[data-riwayat-sosoh]'))d.shell=t;const n=document.querySelector('#riwayat-jeda');if(d.data===null&&n?.querySelector('li'))d.data=t;for(const r of rs)if(r.target===n&&r.type==='childList'){d.removed+=[...r.removedNodes].filter(x=>x.nodeType===1).length;if(d.removed)d.added+=[...r.addedNodes].filter(x=>x.nodeType===1).length;if(d.removed&&d.added&&d.commit===null)d.commit=t;}}).observe(document,{subtree:true,childList:true});})()"""
def check(ok,code):
 if not ok:raise AssertionError(code)
def validate_config(cfg,origin,owner,company):
 check(re.fullmatch('gs-[0-9a-f]{16}',owner) is not None,'BROWSER_OWNER')
 check(company in (141,142) and cfg['owner']==owner and cfg['company']==company,'BROWSER_COMPANY')
 check(origin=='http://'+owner+'-app-'+str(company)+'-small-on:8080','BROWSER_ORIGIN')
 check(cfg['shape']=={'name':'small','processes_per_kind':2,'jeda_per_process':22},'BROWSER_SHAPE')
 check(type(cfg['cookie_name']) is str and type(cfg['cookies']['admin']) is str,'BROWSER_COOKIE')
def validate_result(value,company):
 check(type(value) is dict and value.get('status')=='PASS' and value.get('company')==company and value.get('physical_safari') is False,'BROWSER_RESULT')
 check(type(value.get('browser_version')) is str and re.fullmatch('[0-9.]{1,40}',value['browser_version']) is not None,'BROWSER_VERSION')
 rows=value.get('profiles');check(type(rows) is list and len(rows)==4,'BROWSER_PROFILE_COUNT')
 check([(r.get('kind'),r.get('width')) for r in rows]==[('giling',390),('giling',1280),('sosoh',390),('sosoh',1280)],'BROWSER_MATRIX')
 for row in rows:
  check(all(row.get(k) is True for k in ('native_dom_parity','react_commit','rest_pagination','back_refresh','same_detail_node','no_business_writes','no_page_errors','fits_viewport')),'BROWSER_PROFILE_PROOF')
  for k in ('shell_ms','data_ms','react_commit_ms','click_to_data_ms'):
   v=row.get(k);check(type(v) in (int,float) and 0<=v<60000,'BROWSER_TIMING')
 check(value.get('rest_503_native_fallback') is True,'BROWSER_FALLBACK')
 check(value.get('business_writes')==0 and value.get('page_errors')==0,'BROWSER_READONLY')
 return True
async def execute(cfg,origin):
 from playwright.async_api import async_playwright
 result={'status':'RUNNING','company':cfg['company'],'physical_safari':False,'profiles':[],'business_writes':0,'page_errors':0,'rest_503_native_fallback':False}
 async with async_playwright() as pw:
  PROGRESS['stage']='LAUNCH';browser=await pw.webkit.launch(headless=True);result['browser_version']=browser.version
  try:
   async def context(width,js):
    c=await browser.new_context(viewport={'width':width,'height':1000},is_mobile=width==390,has_touch=width==390,java_script_enabled=js,service_workers='block')
    await c.add_cookies([{'name':cfg['cookie_name'],'value':cfg['cookies']['admin'],'url':origin}])
    async def allowed(route):
     req=route.request;u=urlsplit(req.url)
     if not req.url.startswith(origin+'/'):return await route.abort()
     if req.method not in ('GET','HEAD','OPTIONS') and not u.path.startswith('/monitoring/'):
      result['business_writes']+=1;return await route.abort()
     await route.continue_()
    await c.route('**/*',allowed);return c
   for kind in ('giling','sosoh'):
    leaf='/riwayat-'+kind+'/'+str(cfg['ids'][kind]);api='/api/padiflow/v1/riwayat/'+kind+'/'+str(cfg['ids'][kind])+'/jeda';main='[data-riwayat-'+kind+']'
    for width in (390,1280):
     PROGRESS['stage']='NATIVE';native=await context(width,False);page=await native.new_page();expected={}
     for number in (1,2):
      response=await page.goto(origin+leaf+'?tab_detail=riwayat&halaman_jeda='+str(number),wait_until='networkidle');check(response.status==200,'BROWSER_NATIVE_HTTP')
      expected[number]=await page.locator('#riwayat-jeda').evaluate(SNAP)
     await native.close();c=await context(width,True);page=await c.new_page();errors=[];api_reads=[];documents=[]
     page.on('pageerror',lambda _:errors.append('PAGE_ERROR'))
     page.on('request',lambda q:api_reads.append(1) if q.url.startswith(origin+api) else None)
     page.on('request',lambda q:documents.append(1) if q.resource_type=='document' else None)
     await page.add_init_script(INIT)
     PROGRESS['stage']='REACT_INITIAL';response=await page.goto(origin+leaf,wait_until='networkidle');check(response.status==200,'BROWSER_REACT_HTTP')
     await page.locator('[data-react-jeda-ready="1"]').wait_for(state='attached');await page.get_by_role('tab',name='Riwayat',exact=True).click()
     check(await page.locator('#riwayat-jeda').evaluate(SNAP)==expected[1],'BROWSER_NATIVE_DOM_PARITY')
     initial=await page.evaluate('window.__gsBrowser');check(initial['removed']>=3 and initial['added']>=3 and initial['commit'] is not None,'BROWSER_REACT_COMMIT');check(not api_reads,'BROWSER_INITIAL_DUPLICATE_REST')
     await page.evaluate('(sel)=>{window.__gsMain=document.querySelector(sel)}',main)
     PROGRESS['stage']='PAGINATION';start=time.monotonic();await page.locator('#riwayat-jeda').get_by_role('link',name='Lebih lama',exact=True).click();await page.wait_for_url('**halaman_jeda=2**')
     await page.wait_for_function('(x)=>document.querySelector("#riwayat-jeda nav span")?.textContent===x',arg=expected[2]['page']);click_ms=(time.monotonic()-start)*1000
     check(await page.locator('#riwayat-jeda').evaluate(SNAP)==expected[2],'BROWSER_PAGE2_PARITY')
     check(await page.evaluate('(sel)=>window.__gsMain===document.querySelector(sel)',main) and len(api_reads)==1 and len(documents)==1,'BROWSER_REST_NODE_CUSTODY')
     PROGRESS['stage']='BACK';await page.go_back();await page.wait_for_function('(x)=>document.querySelector("#riwayat-jeda nav span")?.textContent===x',arg=expected[1]['page'])
     check(await page.locator('#riwayat-jeda').evaluate(SNAP)==expected[1] and len(api_reads)==2 and len(documents)==1 and await page.evaluate('(sel)=>window.__gsMain===document.querySelector(sel)',main),'BROWSER_BACK')
     PROGRESS['stage']='REFRESH';await page.reload(wait_until='networkidle');await page.locator('[data-react-jeda-ready="1"]').wait_for(state='attached');await page.get_by_role('tab',name='Riwayat',exact=True).click()
     check(await page.locator('#riwayat-jeda').evaluate(SNAP)==expected[1],'BROWSER_REFRESH')
     fit=await page.locator('#riwayat-jeda').evaluate('n=>n.getBoundingClientRect().right<=innerWidth+1');check(fit and not errors and result['business_writes']==0,'BROWSER_ERRORS_WRITES_OR_OVERFLOW')
     result['profiles'].append({'kind':kind,'width':width,'native_dom_parity':True,'react_commit':True,'rest_pagination':True,'back_refresh':True,'same_detail_node':True,'no_business_writes':True,'no_page_errors':True,'fits_viewport':True,'shell_ms':initial['shell'],'data_ms':initial['data'],'react_commit_ms':initial['commit'],'click_to_data_ms':round(click_ms,3)})
     if kind=='sosoh' and width==390:
      PROGRESS['stage']='FALLBACK'
      async def unavailable(route):await route.fulfill(status=503,content_type='application/json',body='{"detail":"Synthetic reader unavailable"}')
      await page.route(origin+api+'*',unavailable);await page.locator('#riwayat-jeda').get_by_role('link',name='Lebih lama',exact=True).click();await page.wait_for_url('**halaman_jeda=2**');await page.locator('[data-react-jeda-ready="1"]').wait_for(state='attached')
      check(await page.locator('#riwayat-jeda').evaluate(SNAP)==expected[2] and len(documents)>1,'BROWSER_503_NATIVE_FALLBACK');result['rest_503_native_fallback']=True
     result['page_errors']+=len(errors);await c.close()
   PROGRESS['stage']='COMPLETE';result['status']='PASS';validate_result(result,cfg['company']);return result
  finally:await browser.close()
def main():
 result={'status':'STOP','code':'BROWSER_NOT_COMPLETE'};path=Path(os.environ['GS_BROWSER_RESULT']);check(path.parent==Path('/proof'),'BROWSER_OUTPUT_SCOPE')
 try:
  cfgpath=Path(os.environ['GS_CFG']);check(cfgpath.parent==Path('/proof') and cfgpath.is_file() and not cfgpath.is_symlink() and cfgpath.stat().st_size<=65536,'BROWSER_CFG_SCOPE')
  cfg=json.loads(cfgpath.read_text());origin=os.environ['GS_ORIGIN'];validate_config(cfg,origin,os.environ['GS_OWNER'],int(os.environ['GS_COMPANY']))
  result=asyncio.run(asyncio.wait_for(execute(cfg,origin),timeout=38))
 except Exception as e:result={'status':'STOP','stage':PROGRESS['stage'],'code':str(e) if isinstance(e,AssertionError) and re.fullmatch('BROWSER_[A-Z0-9_]+',str(e)) else 'BROWSER_IMPORT_FAILED' if isinstance(e,ImportError) else 'BROWSER_TIMEOUT' if isinstance(e,TimeoutError) else 'BROWSER_EXECUTION_FAILED'}
 path.write_text(json.dumps(result));path.chmod(0o600);print('BROWSER_'+result['status']);return 0 if result['status']=='PASS' else 2
if __name__=='__main__':raise SystemExit(main())
