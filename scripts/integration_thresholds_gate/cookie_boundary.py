"""PREPARED ONLY. Non-auth cookie/guard boundary, never release acceptance.
Requires already admitted pinned QA browser image and an owned INTERNAL Docker
network with aliases app and app.test. No host ports, external network or DB.
"""
import asyncio,hashlib,json,os,secrets,threading,sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
EXPECTED_SESI='a1679bb3666ce4c224e8ff286035010cf834f999c8c73b3bebefb68d8f08a933'
CASES=(('original_app','app'),('reserved_test','app.test'),('loopback_control','127.0.0.1'))
def allowed_request(url,host):
 try:
  u=urlsplit(url)
  return u.scheme=='http' and u.hostname==host and u.port==9000 and not u.username and not u.password and u.path in ('/masuk','/sesi.js','/','/favicon.ico')
 except (ValueError,TypeError):return False
def page_html(nonce):
 assert len(nonce)==32 and all(x in '0123456789abcdef' for x in nonce)
 return ('<!doctype html><meta charset="utf-8"><title>Synthetic non-auth boundary</title>'
  '<div id="formulir-sesi" hidden data-aktif="0" data-token="non-auth-fixture" data-nonce="'+nonce+'"></div>'
  '<form style="margin-block-start:20rem" method="post" action="/masuk"><input name="username" required><input name="sandi" type="password" required>'
  '<button type="submit">Masuk</button></form><script src="/sesi.js"></script>').encode()
CASE_SECONDS=16
CONTEXT_CLOSE_SECONDS=3
TRIAD_SECONDS=3*(CASE_SECONDS+CONTEXT_CLOSE_SECONDS)+3
OBS=('cookie_present','nonce_matches','guard_loaded','client_guard_alert','button_visible','button_center_unobstructed','session_present','session_httponly','session_secure')
STEPS=('pending','context','fence','page','open','cookie','fill_username','fill_password','submit','guard_or_redirect','session','close','done')
CATEGORIES=('NONE','ACTION_TIMEOUT','CASE_ERROR','INFRASTRUCTURE','BUDGET_EXHAUSTED')
SCOPE='synthetic non-auth cookie/unchanged client guard only, NOT application or release gate'
def fresh_result():
 return dict(scope=SCOPE,passed=False,cases=[],receipts=[],external_requests=0,browser_started=False,webkit_version=None,browser_closed=False,owned_server_closed=False,infrastructure_failure=False,resources=None)
def checkpoint(result,path):
 # The file is a bounded journal, replaced before each action; no raw browser values.
 data=json.dumps(result,separators=(',',':')).encode();assert len(data)<=65536
 temp=path.with_suffix('.new');assert not path.is_symlink() and not temp.is_symlink()
 temp.write_bytes(data);temp.replace(path)
def case_complete(row):
 if row['status']!='ok' or row['category']!='NONE' or row['failed_step'] is not None:return False
 if any(type(row[k]) is not bool for k in OBS) or row['post_count'] not in (0,1) or not row['guard_loaded']:return False
 accepted=row['cookie_present'] and row['nonce_matches'] and row['post_count']==1 and row['session_present'] and row['session_httponly'] and not row['session_secure'] and not row['client_guard_alert']
 blocked=not row['cookie_present'] and not row['nonce_matches'] and row['post_count']==0 and not row['session_present'] and row['client_guard_alert']
 return accepted or (row['case']=='original_app' and blocked)
