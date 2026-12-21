"""Prepared private WebKit mechanism diagnosis, not app/auth/release acceptance.
Needs the reviewed pinned QA image; do not install/launch an engine here.
"""
import asyncio,base64,hashlib,importlib.metadata,importlib.util,json,threading,mimetypes,os,sys,platform
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
HERE=Path(__file__).resolve().parent;OUT=Path('/out')
ORIGIN='http://app.test:9000';PATH='/barang-keluar/1/retur';VALIDITY=('valueMissing','typeMismatch','patternMismatch','tooLong','tooShort','rangeUnderflow','rangeOverflow','stepMismatch','badInput','customError')
RESULT={'diagnosis_completed':False,'release_passed':False,'app_auth_tested':False,'stock_writer_used':False,'cases':[],'external_categories':[],'browser_closed':False,'server_closed':False,'no_production':True}
POSTS=[];LOCK=threading.Lock();LABELS=('plain_valid','source_scroll_valid');RESPONSE_SECONDS=3
COUNTER_KEYS=('entered','expected_path','length_valid','accepted','rejected_path','rejected_length')
ALL_POST_ENTRIES=0
COUNTS={label:{k:0 for k in COUNTER_KEYS} for label in LABELS+('unattributed',)}
def error_category(e):
 return type(e).__name__ if type(e).__name__ in ('TimeoutError','AssertionError','Error','TargetClosedError','CancelledError','OSError') else 'other_exception'
def server_snapshot(label):
 with LOCK:
  selected=[r['facts'] for r in POSTS if r['case']==label]
  return {'total':{k:(ALL_POST_ENTRIES if k=='entered' else sum(r[k] for r in COUNTS.values())) for k in COUNTER_KEYS},'case':dict(COUNTS[label]),'unattributed':COUNTS['unattributed']['entered'],'facts':dict(selected[-1]) if selected else None}
def final_server_counts():
 with LOCK:return {label:dict(row) for label,row in COUNTS.items()}
def decision(result):
 rows=result.get('cases',[]);final=result.get('server_counts_final') or {}
 if result.get('failure_category') or result.get('server_error') or result.get('unmapped_resource_count') or result.get('resource_collection_failed') or not result.get('runtime_unchanged') or result.get('external_categories') or final.get('unattributed',{}).get('entered',0):return 'incomplete_stop'
 if any(r.get('case_error') or not r.get('server_count_measurable') or not r.get('post_state_available') for r in rows if not r.get('skipped_budget') and not r.get('skipped_basic_failure')):return 'incomplete_stop'
 if not rows or rows[0].get('case')!='plain_valid':return 'incomplete_stop'
 if not rows[0].get('passed'):return 'basic_failed_stop'
 if len(rows)!=2 or rows[1].get('case')!='source_scroll_valid' or rows[1].get('skipped_budget'):return 'incomplete_stop'
 return 'both_ok_not_application_acceptance' if rows[1].get('passed') else 'basic_ok_source_failed_investigate_context'
def classify_external(url):
 try:
  p=urlsplit(url)
  return 'google_fonts_stylesheet' if p.hostname=='fonts.googleapis.com' else 'google_fonts_font' if p.hostname=='fonts.gstatic.com' else 'other_external'
 except ValueError:return 'invalid_external'
def post_facts(body,cookie_header):
 values=parse_qs(body,keep_blank_values=True);jar=SimpleCookie();jar.load(cookie_header)
 return {'amount_800_00':values.get('jumlah')==['800.00'],'one_item':values.get('item_id')==['1'],'no_ticket':values.get('tiket_id')==[''],'csrf_body_present':bool(values.get('_csrf',[''])[0]),'csrf_cookie_present':'produksi_csrf' in jar,'session_cookie_present':'produksi_sesi' in jar,'device_cookie_present':'produksi_perangkat' in jar}
def runtime_identity():
 versions={n:importlib.metadata.version(n) for n in ('playwright','pyee','greenlet','typing_extensions','Jinja2','MarkupSafe')}
 assert sys.version_info[:2]==(3,12) and platform.machine()=='x86_64'
 assert versions=={'playwright':'1.62.0','pyee':'13.0.1','greenlet':'3.5.5','typing_extensions':'4.16.0','Jinja2':'3.1.6','MarkupSafe':'3.0.4'}
 return {'python':platform.python_version(),'python_binary_sha256':hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest(),'packages':versions,'render_modules':{n:hashlib.sha256(Path(importlib.util.find_spec(n).origin).read_bytes()).hexdigest() for n in ('jinja2','markupsafe','markupsafe._speedups')}}
