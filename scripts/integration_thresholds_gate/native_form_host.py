"""Prepared official single-job diagnosis. No app/PG build or publication.
Source fetch is bounded to immutable public GitHub files. No fallback on denial.
"""
import hashlib,importlib.util,json,os,re,secrets,shutil,signal,sys,time,urllib.request,urllib.error,urllib.parse
from pathlib import Path
REPOSITORY='hadimulyautama/penggilingan-beras';BRANCH='refs/heads/codex/padiflow-integration-thresholds-image-v1';WORKFLOW='.github/workflows/uji-rust-pelanggan.yml'
PARENT='5381b80994a1d3bbf74f14c7cf503220956729d5';SOURCE='76d53828f767f75b1094eff1ef45568c9d664e85';MAIN='5be8b8f32caf401da7bbdbc060a56577b1aba240'
PREFIX='scripts/integration_thresholds_gate/'
HELPER_SHA='e9de8a6be483b8cd5f60095a9c2dc2c48303058b658ad235cf5b22b03e55d35b'
BUILDKIT='moby/buildkit@sha256:8733a13224e377fe2559853a728b8fe73f07aa810a159bfd8120b0e83750c483'
FORM_SHA='9d775012ef9f3acdc354efc440d55e4af918e11512eb419f616055e29f03962d'
# Updated from the sealed local proposal, not obtained from render data.
SUPPORT={'native_form_probe.py': '5924a48c372d86567e09878623f9b33eb8e321ba26d3eef817b9ba1ef4c34c20', 'render_public_form.py': '7ac90d1bf5e4a5fcf13c3944a3c89386ba6cc593271fc6bba5f71d90fad62beb', 'SOURCE-PINS.json': '4dd43f86b067493bc15bb3965b1684570f895d99a4c3d84e0d177d6106cbf7a9', 'native-form-qa.Dockerfile': '79f4c5e8044b0a0bc6a389d6e5fcbc88358c91d6efabee3c72ac0cf1717c4472', 'native-form-requirements.txt': '3540f76472bce024a4677d7705e06f0420316ac598208c51a154fdcde1205f2e'}
class Failure(Exception):pass
class NoRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,*args,**kwargs):return None
SOURCE_END=None
def checked(data,expected):
 if not isinstance(data,bytes) or hashlib.sha256(data).hexdigest()!=expected:raise Failure('SOURCE_HASH')
 return data
def fetched(url):
 u=urllib.parse.urlsplit(url)
 if u.scheme!='https' or u.hostname not in ('raw.githubusercontent.com','api.github.com') or u.username or u.password or u.port:raise Failure('FETCH_SCOPE')
 remaining=SOURCE_END-time.monotonic()
 if remaining<1:raise Failure('SOURCE_BUDGET')
 try:
  with urllib.request.build_opener(NoRedirect()).open(urllib.request.Request(url,headers={'User-Agent':'PadiFlow-native-form-diagnosis'}),timeout=min(8,remaining)) as r:data=r.read(2*1024*1024+1)
 except urllib.error.HTTPError as e:raise Failure('SOURCE_ACCESS_DENIED' if e.code in (401,403) else 'SOURCE_HTTP_FAILED') from None
 except OSError:raise Failure('SOURCE_NETWORK_FAILED') from None
 if len(data)>2*1024*1024 or time.monotonic()>SOURCE_END:raise Failure('SOURCE_SIZE_OR_BUDGET')
 return data
def public_json(path):return json.loads(fetched('https://api.github.com/repos/'+REPOSITORY+path))
def validate_context(env,event):
 for k,v in [('GITHUB_EVENT_NAME','workflow_dispatch'),('GITHUB_REF',BRANCH),('GITHUB_REPOSITORY',REPOSITORY),('RUNNER_OS','Linux'),('RUNNER_ARCH','X64'),('RUNNER_ENVIRONMENT','github-hosted'),('GITHUB_RUN_ATTEMPT','1')]:
  if env.get(k)!=v:raise Failure('CONTEXT_SCOPE')
 if not re.fullmatch('[0-9a-f]{40}',env.get('GITHUB_SHA','')) or not re.fullmatch('[0-9a-f]{64}',env.get('PF_FORM_HOST_SHA','')):raise Failure('HEAD_SCOPE')
 if env.get('GITHUB_WORKFLOW_SHA')!=env['GITHUB_SHA'] or env.get('GITHUB_WORKFLOW_REF')!=REPOSITORY+'/'+WORKFLOW+'@'+BRANCH:raise Failure('WORKFLOW_PROVENANCE')
 if not env.get('GITHUB_RUN_ID','').isdigit():raise Failure('RUN_SCOPE')
 if event.get('repository',{}).get('private') is not False or event.get('repository',{}).get('full_name')!=REPOSITORY or event.get('inputs',{}).get('cakupan')!='diagnosis':raise Failure('EVENT_SCOPE')
 if any(env.get(k) for k in ('DATABASE_URL','INTERNAL_API_TOKEN','PRODUKSI_API_URL','CONSOLE_LOGIN_SECRET')):raise Failure('SECRET_SCOPE')