async def case_body(context,row,mark,state,result,host):
 async def fence(route):
  if allowed_request(route.request.url,host):await route.continue_()
  else:result['external_requests']+=1;await route.abort()
 mark('fence');await context.route('**/*',fence)
 mark('page');page=await context.new_page()
 page.set_default_timeout(4000);page.set_default_navigation_timeout(4000)
 mark('open');response=await page.goto('http://'+host+':9000/masuk?case='+row['case']);assert response.status==200
 mark('cookie');before=await page.evaluate("""() => {const n=('; '+document.cookie).split('; produksi_csrf=');const c=n.length===2?n.pop().split(';').shift():'';return {cookie_present:!!c,nonce_matches:!!c&&c===document.getElementById('formulir-sesi').dataset.nonce,guard_loaded:!!window.SESIFORM};}""")
 assert set(before)=={'cookie_present','nonce_matches','guard_loaded'} and all(type(v) is bool for v in before.values())
 row.update(before);assert row['guard_loaded']
 button=page.get_by_role('button',name='Masuk',exact=True)
 row.update(client_guard_alert=await page.locator('#sesi-berubah').count()>0,button_visible=await button.is_visible(),button_center_unobstructed=await button.evaluate("""e => {const r=e.getBoundingClientRect();const top=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return !!top&&(top===e||e.contains(top));}"""))
 mark('fill_username');await page.locator('input[name=username]').fill('synthetic-only')
 mark('fill_password');await page.locator('input[name=sandi]').fill('not-a-login')
 mark('submit');await button.click(timeout=5000) # ordinary user action, never force
 mark('guard_or_redirect')
 if row['nonce_matches']:await page.wait_for_url('http://'+host+':9000/',timeout=4000)
 else:await page.locator('#sesi-berubah').wait_for(state='visible',timeout=4000)
 mark('session');cookies=await context.cookies();session=next((c for c in cookies if c['name']=='probe_session'),None)
 row.update(session_present=bool(session),session_httponly=bool(session and session['httpOnly']),session_secure=bool(session and session['secure']),client_guard_alert=await page.locator('#sesi-berubah').count()>0)
async def collect_cases(browser,state,result,persist,body=case_body):
 end=asyncio.get_running_loop().time()+TRIAD_SECONDS
 for name,host in CASES:
  row=dict(case=name,status='pending',category='NONE',stage='pending',failed_step=None,post_count=0,**{k:None for k in OBS});result['cases'].append(row)
  def mark(step):
   assert step in STEPS
   row['stage']=step;row['post_count']=state[name]['post_count']
   result['receipts'].append(dict(row));assert len(result['receipts'])<=64;persist()
  context=None
  if not browser.is_connected() or result['infrastructure_failure']:
   row.update(status='skipped',category='INFRASTRUCTURE',failed_step='context');mark('done');continue
  if end-asyncio.get_running_loop().time()<CASE_SECONDS+CONTEXT_CLOSE_SECONDS:
   row.update(status='skipped',category='BUDGET_EXHAUSTED',failed_step='context');mark('done');continue
  async def run():
   nonlocal context
   row['status']='running';mark('context')
   context=await browser.new_context(service_workers='block',viewport={'width':1280,'height':720})
   await body(context,row,mark,state,result,host)
   row['status']='ok';row['post_count']=state[name]['post_count']
   if not case_complete(row):raise AssertionError()
  try:await asyncio.wait_for(run(),CASE_SECONDS)
  except Exception as error:
   row.update(status='timeout' if type(error).__name__=='TimeoutError' else 'error',category='ACTION_TIMEOUT' if type(error).__name__=='TimeoutError' else 'CASE_ERROR',failed_step=row['stage'])
   if row['stage'] in ('context','fence','page') or not browser.is_connected():row['category']='INFRASTRUCTURE';result['infrastructure_failure']=True
  finally:
   if context is not None:
    mark('close')
    try:await asyncio.wait_for(context.close(),CONTEXT_CLOSE_SECONDS)
    except Exception:row.update(status='error',category='INFRASTRUCTURE',failed_step='close');result['infrastructure_failure']=True
   mark('done')