def load_fixture():
 from render_public_form import render,form_fragment
 manifest=json.loads((HERE/'SOURCE-PINS.json').read_text());source=HERE/'public-source';body=render(source,manifest);fragment=form_fragment(body)
 assert hashlib.sha256(fragment.encode()).hexdigest()=='9d775012ef9f3acdc354efc440d55e4af918e11512eb419f616055e29f03962d'
 RESULT['canonical_form_sha256']=hashlib.sha256(fragment.encode()).hexdigest()
 head='<!doctype html><html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
 source_html=head+'<link rel="stylesheet" href="/static/app.css"></head><body class="padiflow-ui terik"><div class="bingkai"><main class="isi" id="isi-halaman">'+body+'</main></div></body></html>'
 plain='<!doctype html>\n<html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"><title>Synthetic no-JS observer control only</title></head><body>\n<form id="form-pengajuan-retur" action="/barang-keluar/1/retur" method="post">\n<input type="hidden" name="_csrf" value="synthetic-redacted-0">\n<input type="hidden" name="intent_id" value="synthetic-redacted-2">\n<input type="hidden" name="item_id" value="1">\n<label>Tiket<select name="tiket_id"><option value="">Tanpa tiket pada kontrol sintetis</option></select></label>\n<label>Jumlah<input name="jumlah" type="number" min="0" max="50000.00" step="0.01" value="800.00" inputmode="decimal" required></label>\n<label>Catatan<input name="catatan_item_1" maxlength="200"></label>\n<label>Catatan penerimaan<textarea name="catatan" maxlength="500"></textarea></label>\n<button type="submit">Simpan pengajuan retur</button>\n</form></body></html>\n'
 RESULT['plain_control_sha256']=hashlib.sha256(plain.encode()).hexdigest()
 assets={'/static/'+Path(row['path']).name:(source/row['path']).read_bytes() for row in manifest['sources'] if row['path'].endswith('.css')}
 return {'plain_valid':plain.encode(),'source_scroll_valid':source_html.encode()},assets
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*_):pass
 def respond(self,status,body,content='text/html; charset=utf-8',cookies=False):
  self.send_response(status);self.send_header('Content-Type',content);self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store')
  if cookies:
   label=parse_qs(urlsplit(self.path).query).get('qa_case',[None])[0]
   if label in LABELS:self.send_header('Set-Cookie','pf_qa_case='+label+'; Path=/; SameSite=Lax; HttpOnly')
   for name,http in [('produksi_csrf',False),('produksi_sesi',True),('produksi_perangkat',True)]:self.send_header('Set-Cookie',name+'=synthetic-diagnosis-only; Path=/; SameSite=Lax'+('; HttpOnly' if http else ''))
  self.end_headers();self.wfile.write(body)
 def do_GET(self):
  path=urlsplit(self.path).path
  if path==PATH:
   label=parse_qs(urlsplit(self.path).query).get('qa_case',[None])[0]
   if label not in LABELS:self.respond(404,b'unknown synthetic case','text/plain');return
   self.respond(200,PAGE[label],cookies=True)
  elif path=='/favicon.ico':self.respond(204,b'')
  elif path in ASSETS:self.respond(200,ASSETS[path],mimetypes.guess_type(path)[0] or 'application/octet-stream')
  else:RESULT['unmapped_resource_count']=RESULT.get('unmapped_resource_count',0)+1;self.respond(404,b'not part of synthetic replay','text/plain')
 def do_POST(self):
  global ALL_POST_ENTRIES
  with LOCK:ALL_POST_ENTRIES+=1
  # Count entry BEFORE path/length/body parsing; keep the existing rejection guards.
  jar=SimpleCookie()
  try:jar.load(self.headers.get('Cookie',''))
  except Exception:pass
  label=jar['pf_qa_case'].value if 'pf_qa_case' in jar and jar['pf_qa_case'].value in LABELS else 'unattributed'
  with LOCK:COUNTS[label]['entered']+=1
  try:path_ok=urlsplit(self.path).path==PATH
  except ValueError:path_ok=False
  try:length=int(self.headers.get('Content-Length','0'))
  except (ValueError,TypeError):length=0
  size_ok=0<length<8192
  with LOCK:
   COUNTS[label]['expected_path']+=int(path_ok);COUNTS[label]['length_valid']+=int(size_ok)
  if not path_ok:
   with LOCK:COUNTS[label]['rejected_path']+=1
   self.respond(404,b'not part of synthetic replay','text/plain');return
  if not size_ok:
   with LOCK:COUNTS[label]['rejected_length']+=1
   self.respond(400,b'invalid synthetic payload','text/plain');return
  facts=post_facts(self.rfile.read(length).decode('utf-8'),self.headers.get('Cookie',''))
  with LOCK:POSTS.append({'case':label,'facts':facts});COUNTS[label]['accepted']+=1
  self.respond(200,b'<p role="alert">Synthetic native POST observed</p>')