def paths(env):
 temp=Path(env['RUNNER_TEMP']).resolve();suffix=env['GITHUB_RUN_ID']+'-1';root=Path(env['PF_FORM_OUT']);control=Path(env['PF_FORM_CONTROL'])
 if root!=temp/('pf-thresholds-native-'+suffix) or control!=temp/('pf-native-control-'+suffix) or root.is_symlink() or control.is_symlink() or not root.is_dir() or not control.is_dir():raise Failure('DIRECTORY_SCOPE')
 return root,control
def provenance(head,own):
 main=public_json('/git/ref/heads/main');branch=public_json('/git/ref/heads/'+BRANCH.removeprefix('refs/heads/'));commit=public_json('/git/commits/'+head);diff=public_json('/compare/'+PARENT+'...'+head)
 if main.get('object',{}).get('sha')!=MAIN or branch.get('object',{}).get('sha')!=head:raise Failure('REF_MOVED')
 if commit.get('sha')!=head or [p.get('sha') for p in commit.get('parents',[])]!=[PARENT]:raise Failure('PARENT')
 expected={WORKFLOW,PREFIX+'native_form_host.py',PREFIX+'native_form_probe.py'}
 files=diff.get('files',[])
 if diff.get('ahead_by')!=1 or diff.get('behind_by')!=0 or diff.get('total_commits')!=1 or len(files)!=len(expected) or {r.get('filename') for r in files}!=expected:raise Failure('PATH_SCOPE')
 for row in files:
  if row.get('status')!='modified':raise Failure('QA_PATH_STATUS')
 row=next(r for r in files if r['filename']==PREFIX+'native_form_host.py')
 if row.get('sha')!=hashlib.sha1(b'blob '+str(len(own)).encode()+b'\0'+own).hexdigest():raise Failure('HOST_BLOB')
 return commit['tree']['sha']