async def execute():
 import importlib.metadata
 from playwright.async_api import async_playwright
 assert os.environ.get('PF_BOUNDARY_ONLY')=='1' and sys.platform=='linux'
 assert importlib.metadata.version('playwright')=='1.62.0'
 script=Path('/qa/sesi.js').read_bytes();assert hashlib.sha256(script).hexdigest()==EXPECTED_SESI
 assert not any(os.environ.get(x) for x in ('DATABASE_URL','INTERNAL_API_TOKEN','PRODUKSI_API_URL','CONSOLE_LOGIN_SECRET'))
 state={name:{'post_count':0} for name,_ in CASES};lock=threading.Lock()
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*args):pass
  def respond(self,status,body=b'',headers=()):
   self.send_response(status)
   for k,v in headers:self.send_header(k,v)
   self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(body)
  def do_GET(self):
   u=urlsplit(self.path)
   if u.path=='/favicon.ico':return self.respond(204)
   if u.path=='/sesi.js':return self.respond(200,script,(('Content-Type','application/javascript'),))
   if u.path=='/':return self.respond(200,b'Non-auth boundary reached',(('Content-Type','text/html'),))
   case=parse_qs(u.query).get('case',[''])[0]
   if u.path!='/masuk' or case not in state:return self.respond(404)
   nonce=secrets.token_hex(16)
   return self.respond(200,page_html(nonce),(('Content-Type','text/html'),('Set-Cookie','produksi_csrf='+nonce+'; Max-Age=31536000; Path=/; SameSite=Lax')))
  def do_POST(self):
   if urlsplit(self.path).path!='/masuk':return self.respond(404)
   host=self.headers.get('Host','').split(':',1)[0];case=next((name for name,h in CASES if host==h),None)
   length=int(self.headers.get('Content-Length','0'))
   if case is None or not 0<=length<=2048:return self.respond(400)
   self.rfile.read(length) # synthetic fields discarded, never application authentication
   with lock:state[case]['post_count']+=1
   self.respond(303,headers=(('Location','/'),('Set-Cookie','probe_session=non-auth-fixture; Path=/; SameSite=Lax; HttpOnly')))
 result=fresh_result();path=Path('/out/BOUNDARY.json');persist=lambda:checkpoint(result,path)
 server=None;thread=None;browser=None;manager=None;persist()
 try:
  server=ThreadingHTTPServer(('0.0.0.0',9000),Handler);server.daemon_threads=True;thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
  manager=async_playwright();pw=await asyncio.wait_for(manager.start(),10)
  assert '/webkit-2336/' in pw.webkit.executable_path
  browser=await pw.webkit.launch(headless=True,timeout=10000);result['browser_started']=True;result['webkit_version']=browser.version;persist()
  assert browser.version=='26.5'
  await collect_cases(browser,state,result,persist)
 except Exception:result['infrastructure_failure']=True;persist()
 finally:
  if browser is not None:
   try:await asyncio.wait_for(browser.close(),5);result['browser_closed']=True
   except Exception:result['infrastructure_failure']=True
  if manager is not None:
   try:await asyncio.wait_for(manager.stop(),5)
   except Exception:result['infrastructure_failure']=True
  if server is not None:
   server.shutdown();server.server_close();thread.join(1);result['owned_server_closed']=not thread.is_alive()
  try:
   cg=Path('/sys/fs/cgroup');assert Path('/proc/self/cgroup').read_text().strip()=='0::/'
   stats=lambda n:dict(x.split() for x in (cg/n).read_text().splitlines())
   cpu,events=stats('cpu.stat'),stats('memory.events')
   result['resources']=dict(memory_limit=int((cg/'memory.max').read_text()),memory_peak=int((cg/'memory.peak').read_text()),cpu_usage=int(cpu['usage_usec']),cpu_user=int(cpu['user_usec']),cpu_system=int(cpu['system_usec']),oom=int(events['oom']),oom_kill=int(events['oom_kill']))
  except Exception:result['infrastructure_failure']=True
  result['passed']=not result['infrastructure_failure'] and result['browser_started'] and result['browser_closed'] and result['owned_server_closed'] and result['external_requests']==0 and len(result['cases'])==3 and all(case_complete(row) for row in result['cases'])
  persist()
 return 0 if result['passed'] else 1