class SafeServer(ThreadingHTTPServer):
 def handle_error(self,*_):RESULT['server_error']=True

async def boundary(page):
 return await page.evaluate("""() => {
  const f=document.getElementById('form-pengajuan-retur'),q=f&&f.querySelector('input[name="jumlah"]'),b=f&&f.querySelector('button[type="submit"]'),isi=document.getElementById('isi-halaman');
  const keys=['valueMissing','typeMismatch','patternMismatch','tooLong','tooShort','rangeUnderflow','rangeOverflow','stepMismatch','badInput','customError'];
  const invalid=Object.fromEntries(keys.map(k=>[k,0]));
  for(const e of f?Array.from(f.elements):[]) if(e.willValidate) for(const k of keys) if(e.validity[k]) invalid[k]++;
  const r=b&&b.getBoundingClientRect(),inside=!!(r&&r.x+r.width/2>=0&&r.y+r.height/2>=0&&r.x+r.width/2<innerWidth&&r.y+r.height/2<innerHeight),hit=r&&document.elementFromPoint(r.x+r.width/2,r.y+r.height/2),a=document.activeElement;
  const active=a===q?'quantity':a===b?'button':a&&a.tagName==='TEXTAREA'?'textarea':a&&a.tagName==='SELECT'?'select':a===document.body?'body':a?'other':'none';
  const hitKind=!inside?'outside_viewport':!hit?'none':hit===b?'button':b&&b.contains(hit)?'button_child':hit===q?'quantity':hit===f?'form':hit===document.body||hit===document.documentElement?'root':'other';
  const round=x=>Math.round(x*10)/10,v=visualViewport;
  return {form_present:!!f,form_valid:!!(f&&f.matches(':valid')),quantity_800_00:!!(q&&q.value==='800.00'),quantity_step_mismatch:!!(q&&q.validity.stepMismatch),submit_owner_matches:!!(b&&b.form===f),submit_disabled:!!(b&&b.disabled),submit_center_hits:!!(b&&hit&&(b===hit||b.contains(hit))),invalid,
   effective_disabled:!!(b&&b.matches(':disabled')),disabled_fieldset_ancestor:!!(b&&b.closest('fieldset[disabled]')),method_post:!!(f&&f.method==='post'),action_expected:!!(f&&f.action==='http://app.test:9000/barang-keluar/1/retur'),target_self:!!(f&&(!f.target||f.target==='_self')),encoding_urlencoded:!!(f&&f.enctype==='application/x-www-form-urlencoded'),form_no_validate:!!(f&&f.noValidate),submit_no_validate:!!(b&&b.formNoValidate),stylesheets_present:!!document.querySelector('link[rel=stylesheet],style'),center_in_viewport:inside,isi_present:!!isi,wrapper_shape:!!(isi&&isi.parentElement.classList.contains('bingkai')),isi_overflow_auto:!!(isi&&['auto','scroll'].includes(getComputedStyle(isi).overflowY)),root_overflow_hidden:getComputedStyle(document.documentElement).overflowY==='hidden'&&getComputedStyle(document.body).overflowY==='hidden',active_kind:active,hit_kind:hitKind,
   geometry:{width:innerWidth,height:innerHeight,button_x:r?round(r.x):null,button_y:r?round(r.y):null,button_width:r?round(r.width):null,button_height:r?round(r.height):null,window_x:round(scrollX),window_y:round(scrollY),html_x:round(document.documentElement.scrollLeft),html_y:round(document.documentElement.scrollTop),body_x:round(document.body.scrollLeft),body_y:round(document.body.scrollTop),isi_x:isi?round(isi.scrollLeft):null,isi_y:isi?round(isi.scrollTop):null,visual_x:v?round(v.offsetLeft):null,visual_y:v?round(v.offsetTop):null,visual_scale:v?round(v.scale):null}};
 }""")
def case_budget_available(started):return asyncio.get_running_loop().time()-started<=31.5

