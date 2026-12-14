"""Synthetic-only image sidecar. Never a release/deployment operation."""
from pathlib import Path
import asyncio,hashlib,json,os,re,statistics,time
import httpx,asyncpg
from bs4 import BeautifulSoup
BASE=Path('/oracle');CAND=Path('/app')
SNAP="n=>({rows:Array.from(n.querySelectorAll('li')).map(x=>({title:x.querySelector('h3').textContent.trim(),person:x.querySelector('strong').textContent.trim(),values:Array.from(x.querySelectorAll('dd'),d=>d.textContent)})),paging:Array.from(n.querySelectorAll('nav a'),a=>({text:a.textContent,query:(()=>{const q=new URL(a.href).searchParams;q.delete('tab_detail');return '?'+q.toString()})(),hash:new URL(a.href).hash})),page:n.querySelector('nav span')?.textContent||'',dom:Array.from(n.querySelectorAll('*'),e=>[e.tagName.toLowerCase(),e.getAttribute('class')||'',e.getAttribute('aria-label')||'',e.tagName==='DT'?e.textContent:''])})"

def sha(v):return hashlib.sha256(v if isinstance(v,bytes) else json.dumps(v,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def canonical(res,role):
 origin=str(res.request.url).split('/',3)[:3];origin='/'.join(origin)
 text=res.text.replace(origin,'http://owned-native.test')
 for src in (BASE,CAND):
  h=sha((src/'frontend/riwayat-navigasi/dist/riwayat-nav.js').read_bytes());text=text.replace(h,'BUNDLE_VERSION').replace(h[:16],'BUNDLE_VERSION')
 def norm(value):
  if isinstance(value,str) and '<' in value:return clean_html(value)
  if isinstance(value,list):return [norm(x) for x in value]
  if isinstance(value,dict):return {k:norm(v) for k,v in value.items()}
  return value
 def clean_html(s):
  soup=BeautifulSoup(s,'html.parser')
  for el in soup.select('section[data-jeda-rest]'):
   assert el.get('data-jeda-rest','').startswith('/api/padiflow/v1/riwayat/pengeringan/')
   assert el.has_attr('data-jeda-seed');del el['data-jeda-rest'];del el['data-jeda-seed']
  return str(soup)
 soup=BeautifulSoup(clean_html(text),'html.parser');hosts={el.get('id'):norm(json.loads(el.string or el.get_text())) for el in soup.select('script[type="application/json"][id]')}
 expected=re.findall(r'id="(padi-[^"]+)"',(BASE/'app/web/templates/_kerangka_langsung_registry.html').read_text())
 assert len(expected)==24
 if role=='admin':assert all(h in hosts for h in expected)
 else:assert 'padi-kerangka-langsung' in hosts and set(hosts)<=set(expected)
 return {'main':str(soup.select_one('#isi-halaman') or soup.find('main')),'hosts':hosts,'chrome':{s:str(soup.select_one(s)) for s in ('header','nav','#laci','#formulir-sesi')},'links':[(x.get('href'),x.get_text(' ',strip=True)) for x in soup.select('a[href]')],'forms':[str(x) for x in soup.find_all('form')]}
async def browser_delta(origin,f):
 from playwright.async_api import async_playwright
 from urllib.parse import urlsplit
 snap=SNAP
 pagepath='/riwayat-pengeringan/'+str(f['ids'][0])+'?tab_detail=riwayat';rows=[];blocked=[];errors=[]
 async with async_playwright() as p:
  browser=await p.webkit.launch(headless=True)
  try:
   async def context(width,js=True,fail=False):
    ctx=await browser.new_context(viewport={'width':width,'height':1000},is_mobile=width==390,has_touch=width==390,java_script_enabled=js,service_workers='block')
    await ctx.add_cookies([{'name':f['cookie_name'],'value':f['cookies']['admin'],'url':origin},{'name':f['csrf_cookie_name'],'value':f['csrf_cookie'],'url':origin}])
    async def route(r):
     u=urlsplit(r.request.url)
     if u.netloc!=urlsplit(origin).netloc:return await r.abort()
     if r.request.method not in ('GET','HEAD','OPTIONS') and not u.path.startswith('/monitoring/'):
      blocked.append('BUSINESS_WRITE');return await r.abort()
     if fail and u.path.startswith('/api/padiflow/v1/riwayat/pengeringan/'):return await r.fulfill(status=503,body='{}',headers={'content-type':'application/json'})
     await r.continue_()
    await ctx.route('**/*',route);return ctx
   for width in (390,1280):
    oracle={};native=await context(width,False)
    try:
     pg=await native.new_page()
     for n in (1,2,7,13):
      res=await pg.goto(origin+pagepath+'&halaman_jeda='+str(n),wait_until='load');assert res.status==200
      oracle[n]=await pg.locator('#riwayat-jeda').evaluate(snap)
     assert not await pg.locator('[data-react-jeda-ready="1"]').count()
    finally:await native.close()
    ctx=await context(width)
    try:
     pg=await ctx.new_page();pg.on('pageerror',lambda e:errors.append(type(e).__name__))
     res=await pg.goto(origin+pagepath,wait_until='load');assert res.status==200
     await pg.locator('[data-react-jeda-ready="1"]').wait_for(state='attached');el=pg.locator('#riwayat-jeda');assert await el.evaluate(snap)==oracle[1]
     await el.get_by_role('link',name='Lebih lama').click();await pg.wait_for_function("document.querySelector('#riwayat-jeda nav span')?.textContent==='Halaman 2 / 13'")
     assert await el.evaluate(snap)==oracle[2]
     await pg.go_back();await pg.wait_for_function("document.querySelector('#riwayat-jeda nav span')?.textContent==='Halaman 1 / 13'");assert await el.evaluate(snap)==oracle[1]
     for n in (7,13):
      res=await pg.goto(origin+pagepath+'&halaman_jeda='+str(n),wait_until='load');assert res.status==200
      await pg.locator('[data-react-jeda-ready="1"]').wait_for(state='attached');assert await pg.locator('#riwayat-jeda').evaluate(snap)==oracle[n]
     await pg.reload(wait_until='load');await pg.locator('[data-react-jeda-ready="1"]').wait_for(state='attached');assert await pg.locator('#riwayat-jeda').evaluate(snap)==oracle[13]
    finally:await ctx.close()
    ctx=await context(width,True,True)
    try:
     pg=await ctx.new_page();await pg.goto(origin+pagepath,wait_until='load');await pg.locator('[data-react-jeda-ready="1"]').wait_for(state='attached')
     await pg.locator('#riwayat-jeda').get_by_role('link',name='Lebih lama').click();await pg.wait_for_url('**halaman_jeda=2*',wait_until='load');await pg.locator('[data-react-jeda-ready="1"]').wait_for(state='attached');assert await pg.locator('#riwayat-jeda').evaluate(snap)==oracle[2]
    finally:await ctx.close()
    rows.append({'width':width,'canonical_first_middle_last':True,'pagination_back_refresh':True,'rest_503_native_navigation_fallback':True,'no_js':True,'oracle_sha256':sha(oracle)})
   assert not errors and not blocked
   return {'browser':'WebKit '+browser.version,'profiles':rows,'page_errors':len(errors),'business_write_attempts':len(blocked),'external_requests_blocked':True,'timing_acceptance':False}
  finally:await browser.close()
def check(ok,code):
 if not ok:raise RuntimeError(code)
def inputs():
 p=Path(os.environ['DRYING_FIXTURE_CONFIG']);check(p.parent==Path('/proof') and not p.is_symlink(),'DRYING_CONFIG_PATH');cfg=json.loads(p.read_text());c=os.environ['GS_COMPANY'];check(re.fullmatch('gs-[0-9a-f]{16}',cfg['owner']) and c in ('141','142'),'DRYING_OWNER')
 f=json.loads((p.parent/('fixture-'+c+'.json')).read_text());check(f['owner']==cfg['owner'] and f['synthetic_pause_completion']=='all_closed_fixed_1s','DRYING_FIXTURE_IDENTITY');check(f['row_counts']=={'jeda_proces':2000,'jeda_catatan':672},'DRYING_PROFILE_VOLUME')
 url=cfg['databases'][c]['url'];check(url==os.environ['DATABASE_URL'] and url.startswith('postgresql+asyncpg://fixture:') and '@127.0.0.1:5432/uji_'+cfg['owner'].replace('-','_')+'_'+c in url,'DRYING_OWNED_DB')
 os.environ.update(f['env']);return cfg,f
async def fingerprints(cfg,f):
 c=await asyncpg.connect(os.environ['DATABASE_URL'].replace('postgresql+asyncpg://','postgresql://'),timeout=5)
 try:
  check((await c.fetchval('SHOW server_version')).startswith('18.6'),'DRYING_PG_VERSION');out={}
  async with c.transaction(readonly=True):
   for row in await c.fetch("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"):
    n=row['tablename'];check(re.fullmatch('[a-zA-Z0-9_]+',n),'DRYING_IDENTIFIER')
    if n in ('hmu_monitoring_sources','hmu_usage_events'):continue
    v=await c.fetchrow('SELECT count(*) AS n,md5(COALESCE(string_agg(md5(to_jsonb(t)::text),\'\' ORDER BY md5(to_jsonb(t)::text)),\'\')) AS hash FROM "'+n+'" t');out[n]={'n':v['n'],'hash':v['hash']}
  return {'sha256':sha(out),'table_count':len(out)}
 finally:await c.close()
async def probe(cfg,f,action):
 origin=os.environ['DRYING_ORIGIN'];mode=os.environ['DRYING_MODE'];check(mode in ('on','off','rollback','restore'),'DRYING_MODE')
 check(origin=='http://'+cfg['owner']+'-app-'+str(f['company'])+'-'+mode+':8080','DRYING_ORIGIN');on=mode in ('on','restore');base=mode=='rollback';out={'company':f['company'],'mode':mode,'roles':{},'canonical':{}}
 async with httpx.AsyncClient(base_url=origin,trust_env=False,timeout=30,follow_redirects=False) as h:
  deadline=time.monotonic()+70
  while True:
   try:
    q=await h.get('/health',timeout=2)
    if q.status_code==200 and q.json().get('status')=='ok' and q.json().get('company_id')==f['company'] and q.json().get('skema',{}).get('selaras'):break
   except (httpx.HTTPError,ValueError):pass
   check(time.monotonic()<deadline,'DRYING_HEALTH_TIMEOUT');await asyncio.sleep(.2)
  if action=='missing':
   h.cookies.set(f['cookie_name'],f['cookies']['admin']);url='/api/padiflow/v1/riwayat/pengeringan/'+str(f['ids'][0])+'/jeda';deadline=time.monotonic()+5
   while True:
    q=await h.get(url)
    if q.status_code==503:break
    check(time.monotonic()<deadline,'DRYING_MISSING_READER_NOT_CLOSED');await asyncio.sleep(.1)
   return {'missing_reader_status':503,'no_business_write':True}
  out['health']=True;leaf='/riwayat-pengeringan/'+str(f['ids'][0]);api='/api/padiflow/v1/riwayat/pengeringan/'+str(f['ids'][0])+'/jeda'
  for role in ('admin','g1','g2','foreign','guest'):
   h.cookies.clear();h.cookies.set(f['csrf_cookie_name'],f['csrf_cookie'])
   if role!='guest':h.cookies.set(f['cookie_name'],f['cookies'][role])
   q=await h.get(leaf+'?tab_detail=riwayat');out['roles'][role]={'html_status':q.status_code,'location':q.headers.get('location')}
   check(q.status_code==(200 if role in ('admin','g1') else 403 if role=='g2' else 303),'DRYING_HTML_ACCESS')
   if q.status_code==200:out['canonical'][role]=sha(canonical(q,role))
   if not base:
    j=await h.get(api);expected=200 if on and role in ('admin','g1') else 503 if role in ('admin','g1') else 403 if role=='g2' else 401
    check(j.status_code==expected,'DRYING_REST_ACCESS');out['roles'][role]['rest_status']=j.status_code
  h.cookies.clear();h.cookies.set(f['csrf_cookie_name'],f['csrf_cookie']);h.cookies.set(f['cookie_name'],f['cookies']['admin'])
  q=await h.get('/riwayat-pengeringan/'+str(f['pending_id']));check(q.status_code==303 and q.headers.get('location')=='/proses-aktif/pendinginan/SYN-PENDING','DRYING_PENDING_REDIRECT');out['pending_redirect']=True
  if on:
   for n in (1,2,7,13,999,-1):
    q=await h.get(api,params={'halaman_jeda':n,'actor':999,'company_id':999});check(q.status_code==200 and q.json()==f['oracle'][str(n)] and q.headers.get('cache-control')=='private, no-store','DRYING_ORACLE')
   out['canonical_pages']=[1,2,7,13,999,-1]
   check((await h.get('/api/padiflow/v1/riwayat/pengeringan/'+str(f['pending_id'])+'/jeda')).status_code==403,'DRYING_PENDING_API')
   if mode=='on':
    values=[]
    for i in range(123):
     n=(1,7,13)[i%3];t=time.monotonic();q=await h.get(api,params={'halaman_jeda':n});elapsed=(time.monotonic()-t)*1000;check(q.status_code==200 and q.json()==f['oracle'][str(n)],'DRYING_PROFILE_PARITY')
     if i>=3:values.append(elapsed)
    out['routine_rest']={'n':120,'p50_ms':statistics.median(values),'p95_ms':sorted(values)[113],'concurrency':1,'synthetic_owner_accepted':True};check(out['routine_rest']['p95_ms']<=200,'DRYING_API_P95')
    out['browser']=await browser_delta(origin,f)
   asset=await h.get('/riwayat-ui/riwayat-nav.js');check(asset.status_code==200 and sha(asset.content)==sha((CAND/'frontend/riwayat-navigasi/dist/riwayat-nav.js').read_bytes()),'DRYING_ASSET');out['bundle_sha256']=sha(asset.content)
 return out
async def main():
 cfg,f=inputs();action=os.environ['DRYING_ACTION'];check(action in ('fingerprint','read','missing'),'DRYING_ACTION')
 return await (fingerprints(cfg,f) if action=='fingerprint' else probe(cfg,f,action))
if __name__=='__main__':
 path=Path(os.environ['DRYING_RESULT']);check(path.parent==Path('/proof') and not path.exists(),'DRYING_RESULT_PATH')
 try:value=asyncio.run(main())
 except BaseException as e:
  import traceback
  frames=[{'file':Path(x.filename).name,'line':x.lineno,'function':x.name} for x in traceback.extract_tb(e.__traceback__)[-5:]]
  value={'status':'STOP','reason':str(e) if re.fullmatch('DRYING_[A-Z_]{1,64}',str(e)) else 'DRYING_WORKER_'+type(e).__name__.upper(),'frames':frames};path.write_text(json.dumps(value));path.chmod(0o600);raise SystemExit(1)
 path.write_text(json.dumps({'status':'PASS','data':value},allow_nan=False));path.chmod(0o600)