# Host runner: no checkout, app build, PostgreSQL, token or deployment calls.
import re,time,shutil,signal,importlib.util,urllib.request,urllib.error
REPOSITORY='hadimulyautama/penggilingan-beras'
BRANCH='refs/heads/codex/padiflow-integration-thresholds-image-v1'
MAIN='5be8b8f32caf401da7bbdbc060a56577b1aba240'
PARENT='24dda644fb7c826f70fe1f00a6a4d2ef87c50b0c'
WORKFLOW='.github/workflows/uji-rust-pelanggan.yml'
PROBE='scripts/integration_thresholds_gate/cookie_boundary.py'
BUILDKIT='moby/buildkit@sha256:8733a13224e377fe2559853a728b8fe73f07aa810a159bfd8120b0e83750c483'
HELPER_SHA='e72efce741ebb0d89909dc7052a474be3a64ecef467a1b1bd76bd72fed17406a'
SUPPORT={
 'gate.py':HELPER_SHA,
 'qa.Dockerfile':'7675325e60716078653927f2e2a5503d76807a6fbe425ddd993bdfe762ce7200',
 'browser-requirements.txt':'b900cc4d77ee2da12562075a98a3159ccfac15dfd593ade547f4e52b1f5cfc00',
 'sesi.js':EXPECTED_SESI,
}
SOURCE_END=None
class BoundaryFailure(Exception):pass
def source_expired(signum,frame):raise BoundaryFailure('SOURCE_BUDGET')
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):return None

def validate_context(env,event):
 for key,value in [('GITHUB_EVENT_NAME','workflow_dispatch'),('GITHUB_REF',BRANCH),('GITHUB_REPOSITORY',REPOSITORY),('RUNNER_OS','Linux'),('RUNNER_ARCH','X64'),('RUNNER_ENVIRONMENT','github-hosted'),('GITHUB_RUN_ATTEMPT','1')]:
  if env.get(key)!=value:raise BoundaryFailure('CONTEXT_GUARD')
 if not re.fullmatch('[0-9a-f]{40}',env.get('GITHUB_SHA','')) or not re.fullmatch('[0-9a-f]{64}',env.get('PF_COOKIE_PROBE_SHA','')):raise BoundaryFailure('HEAD_GUARD')
 if env.get('GITHUB_WORKFLOW_SHA')!=env['GITHUB_SHA'] or env.get('GITHUB_WORKFLOW_REF')!=REPOSITORY+'/'+WORKFLOW+'@'+BRANCH:raise BoundaryFailure('WORKFLOW_PROVENANCE')
 if not env.get('GITHUB_RUN_ID','').isdigit():raise BoundaryFailure('RUN_GUARD')
 if event.get('repository',{}).get('private') is not False or event.get('repository',{}).get('full_name')!=REPOSITORY or event.get('inputs',{}).get('cakupan')!='diagnosis':raise BoundaryFailure('EVENT_COST_SCOPE')

def checked_bytes(data,expected):
 if not isinstance(data,bytes) or hashlib.sha256(data).hexdigest()!=expected:raise BoundaryFailure('SOURCE_HASH')
 return data

def public_bytes(url):
 u=urlsplit(url)
 if u.scheme!='https' or u.hostname not in ('api.github.com','raw.githubusercontent.com') or u.port or u.username or u.password:raise BoundaryFailure('DOWNLOAD_SCOPE')
 remaining=40 if SOURCE_END is None else SOURCE_END-time.monotonic()
 if remaining<1:raise BoundaryFailure('SOURCE_BUDGET')
 req=urllib.request.Request(url,headers={'User-Agent':'PadiFlow-cookie-boundary'})
 try:
  with urllib.request.build_opener(NoRedirect()).open(req,timeout=min(8,remaining)) as response:data=response.read(2*1024*1024+1)
 except urllib.error.HTTPError as error:raise BoundaryFailure('SOURCE_ACCESS_DENIED' if error.code in (401,403) else 'SOURCE_HTTP_FAILED') from None
 except OSError:raise BoundaryFailure('SOURCE_NETWORK_FAILED') from None
 if SOURCE_END is not None and time.monotonic()>SOURCE_END:raise BoundaryFailure('SOURCE_BUDGET')
 if len(data)>2*1024*1024:raise BoundaryFailure('SOURCE_SIZE')
 return data

def public_json(path):return json.loads(public_bytes('https://api.github.com/repos/'+REPOSITORY+path))