def sanitize(value):
 if not isinstance(value,dict):raise ValueError('PROBE_RESULT_SHAPE')
 safe={k:value.get(k) for k in ('diagnosis_completed','release_passed','app_auth_tested','stock_writer_used','browser_closed','server_closed','no_production')}
 if any(type(v) is not bool for v in safe.values()) or safe['release_passed'] or safe['app_auth_tested'] or safe['stock_writer_used'] or not safe['no_production']:raise ValueError('PROBE_RESULT_SCOPE')
 safe['webkit_version']=value.get('webkit_version') if value.get('webkit_version')=='26.5' else None
 safe['decision']=value.get('decision') if value.get('decision') in ('basic_failed_stop','basic_ok_source_failed_investigate_context','both_ok_not_application_acceptance','incomplete_stop') else 'incomplete_stop'
 final=value.get('server_counts_final')
 safe['server_counts_final']={k:counter_safe(final[k]) for k in LABELS+('unattributed',)} if isinstance(final,dict) and set(final)==set(LABELS+('unattributed',)) else None
 safe['all_post_entries']=value.get('all_post_entries') if type(value.get('all_post_entries')) is int and 0<=value['all_post_entries']<=100 else None
 safe['cases']=[]
 for r in value.get('cases',[]):
  if r.get('case') not in ('plain_valid','source_scroll_valid') or type(r.get('passed')) is not bool:raise ValueError('CASE_SCOPE')
  row={'case':r['case'],'passed':r['passed']}
  for key in ('click_started','click_returned','response_wait_started','response_seen','server_count_measurable','post_state_available','context_closed','skipped_budget','skipped_basic_failure'):
   if key in r:
    if type(r[key]) is not bool:raise ValueError('CASE_MARKER_SHAPE')
    row[key]=r[key]
  for key in ('post_count','post_total_delta'):
   v=r.get(key)
   if v is not None and (type(v) is not int or not 0<=v<=100):raise ValueError('POST_COUNTER_SHAPE')
   row[key]=v
  for key in ('click_error','response_wait_error','case_error','post_state_error'):
   if key in r:row[key]=r[key] if r[key] in (None,'TimeoutError','AssertionError','Error','TargetClosedError','CancelledError','OSError','other_exception') else 'other_exception'
  row['failure_stage']=r.get('failure_stage') if r.get('failure_stage') in (None,'prepare','click','response','context_close','post_state','assertion') else 'unknown_stage'
  responses=r.get('response_counts')
  if responses is not None:
   if not isinstance(responses,dict) or set(responses)!={'2xx','3xx','4xx','5xx','other'} or any(type(v) is not int or not 0<=v<=100 for v in responses.values()):raise ValueError('RESPONSE_CATEGORY_SHAPE')
   row['response_counts']=dict(responses)
   categories=[k for k,v in responses.items() if v];category='none' if not categories else categories[0] if len(categories)==1 else 'multiple'
   if r.get('response_category')!=category:raise ValueError('RESPONSE_CATEGORY_RELATION')
   row['response_category']=category
  row['native_post_events']=[v for v in r.get('native_post_events',[])[:4] if v in ('started','failed')]
  for k in ('after_fill','before_click','after_click'):
   v=r.get(k)
   if isinstance(v,dict):
    row[k]=boundary_safe(v)
  counters=r.get('post_counters')
  if counters is not None:row['post_counters']=counter_safe(counters)
  p=r.get('post_facts',{});keys=('amount_800_00','one_item','no_ticket','csrf_body_present','csrf_cookie_present','session_cookie_present','device_cookie_present')
  if isinstance(p,dict) and set(p)==set(keys) and all(type(x) is bool for x in p.values()):row['post_facts']=dict(p)
  safe['cases'].append(row)
 if len(safe['cases'])>2:raise ValueError('CASE_COUNT')
 resources=value.get('resources');keys={'memory_limit','memory_peak','cpu_usage','cpu_user','cpu_system','oom','oom_kill'}
 safe['resources']=dict(resources) if isinstance(resources,dict) and set(resources)==keys and all(type(v) is int and 0<=v<=2**64 for v in resources.values()) else None
 return safe
def external_counts_safe(value):
 allowed={'google_fonts_stylesheet','google_fonts_font','other_external','invalid_external'}
 if not isinstance(value,dict) or not set(value)<=allowed or any(type(v) is not int or not 0<=v<=100 for v in value.values()):return None
 return dict(value)
COUNTER_KEYS=('entered','expected_path','length_valid','accepted','rejected_path','rejected_length')
LABELS=('plain_valid','source_scroll_valid')
def counter_safe(value):
 if not isinstance(value,dict) or set(value)!=set(COUNTER_KEYS) or any(type(v) is not int or not 0<=v<=100 for v in value.values()):raise ValueError('POST_COUNTER_SHAPE')
 if value['accepted']>min(value['entered'],value['expected_path'],value['length_valid']) or value['expected_path']>value['entered'] or value['length_valid']>value['entered'] or value['rejected_path']+value['rejected_length']+value['accepted']>value['entered']:raise ValueError('POST_COUNTER_RELATION')
 return dict(value)
def boundary_safe(value):
 bools=('form_present','form_valid','quantity_800_00','quantity_step_mismatch','submit_owner_matches','submit_disabled','submit_center_hits','effective_disabled','disabled_fieldset_ancestor','method_post','action_expected','target_self','encoding_urlencoded','form_no_validate','submit_no_validate','center_in_viewport','stylesheets_present','isi_present','wrapper_shape','isi_overflow_auto','root_overflow_hidden')
 out={k:value.get(k) for k in bools}
 if any(type(v) is not bool for v in out.values()):raise ValueError('BOUNDARY_SHAPE')
 for key,allowed in [('active_kind',('quantity','button','textarea','select','body','other','none')),('hit_kind',('outside_viewport','none','button','button_child','quantity','form','root','other'))]:
  if value.get(key) not in allowed:raise ValueError('BOUNDARY_CATEGORY')
  out[key]=value[key]
 invalid=value.get('invalid');geometry=value.get('geometry');geo=('width','height','button_x','button_y','button_width','button_height','window_x','window_y','html_x','html_y','body_x','body_y','isi_x','isi_y','visual_x','visual_y','visual_scale')
 if not isinstance(invalid,dict) or set(invalid)!=set(render_public_form_validity()) or any(type(v) is not int or not 0<=v<=100 for v in invalid.values()):raise ValueError('VALIDITY_SHAPE')
 if not isinstance(geometry,dict) or set(geometry)!=set(geo) or any(v is not None and (type(v) not in (int,float) or not -1000000<=v<=1000000) for v in geometry.values()):raise ValueError('GEOMETRY_SHAPE')
 out['invalid']=dict(invalid);out['geometry']=dict(geometry);return out