async def run_case(browser,label,amount):
 row={'case':label,'passed':False,'native_post_events':[],'click_started':False,'click_returned':False,'click_error':None,'response_wait_started':False,'response_seen':False,'response_counts':{k:0 for k in ('2xx','3xx','4xx','5xx','other')},'response_wait_error':None,'post_count':None,'post_total_delta':None,'server_count_measurable':False,'case_error':None,'post_state_available':False,'context_closed':False,'failure_stage':None}
 RESULT['cases'].append(row);context=page=None;response=None;before=server_snapshot(label);stage='prepare'
 async def actions():
  nonlocal context,page,response,stage
  context=await browser.new_context(viewport={'width':375,'height':812},java_script_enabled=False,service_workers='block')
  async def fence(route):
   u=urlsplit(route.request.url)
   if u.scheme in ('http','https') and (u.hostname!='app.test' or u.port!=9000):RESULT['external_categories'].append(classify_external(route.request.url));await route.abort()
   else:await route.continue_()
  await context.route('**/*',fence)
  def event(request,kind):
   if request.url.split('?')[0]==ORIGIN+PATH and request.method=='POST':row['native_post_events'].append(kind)
  context.on('request',lambda request:event(request,'started'));context.on('requestfailed',lambda request:event(request,'failed'))
  page=await context.new_page();response=asyncio.get_running_loop().create_future()
  def observe_response(r):
   try:
    u=urlsplit(r.url);same=u.scheme=='http' and u.hostname=='app.test' and u.port==9000
   except ValueError:return
   if same and r.request.method=='POST':
    category=str(r.status//100)+'xx' if 200<=r.status<600 else 'other';row['response_counts'][category]+=1
    expected=r.url==ORIGIN+PATH and r.status==200
    row['response_seen']=row['response_seen'] or expected
    if not response.done():response.set_result(expected)
  page.on('response',observe_response)
  await page.goto(ORIGIN+PATH+'?tab_detail=barang&qa_case='+label+'#panel-barang',wait_until='domcontentloaded',timeout=4000)
  form=page.locator('#form-pengajuan-retur');await expect(form).to_be_visible(timeout=2500);await form.locator('input[name=jumlah]').fill(amount,timeout=1500);row['after_fill']=await boundary(page)
  button=form.get_by_role('button',name='Simpan pengajuan retur',exact=True);await button.scroll_into_view_if_needed(timeout=1500);row['before_click']=await boundary(page)
  stage='click';row['click_started']=True
  try:
   # Normal click and default navigation waiting: no force/no_wait_after override.
   await button.click(timeout=5000);row['click_returned']=True
  except Exception as e:row['click_error']=error_category(e);row['failure_stage']='click'
  if label in LABELS:
   stage='response';row['response_wait_started']=True
   try:row['response_seen']=bool(await asyncio.wait_for(asyncio.shield(response),timeout=RESPONSE_SECONDS))
   except Exception as e:row['response_wait_error']=error_category(e);row['failure_stage']=row['failure_stage'] or 'response'
 try:await asyncio.wait_for(actions(),timeout=16)
 except Exception as e:row['case_error']=error_category(e);row['failure_stage']=row['failure_stage'] or stage
 finally:
  if page:
   try:row['after_click']=await asyncio.wait_for(boundary(page),timeout=1.5);row['post_state_available']=True
   except Exception as e:row['post_state_error']=error_category(e);row['failure_stage']=row['failure_stage'] or 'post_state'
  if response and not response.done():response.cancel()
  categories=[k for k,v in row['response_counts'].items() if v];row['response_category']='none' if not categories else categories[0] if len(categories)==1 else 'multiple'
  if context:
   try:await asyncio.wait_for(context.close(),timeout=2);row['context_closed']=True
   except Exception as e:row['case_error']=row['case_error'] or error_category(e);row['failure_stage']=row['failure_stage'] or 'context_close'
  # Actual observer counters are read even when click/response/setup failed.
  try:
   after=server_snapshot(label);row['post_total_delta']=after['total']['entered']-before['total']['entered'];row['server_count_measurable']=after['unattributed']==before['unattributed']
   row['post_counters']={k:after['case'][k]-before['case'][k] for k in COUNTER_KEYS};row['post_count']=row['post_counters']['accepted'] if row['server_count_measurable'] else None
   if after['facts'] is not None:row['post_facts']=after['facts']
  except Exception:row['server_count_measurable']=False;row['post_count']=None
 before_state=row.get('before_click',{});context_ok=bool(before_state.get('wrapper_shape') and before_state.get('isi_present') and before_state.get('isi_overflow_auto') and before_state.get('root_overflow_hidden') and before_state.get('stylesheets_present')) if label=='source_scroll_valid' else not before_state.get('isi_present') and not before_state.get('root_overflow_hidden') and not before_state.get('stylesheets_present')
 semantics=all(before_state.get(k) for k in ('form_valid','submit_owner_matches','method_post','action_expected','target_self','encoding_urlencoded')) and not any(before_state.get(k) for k in ('effective_disabled','disabled_fieldset_ancestor','form_no_validate','submit_no_validate'))
 normal=semantics and context_ok and row['click_started'] and row['click_returned'] and not row['click_error'] and not row['case_error'] and row['context_closed'] and row['post_state_available'] and row['server_count_measurable']
 row['passed']=bool(normal and row['response_seen'] and row['response_counts']=={'2xx':1,'3xx':0,'4xx':0,'5xx':0,'other':0} and row['post_count']==1 and row['post_total_delta']==1 and row.get('post_counters')==dict(entered=1,expected_path=1,length_valid=1,accepted=1,rejected_path=0,rejected_length=0) and row.get('before_click',{}).get('form_valid') and row.get('before_click',{}).get('submit_owner_matches') and len(row.get('post_facts',{}))==7 and all(row['post_facts'].values()))
 if not row['passed'] and row['failure_stage'] is None:row['failure_stage']='assertion'
 return row

async def main():
 global PAGE,ASSETS,async_playwright,expect
 server=None;thread=None;started=asyncio.get_running_loop().time()
 try:
  RESULT['runtime_first']=runtime_identity()
  from playwright.async_api import async_playwright,expect
  PAGE,ASSETS=load_fixture()
  server=SafeServer(('0.0.0.0',9000),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
  async with async_playwright() as p:
   browser=await p.webkit.launch(headless=True,timeout=8000)
   try:
    RESULT['webkit_version']=browser.version;assert browser.version=='26.5'
    for label in LABELS:
     amount='800.00'
     if label=='source_scroll_valid' and not RESULT['cases'][0]['passed']:
      RESULT['cases'].append({'case':label,'passed':False,'native_post_events':[],'skipped_basic_failure':True,'post_count':None});break
     if not case_budget_available(started):
      RESULT['cases'].append({'case':label,'passed':False,'native_post_events':[],'skipped_budget':True,'post_count':None});continue
     await run_case(browser,label,amount)
   finally:await asyncio.wait_for(browser.close(),timeout=3);RESULT['browser_closed']=True
  RESULT['diagnosis_completed']=not RESULT.get('server_error') and not RESULT.get('unmapped_resource_count') and all(r['passed'] for r in RESULT['cases']) and len(RESULT['cases'])==2
 except BaseException as e:RESULT['failure_category']=type(e).__name__
 finally:
  try:RESULT['runtime_last']=runtime_identity();RESULT['runtime_unchanged']=RESULT.get('runtime_first')==RESULT['runtime_last']
  except Exception:RESULT['runtime_unchanged']=False
  if server:server.shutdown();server.server_close()
  if thread:thread.join(timeout=5)
  try:
   p=Path('/sys/fs/cgroup');d=lambda n:dict(x.split() for x in (p/n).read_text().splitlines());c=d('cpu.stat');e=d('memory.events')
   RESULT['resources']=dict(memory_limit=int((p/'memory.max').read_text()),memory_peak=int((p/'memory.peak').read_text()),cpu_usage=int(c['usage_usec']),cpu_user=int(c['user_usec']),cpu_system=int(c['system_usec']),oom=int(e['oom']),oom_kill=int(e['oom_kill']))
  except Exception:RESULT['resource_collection_failed']=True;RESULT['diagnosis_completed']=False
  RESULT['server_counts_final']=final_server_counts() if server else None;RESULT['all_post_entries']=ALL_POST_ENTRIES if server else None;RESULT['decision']=decision(RESULT)
  RESULT['server_closed']=not thread or not thread.is_alive();RESULT['external_counts']={k:RESULT['external_categories'].count(k) for k in sorted(set(RESULT['external_categories']))};del RESULT['external_categories']
  RESULT['no_production']=True;RESULT['release_passed']=False
  RESULT['diagnosis_completed']=bool(RESULT['diagnosis_completed'] and RESULT.get('runtime_unchanged') and not RESULT['external_counts'])
  (OUT/'PROBE-RESULT.json').write_text(json.dumps(RESULT,indent=2)+'\n');print('NATIVE_FORM_DIAGNOSTIC '+json.dumps(RESULT,separators=(',',':')))
 return 0 if RESULT['diagnosis_completed'] and RESULT.get('browser_closed') and RESULT['server_closed'] else 1
if __name__=='__main__':
 assert OUT.is_dir() and not OUT.is_symlink();raise SystemExit(asyncio.run(asyncio.wait_for(main(),timeout=60)))