def check_provenance(head,main,branch,commit,comparison,own_bytes):
 if main.get('object',{}).get('sha')!=MAIN or branch.get('object',{}).get('sha')!=head:raise BoundaryFailure('REF_MOVED')
 if commit.get('sha')!=head or [p.get('sha') for p in commit.get('parents',[])]!=[PARENT] or not re.fullmatch('[0-9a-f]{40}',commit.get('tree',{}).get('sha','')):raise BoundaryFailure('PARENT_TREE')
 if comparison.get('ahead_by')!=1 or comparison.get('behind_by')!=0 or comparison.get('total_commits')!=1:raise BoundaryFailure('COMMIT_DELTA')
 files=comparison.get('files',[])
 if len(files)!=2 or {r.get('filename') for r in files}!={WORKFLOW,PROBE}:raise BoundaryFailure('PATH_DELTA')
 row=next(r for r in files if r['filename']==PROBE)
 if row.get('status')!='modified' or next(r for r in files if r['filename']==WORKFLOW).get('status')!='modified':raise BoundaryFailure('PATH_STATUS')
 blob=hashlib.sha1(b'blob '+str(len(own_bytes)).encode()+b'\0'+own_bytes).hexdigest()
 if row.get('sha')!=blob:raise BoundaryFailure('PROBE_BLOB')
 return commit['tree']['sha']

def safe_probe(value,resource_check):
 required={'scope','passed','cases','receipts','external_requests','browser_started','webkit_version','browser_closed','owned_server_closed','infrastructure_failure','resources'}
 if not isinstance(value,dict) or set(value)!=required or value['scope']!=SCOPE:raise BoundaryFailure('PROBE_SCHEMA')
 for k in ('passed','browser_started','browser_closed','owned_server_closed','infrastructure_failure'):
  if type(value[k]) is not bool:raise BoundaryFailure('PROBE_SCHEMA')
 if value['webkit_version'] not in (None,'26.5') or type(value['external_requests']) is not int or not 0<=value['external_requests']<=64:raise BoundaryFailure('PROBE_VERSION_OR_NETWORK')
 rows=value['cases'];receipts=value['receipts']
 if not isinstance(rows,list) or len(rows)>3 or not isinstance(receipts,list) or len(receipts)>64:raise BoundaryFailure('PROBE_SCHEMA')
 fields=set(OBS)|{'case','status','category','stage','failed_step','post_count'}
 def checked(row):
  if not isinstance(row,dict) or set(row)!=fields or row['case'] not in {n for n,_ in CASES} or row['status'] not in ('pending','running','ok','timeout','error','skipped') or row['category'] not in CATEGORIES or row['stage'] not in STEPS or row['failed_step'] not in (None,)+STEPS:raise BoundaryFailure('PROBE_SCHEMA')
  if any(row[k] is not None and type(row[k]) is not bool for k in OBS) or type(row['post_count']) is not int or not 0<=row['post_count']<=2:raise BoundaryFailure('PROBE_SCHEMA')
  return dict(row)
 rows=[checked(row) for row in rows];receipts=[checked(row) for row in receipts]
 if [row['case'] for row in rows]!=[n for n,_ in CASES][:len(rows)] or any(row['case'] not in {r['case'] for r in rows} for row in receipts):raise BoundaryFailure('PROBE_SCHEMA')
 resource_ok=False
 try:resource_check(value['resources']);resource_ok=True
 except Exception:pass
 controls_complete=len(rows)==3 and all(case_complete(row) for row in rows[1:])
 complete=bool(resource_ok and controls_complete and all(case_complete(row) for row in rows) and value['passed'] and value['browser_started'] and value['browser_closed'] and value['owned_server_closed'] and not value['infrastructure_failure'] and value['external_requests']==0 and value['webkit_version']=='26.5')
 confirmed=(not rows[0]['cookie_present'] and rows[0]['post_count']==0 and rows[0]['client_guard_alert']) if complete else None
 return dict(diagnosis_completed=complete,origin_hypothesis_confirmed=confirmed,cases=rows,receipts=receipts,controls_complete=controls_complete,resource_ok=resource_ok,infrastructure_failure=value['infrastructure_failure'],external_requests=value['external_requests'],browser_started=value['browser_started'],browser_closed=value['browser_closed'],owned_server_closed=value['owned_server_closed'],webkit_version=value['webkit_version'],resources=value['resources'] if resource_ok else None,release_gate_passed=False,production=False,protocol_activated=False)