def complete_mechanism(safe):
 cases=safe['cases']
 if safe.get('all_post_entries')!=2:return False
 if len(cases)!=2 or [r['case'] for r in cases]!=list(LABELS):return False
 expected=dict(entered=1,expected_path=1,length_valid=1,accepted=1,rejected_path=0,rejected_length=0)
 final=safe.get('server_counts_final')
 if not final or any(final.get(k)!=expected for k in LABELS) or any(final.get('unattributed',{}).values()):return False
 for r in cases:
  if r.get('response_counts')!={'2xx':1,'3xx':0,'4xx':0,'5xx':0,'other':0} or r.get('response_category')!='2xx':return False
  if not r['passed'] or r.get('post_count')!=1 or r.get('post_total_delta')!=1 or r.get('post_counters')!=expected or not all(r.get(k) for k in ('click_started','click_returned','response_wait_started','response_seen','server_count_measurable','post_state_available','context_closed')) or any(r.get(k) for k in ('click_error','response_wait_error','case_error','skipped_budget','skipped_basic_failure')):return False
  before=r.get('before_click',{})
  if not all(before.get(k) for k in ('form_valid','submit_owner_matches','method_post','action_expected','target_self','encoding_urlencoded')) or any(before.get(k) for k in ('effective_disabled','disabled_fieldset_ancestor','form_no_validate','submit_no_validate')) or len(r.get('post_facts',{}))!=7 or not all(r['post_facts'].values()):return False
  if r['case']=='source_scroll_valid' and not all(before.get(k) for k in ('isi_present','wrapper_shape','isi_overflow_auto','root_overflow_hidden','stylesheets_present')):return False
  if r['case']=='plain_valid' and any(before.get(k) for k in ('isi_present','root_overflow_hidden','stylesheets_present')):return False
 return safe.get('decision')=='both_ok_not_application_acceptance'