def emit_probe_result(gate,value,status,resource_check):
 # Both nonzero and zero exits traverse the same strict allowlist before any raise.
 summary=safe_probe(value,resource_check);summary['probe_exit_ok']=status==0
 if status:summary.update(diagnosis_completed=False,origin_hypothesis_confirmed=None)
 gate.state['verdict']=summary;gate.state['run_complete']=bool(status==0 and summary['diagnosis_completed']);gate.save()
 gate.emit('cookie_boundary_diagnosis',summary)
 if status or not summary['diagnosis_completed']:raise BoundaryFailure('PROBE_EXECUTION_FAILED')
 return summary

def load_helper(path):
 if path.is_symlink():raise BoundaryFailure('HELPER_PATH')
 checked_bytes(path.read_bytes(),HELPER_SHA)
 spec=importlib.util.spec_from_file_location('_pf_boundary_verified_gate_helpers',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

def gate_type(module):
 class CookieGate(module.Gate):
  def __init__(self,root,control):
   self.out=root;self.control=control;self.state_path=root/'state.json'
   if self.state_path.is_symlink():raise BoundaryFailure('STATE_PATH')
   self.state=json.loads(self.state_path.read_text()) if self.state_path.exists() else None
   self.manifest={'buildkit_image':BUILDKIT,'postgres_image':None};self.phase='initial';self.cleaning=False;self.sample_memory=0;self.sample_cpu=0
   if self.state and (not re.fullmatch('pf-cookie-[0-9]+-1-[0-9a-f]{16}',self.state.get('owner','')) or self.state.get('head')!=os.environ['GITHUB_SHA']):raise BoundaryFailure('STATE_OWNER')
   if self.state:
    owner=self.state['owner']
    if any(not isinstance(n,str) or not n.startswith(owner+'-') for k in ('containers','networks') for n in self.state.get(k,[])):raise BoundaryFailure('STATE_SCOPE')
    if self.state.get('builder') not in (None,owner+'-builder'):raise BoundaryFailure('STATE_SCOPE')
    if any(x.get('ref') not in (BUILDKIT,owner+'-browser') for x in self.state.get('images',[])):raise BoundaryFailure('STATE_SCOPE')
  def prepare(self,tree):
   if self.state:raise BoundaryFailure('DUPLICATE_RUN')
   self.docker('info','--format','{{.ServerVersion}}');self.docker('buildx','version');free=shutil.disk_usage(self.out).free
   if free<24*module.GIB:raise BoundaryFailure('DISK_INITIAL_MINIMUM')
   owner='pf-cookie-'+os.environ['GITHUB_RUN_ID']+'-1-'+secrets.token_hex(8)
   self.state=dict(owner=owner,deadline=time.time()+390,initial_free=free,head=os.environ['GITHUB_SHA'],tree=tree,containers=[],networks=[],images=[],builder=None,results=[],run_complete=False);self.save()
   self.emit('cookie_boundary_preflight',{'head':self.state['head'],'tree':tree,'parent':PARENT,'checked_paths':2,'initial_free_bytes':free,'checkout':False,'application_build':False,'postgres':False})
  def build_qa(self):
   self.phase='qa_browser_build';self.track_pinned_pull(BUILDKIT)
   builder=self.state['owner']+'-builder'
   _,names=self.docker('buildx','ls','--format','{{.Name}}')
   if builder in [v.rstrip('*') for v in names.splitlines()]:raise BoundaryFailure('BUILDER_EXISTS')
   _,volumes=self.docker('volume','ls','--format','{{.Name}}')
   if 'buildx_buildkit_'+builder+'0_state' in volumes.splitlines():raise BoundaryFailure('BUILDER_STATE_EXISTS')
   self.state['builder']=builder;self.save()
   self.docker('buildx','create','--name',builder,'--driver','docker-container','--driver-opt','image='+BUILDKIT,'--driver-opt','memory=8g','--driver-opt','memory-swap=8g',cap=90)
   tag=self.state['owner']+'-browser';iid=self.out/'browser.iid'
   if self.metadata('image',tag):raise BoundaryFailure('IMAGE_TAG_EXISTS')
   self.state['images'].append({'ref':tag,'id':None,'iid':'browser.iid'});self.save()
   context=self.out/'context'
   available=module.timeout_for(self.state['deadline'],270,minimum=150)
   build_cap=min(135,available-135) # preserve 135s for builder teardown, identity checks and the bounded triad
   self.emit('cookie_boundary_build_budget',{'cap_seconds':int(build_cap),'probe_reserve_seconds':135})
   self.docker('buildx','build','--builder',builder,'--platform','linux/amd64','--no-cache','--provenance=false','--load','--iidfile',str(iid),'-f',str(context/'qa.Dockerfile'),'-t',tag,str(context),cap=build_cap,log='qa-browser-build')
   expected=iid.read_text().strip();image=self.metadata('image',tag);module.check_loaded_id(image,expected)
   if image.get('Architecture')!='amd64' or image.get('Os')!='linux' or image.get('Config',{}).get('User')!='pwuser':raise BoundaryFailure('QA_IMAGE_CONFIG')
   self.state['browser_image']=expected;self.state['images'][-1]['id']=expected;self.save()
   self.docker('buildx','rm','--force',builder);self.state['builder']=None;self.save();self.emit('cookie_boundary_qa_image',{'image_id':expected,'recipe_sha256':SUPPORT['qa.Dockerfile'],'application_build':False})
  def run_probe(self):
   module.timeout_for(self.state['deadline'],1,minimum=120)
   self.phase='cookie_boundary_probe';network=self.state['owner']+'-net'
   if self.metadata('network',network):raise BoundaryFailure('NETWORK_EXISTS')
   self.reserve('networks',network);self.docker('network','create','--internal','--label',module.LABEL+'='+self.state['owner'],network);self.state['network']=network;self.save()
   out=self.out/'probe-output';out.mkdir();out.chmod(0o777);name=self.state['owner']+'-probe'
   if self.metadata('container',name):raise BoundaryFailure('CONTAINER_EXISTS')
   self.reserve('containers',name)
   status,_=self.docker('run','--name',name,'--label',module.LABEL+'='+self.state['owner'],'--network',network,'--network-alias','app','--network-alias','app.test','--memory','2g','--memory-swap','2g','--cpus','2','--init','--env','PF_BOUNDARY_ONLY=1','--mount',f'type=bind,src={Path(__file__).resolve()},dst=/qa/probe.py,readonly','--mount',f'type=bind,src={self.out}/sesi.js,dst=/qa/sesi.js,readonly','--mount',f'type=bind,src={out},dst=/out',self.state['browser_image'],'python','/qa/probe.py','--run-synthetic-boundary',cap=100,log='cookie-boundary-probe',allow=True)
   meta=self.metadata('container',name)
   if not meta or meta.get('Image')!=self.state['browser_image'] or meta.get('Config',{}).get('Labels',{}).get(module.LABEL)!=self.state['owner']:raise BoundaryFailure('CONTAINER_IDENTITY')
   result_file=out/'BOUNDARY.json'
   if result_file.is_symlink() or not result_file.resolve().is_relative_to(out.resolve()):raise BoundaryFailure('RESULT_PATH')
   if not result_file.is_file():
    self.emit('cookie_boundary_failure',{'result_missing':True,'exit_code':status});raise BoundaryFailure('PROBE_RESULT_MISSING')
   value=json.loads(result_file.read_text())
   emit_probe_result(self,value,status,module.check_resources)
  def cleanup(self):
   if not self.state:return True
   self.state['deadline']=time.time();ok=super().cleanup()
   for kind,key in [('container','containers'),('network','networks')]:
    for name in self.state[key]:
     if self.metadata(kind,name) is not None:ok=False
   for image in self.state['images']:
    if self.metadata('image',image['ref']) is not None:ok=False
   _,builders=self.docker('buildx','ls','--format','{{.Name}}')
   if self.state['owner']+'-builder' in [v.rstrip('*') for v in builders.splitlines()]:ok=False
   # Successful buildx rm removes its own state; verify exact owned volume too.
   volume='buildx_buildkit_'+self.state['owner']+'-builder0_state'
   _,volumes=self.docker('volume','ls','--format','{{.Name}}')
   if volume in volumes.splitlines():ok=False
   self.state['cleanup_ok']=ok;self.save();self.emit('cookie_boundary_cleanup_readback',{'ok':ok,'owned_only':True});return ok
 return CookieGate

def host_main(mode):
 global SOURCE_END
 env=os.environ;event=json.loads(Path(env['GITHUB_EVENT_PATH']).read_text());validate_context(env,event)
 suffix=env['GITHUB_RUN_ID']+'-1';temp=Path(env['RUNNER_TEMP']).resolve();root=Path(env['PF_COOKIE_OUT']);control=Path(env['PF_COOKIE_CONTROL'])
 if root!=temp/('pf-thresholds-cookie-'+suffix) or control!=temp/('pf-cookie-control-'+suffix) or root.is_symlink() or control.is_symlink() or not root.is_dir() or not control.is_dir():raise BoundaryFailure('DIRECTORY_SCOPE')
 own=checked_bytes(Path(__file__).read_bytes(),env['PF_COOKIE_PROBE_SHA'])
 helper=control/'gate_helpers.py';gate=None;good=False;failure=None
 try:
  if mode=='run':
   SOURCE_END=time.monotonic()+40
   signal.signal(signal.SIGALRM,source_expired);signal.alarm(40)
   tree=check_provenance(env['GITHUB_SHA'],public_json('/git/ref/heads/main'),public_json('/git/ref/heads/'+BRANCH.removeprefix('refs/heads/')),public_json('/git/commits/'+env['GITHUB_SHA']),public_json('/compare/'+PARENT+'...'+env['GITHUB_SHA']),own)
   for name,sha in SUPPORT.items():
    source=('hmu_tampilan/static/sesi.js' if name=='sesi.js' else 'scripts/integration_thresholds_gate/'+name)
    data=checked_bytes(public_bytes('https://raw.githubusercontent.com/'+REPOSITORY+'/'+PARENT+'/'+source),sha)
    target=helper if name=='gate.py' else root/'sesi.js' if name=='sesi.js' else root/'context'/name;target.parent.mkdir(exist_ok=True);target.write_bytes(data)
   signal.alarm(0)
   module=load_helper(helper);gate=gate_type(module)(root,control);gate.prepare(tree);gate.build_qa();gate.run_probe();good=True
  elif mode=='cleanup':
   if not (root/'state.json').exists():good=False # empty cleanup is not a completed diagnosis
   else:module=load_helper(helper);gate=gate_type(module)(root,control);good=bool(gate.state.get('run_complete'))
  else:raise BoundaryFailure('RUNNER_MODE')
 except Exception as error:failure=str(error) if re.fullmatch('[A-Z_]{1,64}',str(error)) else 'BOUNDARY_RUNNER_FAILED'
 finally:
  signal.alarm(0)
  clean=True
  if gate:
   try:clean=gate.cleanup()
   except Exception:clean=False
  elif (root/'state.json').exists():clean=False
  receipt={'diagnosis_completed':bool(good and clean),'origin_hypothesis_confirmed':gate.state.get('verdict',{}).get('origin_hypothesis_confirmed') if gate and gate.state else None,'cleanup_ok':clean,'release_gate_passed':False,'production':False,'protocol_activated':False,'failure_code':failure}
  print('PF_COOKIE_BOUNDARY_RECEIPT '+json.dumps(receipt,separators=(',',':')),flush=True)
  if mode=='cleanup' and clean:
   # Only our exact two directories. Never remove caller workspace or other artifacts.
   for directory in (root,control):
    if any(x.is_symlink() or not x.resolve().is_relative_to(directory.resolve()) for x in directory.rglob('*')):raise BoundaryFailure('FINAL_CLEANUP_PATH')
    shutil.rmtree(directory)
   print(json.dumps({'phase':'cookie_boundary_directories_removed','owned_only':True,'ok':not root.exists() and not control.exists()}),flush=True)
 return 0 if (good and clean and failure is None) or (mode=='cleanup' and clean and failure is None) else 1

if __name__=='__main__':
 if sys.argv[1:]==['--run-synthetic-boundary']:raise SystemExit(asyncio.run(execute()))
 if sys.argv[1:] in (['run'],['cleanup']):
  try:raise SystemExit(host_main(sys.argv[1]))
  except BoundaryFailure as error:print(json.dumps({'failure_code':str(error),'release_gate_passed':False}));raise SystemExit(1)
 raise SystemExit('Explicit admitted mode required')