def render_public_form_validity():return ('valueMissing','typeMismatch','patternMismatch','tooLong','tooShort','rangeUnderflow','rangeOverflow','stepMismatch','badInput','customError')
def load_helper(path):
 if path.is_symlink():raise Failure('HELPER_PATH')
 checked(path.read_bytes(),HELPER_SHA);spec=importlib.util.spec_from_file_location('_native_verified_gate',path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def runtime_safe(value):
 versions={'playwright':'1.62.0','pyee':'13.0.1','greenlet':'3.5.5','typing_extensions':'4.16.0','Jinja2':'3.1.6','MarkupSafe':'3.0.4'}
 if not isinstance(value,dict) or set(value)!={'python','python_binary_sha256','packages','render_modules'}:return None
 if not isinstance(value['python'],str) or not re.fullmatch(r'3\.12\.[0-9]+',value['python']) or value['packages']!=versions:return None
 if not isinstance(value['python_binary_sha256'],str) or not re.fullmatch('[0-9a-f]{64}',value['python_binary_sha256']):return None
 modules=value['render_modules']
 if not isinstance(modules,dict) or set(modules)!={'jinja2','markupsafe','markupsafe._speedups'} or any(not isinstance(v,str) or not re.fullmatch('[0-9a-f]{64}',v) for v in modules.values()):return None
 return {'python':value['python'],'python_binary_sha256':value['python_binary_sha256'],'packages':dict(versions),'render_modules':dict(modules)}
def gate_type(module):
 class NativeGate(module.Gate):
  def __init__(self,root,control):
   self.out=root;self.control=control;self.state_path=root/'state.json'
   if self.state_path.is_symlink():raise Failure('STATE_PATH')
   self.state=json.loads(self.state_path.read_text()) if self.state_path.exists() else None
   self.manifest={'buildkit_image':BUILDKIT,'postgres_image':None};self.phase='initial';self.cleaning=False;self.sample_memory=0;self.sample_cpu=0
   if self.state:
    owner=self.state.get('owner','')
    if not re.fullmatch('pf-native-'+os.environ['GITHUB_RUN_ID']+'-1-[0-9a-f]{16}',owner) or self.state.get('head')!=os.environ['GITHUB_SHA']:raise Failure('STATE_OWNER')
    if any(not isinstance(n,str) or not n.startswith(owner+'-') for k in ('containers','networks') for n in self.state.get(k,[])):raise Failure('STATE_SCOPE')
    if self.state.get('builder') not in (None,owner+'-builder') or any(r.get('ref') not in (BUILDKIT,owner+'-browser') for r in self.state.get('images',[])):raise Failure('STATE_SCOPE')
  def prepare(self,tree):
   if self.state:raise Failure('DUPLICATE_RUN')
   free=shutil.disk_usage(self.out).free
   if free<24*module.GIB:raise Failure('DISK_INITIAL_MINIMUM')
   owner='pf-native-'+os.environ['GITHUB_RUN_ID']+'-1-'+secrets.token_hex(8)
   self.state=dict(owner=owner,deadline=time.time()+390,initial_free=free,head=os.environ['GITHUB_SHA'],tree=tree,containers=[],networks=[],images=[],builder=None,results=[],run_complete=False);self.save()
   self.docker('info','--format','{{.ServerVersion}}');self.docker('buildx','version')
   self.emit('native_form_preflight',{'head':self.state['head'],'tree':tree,'parent':PARENT,'source_commit':SOURCE,'initial_free_bytes':free,'application_build':False,'postgres':False})
  def build_qa(self):
   self.phase='qa_browser_build';self.track_pinned_pull(BUILDKIT);owner=self.state['owner'];builder=owner+'-builder'
   _,names=self.docker('buildx','ls','--format','{{.Name}}');_,volumes=self.docker('volume','ls','--format','{{.Name}}')
   if builder in [v.rstrip('*') for v in names.splitlines()] or 'buildx_buildkit_'+builder+'0_state' in volumes.splitlines():raise Failure('BUILDER_EXISTS')
   self.state['builder']=builder;self.save();self.docker('buildx','create','--name',builder,'--driver','docker-container','--driver-opt','image='+BUILDKIT,'--driver-opt','memory=8g','--driver-opt','memory-swap=8g',cap=90)
   tag=owner+'-browser';iid=self.out/'browser.iid'
   if self.metadata('image',tag):raise Failure('IMAGE_EXISTS')
   self.state['images'].append({'ref':tag,'id':None,'iid':'browser.iid'});self.save()
   available=module.timeout_for(self.state['deadline'],270,minimum=150);cap=min(135,available-135)
   self.emit('native_form_build_budget',{'qa_build_cap_seconds':int(cap),'probe_reserve_seconds':135,'application_build':False})
   self.docker('buildx','build','--builder',builder,'--platform','linux/amd64','--no-cache','--provenance=false','--load','--iidfile',str(iid),'-f',str(self.control/'native-form-qa.Dockerfile'),'-t',tag,str(self.control),cap=cap,log='qa-browser-build')
   expected=iid.read_text().strip();image=self.metadata('image',tag);module.check_loaded_id(image,expected)
   if image.get('Architecture')!='amd64' or image.get('Os')!='linux' or image.get('Config',{}).get('User')!='pwuser':raise Failure('QA_IMAGE_CONFIG')
   self.state['browser_image']=expected;self.state['images'][-1]['id']=expected;self.save();self.docker('buildx','rm','--force',builder);self.state['builder']=None;self.save()
   self.emit('native_form_qa_image',{'image_id':expected,'recipe_sha256':SUPPORT['native-form-qa.Dockerfile'],'requirements_sha256':SUPPORT['native-form-requirements.txt']})
  def run_probe(self):
   module.timeout_for(self.state['deadline'],1,minimum=120);self.phase='native_form_probe';owner=self.state['owner'];network=owner+'-net';name=owner+'-probe'
   if self.metadata('network',network) or self.metadata('container',name):raise Failure('RESOURCE_EXISTS')
   self.reserve('networks',network);self.docker('network','create','--internal','--label',module.LABEL+'='+owner,network)
   out=self.out/'probe-output';out.mkdir();out.chmod(0o777);self.reserve('containers',name)
   status,_=self.docker('run','--pull=never','--name',name,'--label',module.LABEL+'='+owner,'--network',network,'--network-alias','app.test','--memory','2g','--memory-swap','2g','--cpus','2','--init','--mount',f'type=bind,src={self.control}/native_form_probe.py,dst=/qa/native_form_probe.py,readonly','--mount',f'type=bind,src={self.control}/render_public_form.py,dst=/qa/render_public_form.py,readonly','--mount',f'type=bind,src={self.control}/SOURCE-PINS.json,dst=/qa/SOURCE-PINS.json,readonly','--mount',f'type=bind,src={self.control}/public-source,dst=/qa/public-source,readonly','--mount',f'type=bind,src={out},dst=/out',self.state['browser_image'],'python','/qa/native_form_probe.py',cap=90,log='native-form-probe',allow=True)
   meta=self.metadata('container',name)
   if not meta or meta.get('Image')!=self.state['browser_image'] or meta.get('Config',{}).get('Labels',{}).get(module.LABEL)!=owner:raise Failure('CONTAINER_IDENTITY')
   p=out/'PROBE-RESULT.json'
   if p.is_symlink() or not p.is_file() or p.stat().st_size>65536:self.emit('native_form_missing_receipt',{'exit_code':status});raise Failure('RESULT_PATH_SIZE')
   value=json.loads(p.read_text());safe=sanitize(value)
   safe['runtime_first']=runtime_safe(value.get('runtime_first'));safe['runtime_last']=runtime_safe(value.get('runtime_last'))
   safe['runtime_unchanged']=bool(safe['runtime_first'] and safe['runtime_first']==safe['runtime_last'] and value.get('runtime_unchanged') is True)
   safe['canonical_form_sha256']=FORM_SHA if value.get('canonical_form_sha256')==FORM_SHA else None
   safe['external_counts']=external_counts_safe(value.get('external_counts'))
   safe['failure_category']=value.get('failure_category') if value.get('failure_category') in ('AssertionError','TimeoutError','Error','TargetClosedError','ModuleNotFoundError','ImportError','PackageNotFoundError','OSError','RuntimeError','CancelledError') else ('other_exception' if value.get('failure_category') is not None else None)
   safe['unmapped_resource_count']=value.get('unmapped_resource_count',0) if type(value.get('unmapped_resource_count',0)) is int and 0<=value.get('unmapped_resource_count',0)<=100 else None
   safe['server_error']=value.get('server_error',False) if type(value.get('server_error',False)) is bool else None
   self.emit('native_form_probe_result',safe) # evidence survives verdict failure and owned cleanup
   module.check_resources(safe['resources'])
   if status!=0 or not safe['diagnosis_completed'] or not safe['browser_closed'] or not safe['server_closed'] or not safe['runtime_unchanged'] or safe['canonical_form_sha256']!=FORM_SHA or safe['external_counts']!={} or safe['server_counts_final'] is None or safe['server_counts_final']['unattributed']['entered']!=0 or safe['failure_category'] is not None or safe['unmapped_resource_count']!=0 or safe['server_error'] is not False or not complete_mechanism(safe):raise Failure('NATIVE_FORM_DIAGNOSIS_FAILED')
   self.state['run_complete']=True;self.save()
  def cleanup(self):
   if not self.state:return True
   self.state['deadline']=time.time();ok=super().cleanup()
   for kind,key in [('container','containers'),('network','networks')]:
    if any(self.metadata(kind,n) is not None for n in self.state[key]):ok=False
   if any(self.metadata('image',r['ref']) is not None for r in self.state['images']):ok=False
   _,builders=self.docker('buildx','ls','--format','{{.Name}}');_,volumes=self.docker('volume','ls','--format','{{.Name}}')
   builder=self.state['owner']+'-builder'
   if builder in [v.rstrip('*') for v in builders.splitlines()] or 'buildx_buildkit_'+builder+'0_state' in volumes.splitlines():ok=False
   self.state['cleanup_ok']=ok;self.save();self.emit('native_form_cleanup_readback',{'ok':ok,'owned_only':True});return ok
 return NativeGate

def bootstrap_source(control):
 head=os.environ['GITHUB_SHA']
 for name,digest in SUPPORT.items():
  data=checked(fetched('https://raw.githubusercontent.com/'+REPOSITORY+'/'+head+'/'+PREFIX+name),digest);(control/name).write_bytes(data)
 helper=control/'gate_helpers.py';helper.write_bytes(checked(fetched('https://raw.githubusercontent.com/'+REPOSITORY+'/'+SOURCE+'/'+PREFIX+'gate.py'),HELPER_SHA))
 manifest=json.loads((control/'SOURCE-PINS.json').read_text())
 if manifest.get('public_source_commit')!=SOURCE:raise Failure('SOURCE_COMMIT')
 source=control/'public-source';source.mkdir()
 for row in manifest['sources']:
  name=row['path'];p=Path(name)
  if p.is_absolute() or '..' in p.parts or str(p)!=name or not name.startswith(('app/web/templates/','app/web/static/','hmu_tampilan/templates/','hmu_tampilan/static/')):raise Failure('SOURCE_PATH')
  data=checked(fetched('https://raw.githubusercontent.com/'+REPOSITORY+'/'+SOURCE+'/'+name),row['sha256']);target=source/p;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
 return helper

def main(mode):
 global SOURCE_END
 gate=None;good=False;clean=False;failure=None;started=time.monotonic();root=control=None
 try:
  env=os.environ;validate_context(env,json.loads(Path(env['GITHUB_EVENT_PATH']).read_text()));root,control=paths(env)
  own=checked(Path(__file__).read_bytes(),env['PF_FORM_HOST_SHA']);helper=control/'gate_helpers.py'
  if mode=='run':
   if (root/'state.json').exists():raise Failure('DUPLICATE_RUN')
   if shutil.disk_usage(root).free<24*1024**3:raise Failure('DISK_INITIAL_MINIMUM')
   SOURCE_END=time.monotonic()+40
   def expired(*_):raise Failure('SOURCE_BUDGET')
   signal.signal(signal.SIGALRM,expired);signal.alarm(40)
   tree=provenance(env['GITHUB_SHA'],own);helper=bootstrap_source(control);signal.alarm(0)
   module=load_helper(helper);gate=gate_type(module)(root,control);gate.prepare(tree);gate.build_qa();gate.run_probe();good=True
  elif mode=='cleanup':
   if (root/'state.json').exists():module=load_helper(helper);gate=gate_type(module)(root,control);good=bool(gate.state.get('run_complete'))
   elif helper.exists():good=False # source-only preparation has no completed probe
   else:good=False
  else:raise Failure('MODE')
 except BaseException as e:failure=str(e) if isinstance(e,Failure) and re.fullmatch('[A-Z_]{1,64}',str(e)) else type(e).__name__
 finally:
  signal.alarm(0)
  if gate:
   try:clean=gate.cleanup()
   except BaseException:clean=False
  elif root is not None:clean=not (root/'state.json').exists()
  receipt={'diagnosis_completed':bool(good and clean and failure is None),'release_passed':False,'cleanup_ok':clean,'source_commit':SOURCE,'canonical_form_sha256':FORM_SHA,'failure_category':failure,'elapsed_seconds':round(time.monotonic()-started,3),'application_build':False,'postgres':False,'production':False,'protocol_activated':False}
  if root is not None:(root/'result.json').write_text(json.dumps(receipt,indent=2)+'\n')
  print('NATIVE_FORM_HOST_RECEIPT '+json.dumps(receipt,separators=(',',':')),flush=True)
  if mode=='cleanup' and clean and root is not None:
   for directory in (root,control):
    if any(p.is_symlink() or not p.resolve().is_relative_to(directory.resolve()) for p in directory.rglob('*')):raise Failure('FINAL_CLEANUP_PATH')
    shutil.rmtree(directory)
   print(json.dumps({'phase':'native_form_directories_removed','ok':not root.exists() and not control.exists(),'owned_only':True}),flush=True)
 return 0 if (good and clean and failure is None) or (mode=='cleanup' and clean and failure is None) else 1
if __name__=='__main__':raise SystemExit(main(sys.argv[1] if len(sys.argv)==2 else 'invalid'))
