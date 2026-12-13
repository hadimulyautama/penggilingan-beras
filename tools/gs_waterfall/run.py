"""Bounded synthetic waterfall diagnosis; no deployment or release decision."""
from pathlib import Path
import argparse,hashlib,json,math,os,re,secrets,subprocess,sys,time
ROOT=Path(__file__).resolve().parent
PRODUCT='f06b3c1bc658eb4d019257761a8f8a9aa807a1ad'
PRODUCT_TREE='190ca14fca0daabb41ac3a533858ecb8b3c5f1a8'
MAIN='9bb80663a35eee52c4a1d5be97582e08d5edd2b0'
HELPERS='d351017ba6e078ce9b41d7e0a20ec794982a9ddf'
HELPER_TREE='da04ec63ba28dbd4a66dfc5212c7a40526d1229a'
REF='refs/heads/codex/padiflow-gs-waterfall-f06-20261213'
def require(ok,code):
 if not ok:raise RuntimeError(code)
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def git(root,*args):return subprocess.check_output(['git','-C',str(root),*args],text=True,stderr=subprocess.DEVNULL).strip()
def spec():return json.loads((ROOT/'spec.json').read_text())
def verify_helpers(root):
 require(git(root,'rev-parse','HEAD')==HELPERS and git(root,'rev-parse','HEAD^{tree}')==HELPER_TREE,'DIAG_HELPER_COMMIT')
 for p,h in spec()['helper_hashes'].items():require((root/p).is_file() and not (root/p).is_symlink() and sha(root/p)==h,'DIAG_HELPER_HASH')
 require(not git(root,'status','--porcelain'),'DIAG_HELPER_DIRTY')
def preflight(product,tooling,helpers,out):
 s=spec();require(s['product_commit']==PRODUCT and s['product_tree']==PRODUCT_TREE and s['helper_commit']==HELPERS and s['representative'] is False,'DIAG_SPEC_IDENTITY')
 require(os.environ.get('GITHUB_EVENT_NAME')=='workflow_dispatch' and os.environ.get('GITHUB_REPOSITORY')=='hadimulyautama/penggilingan-beras' and os.environ.get('GITHUB_REF')==REF and os.environ.get('GITHUB_RUN_ATTEMPT')=='1' and os.environ.get('DIAG_CAKUPAN')=='diagnosis','DIAG_EVENT')
 require(git(product,'rev-parse','HEAD')==PRODUCT and git(product,'rev-parse','HEAD^{tree}')==PRODUCT_TREE,'DIAG_PRODUCT_COMMIT')
 require(git(tooling,'rev-parse','HEAD')==os.environ.get('GITHUB_SHA') and git(tooling,'rev-parse','HEAD^')==PRODUCT and git(tooling,'rev-parse','refs/remotes/origin/main')==MAIN,'DIAG_TOOLING_PARENT_MAIN')
 require(not git(product,'status','--porcelain') and not git(tooling,'status','--porcelain') and not (product/'.env').exists(),'DIAG_DIRTY_SOURCE')
 paths=set(git(tooling,'diff','--name-only',PRODUCT,'HEAD').splitlines());require(paths==set(s['publication_paths']),'DIAG_PUBLIC_SCOPE')
 for p,h in s['tool_hashes'].items():require((tooling/p).is_file() and not (tooling/p).is_symlink() and sha(tooling/p)==h,'DIAG_TOOL_HASH')
 for p in paths:require(git(tooling,'ls-tree','HEAD','--',p).split()[0]=='100644','DIAG_TOOL_MODE')
 verify_helpers(helpers)
 require(sha(product/'Dockerfile')==s['product_root_sha256'],'DIAG_ROOT_HASH')
 # OUT is under the current run's official temporary directory, not a caller URL.
 require(os.environ.get('GITHUB_RUN_ID','').isdecimal() and out.name=='gs-gate-'+os.environ['GITHUB_RUN_ID']+'-1' and out.parent==Path(os.environ['RUNNER_TEMP']).resolve() and not out.is_symlink(),'DIAG_OUTPUT_SCOPE')
 require((out/'setup-start.monotonic').is_file() and 0<=time.monotonic()-float((out/'setup-start.monotonic').read_text())<=180,'DIAG_SETUP_BUDGET')
 return s

def load_adapter(helpers):
 verify_helpers(helpers);sys.path.insert(0,str(helpers/'tools/gs_gate'))
 import gate,oci_probe as core,app_gate as legacy
 return gate,core,legacy

def qa_recipe(root):
 return root+'''
FROM pf_giling_sosoh AS pf_gate_qa
COPY --from=pf_baseline_source tests /app/tests
COPY --from=pf_baseline_source requirements-dev.txt /app/requirements-dev.txt
RUN PIP_INDEX_URL=https://pypi.org/simple python -m pip install --no-cache-dir -r /app/requirements-dev.txt
COPY --from=pf_existing_gate tools/gs_gate/fixture_seed.py /app/tests/pg/test_gs_gate_fixture.py
COPY --from=pf_existing_gate tools/gs_gate/qa_probe.py /app/tools/gs_gate/qa_probe.py
COPY --from=pf_diag_tooling . /diag
ENV PYTHONDONTWRITEBYTECODE=1 PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers
RUN python -c 'from pathlib import Path; [compile(p.read_text(),str(p),"exec") for p in Path("/diag").glob("*.py")]'
RUN python -c 'import importlib.metadata,platform; o=platform.freedesktop_os_release(); assert (o["ID"],o["VERSION_ID"]) in {("debian","12"),("debian","13"),("ubuntu","22.04"),("ubuntu","24.04")}; assert importlib.metadata.version("playwright")=="1.62.0"' && python -m playwright install --with-deps webkit && chmod -R a+rX /opt/pw-browsers
ENTRYPOINT []
CMD ["python"]
'''

def sanitize_timeline(t):
 require(type(t) is dict and set(t)=={'navigation','resources','excluded_resources','product_marks','shell_marker_ms','scope'},'DIAG_TIMELINE_FIELDS')
 numeric=lambda v:v is None or (type(v) in (int,float) and math.isfinite(v) and v>=0)
 nav=t['navigation'];require(type(nav) is dict and set(nav)=={'start_ms','request_start_ms','response_start_ms','response_end_ms','ttfb_ms','HTML_transfer_ms','dom_interactive_ms','DOMContentLoaded_end_ms','transfer_bytes'} and all(numeric(v) for v in nav.values()),'DIAG_NAV_TIMING')
 resources=t['resources'];categories={'jeda_rest','react_bundle','parser_read_state_js','parser_pindah_js','detail_giling_js','detail_sosoh_js','native_js','native_css','font'}
 require(type(resources) is list and len(resources)<=64 and type(t['excluded_resources']) is int and t['excluded_resources']>=0,'DIAG_RESOURCE_LIMIT')
 for r in resources:
  require(type(r) is dict and set(r)=={'category','initiator','start_ms','request_start_ms','response_start_ms','response_end_ms','duration_ms','transfer_bytes'} and r['category'] in categories and r['initiator'] in {'script','link','fetch','css','other'} and all(numeric(v) for k,v in r.items() if k not in ('category','initiator')),'DIAG_RESOURCE_FIELDS')
 marks=t['product_marks'];require(type(marks) is dict and set(marks)=={'ready','data','commit'} and all(type(v) is list and len(v)<=8 and all(numeric(x) and x is not None for x in v) for v in marks.values()),'DIAG_PRODUCT_MARKS')
 return {k:t[k] for k in ('navigation','resources','excluded_resources','product_marks','shell_marker_ms')}

def validate_samples(browser,traces,owner):
 require(set(browser)=={'status','company','browser','version','samples','business_writes','page_errors','representative','strict_status','p95','release_authorized'} and browser.get('status')=='DIAGNOSIS_SAMPLES_COMPLETE' and browser.get('company')==141 and browser.get('business_writes')==0 and browser.get('page_errors')==0,'DIAG_BROWSER_RESULT')
 require(browser['representative'] is False and browser['strict_status']=='HOLD' and browser['p95'] is None and browser['release_authorized'] is False and browser['browser']=='webkit' and type(browser['version']) is str and re.fullmatch('[0-9.]{1,40}',browser['version']),'DIAG_NO_RELEASE_CLAIM')
 samples=browser.get('samples',[]);require([r.get('kind') for r in samples]==['giling','sosoh'] and len(traces)==2,'DIAG_MATRIX')
 result=[]
 for row in samples:
  require(set(row)=={'kind','width','role','n','browser_fresh','worker_first_request','visible_canonical_rows','visible_stable_frames_ms','render_capture_upper_ms','timeline','data_scope'} and row['browser_fresh'] is True,'DIAG_SAMPLE_FIELDS')
  timeline=sanitize_timeline(row['timeline'])
  matches=[t for t in traces if t.get('kind')==row['kind']];require(len(matches)==1,'DIAG_TRACE_MATCH');t=matches[0]
  require(set(t)=={'kind','status','response_start_send_entry_ms','last_body_send_entry_ms','last_body_send_return_ms','body_bytes','failed','phases','scope','worker_request_ordinal','worker_first_http_request','owner'} and type(t['worker_first_http_request']) is bool and t['worker_first_http_request']==(t['worker_request_ordinal']==1),'DIAG_TRACE_FIELDS')
  require(t.get('owner')==owner and t.get('status')==200 and not t.get('failed') and type(t.get('worker_request_ordinal')) is int and t['worker_request_ordinal']>=1,'DIAG_TRACE_IDENTITY')
  phases=t.get('phases',[]);require(len(phases)<=256 and all(set(p)=={'phase','parent','start_ms','inclusive_ms','failed'} and p['phase'] in ('enrichment','registry','badges','native_template','native_laci','module_import') and p['parent'] in (None,'enrichment','registry','badges','native_template','native_laci','module_import') and not p['failed'] and all(type(p[k]) in (int,float) and math.isfinite(p[k]) and p[k]>=0 for k in ('start_ms','inclusive_ms')) for p in phases),'DIAG_PHASES')
  enrichment=[p['inclusive_ms'] for p in phases if p['phase']=='enrichment'];require(len(enrichment)==1 and t['response_start_send_entry_ms'] is not None,'DIAG_ENRICHMENT_REQUIRED')
  shell=row.get('timeline',{}).get('shell_marker_ms');require(type(shell) in (int,float) and math.isfinite(shell) and shell>=0,'DIAG_SHELL_MARKER')
  require(row.get('n')==1 and row.get('width')==390 and row.get('role')=='admin' and row.get('visible_canonical_rows',0)>0,'DIAG_SAMPLE_SCOPE')
  for k in ('visible_stable_frames_ms','render_capture_upper_ms'):require(type(row.get(k)) in (int,float) and math.isfinite(row[k]) and row[k]>=0,'DIAG_SAMPLE_TIME')
  require(row['render_capture_upper_ms']>=row['visible_stable_frames_ms'],'DIAG_CAPTURE_ORDER')
  classify='PRE_RESPONSE_ENRICHMENT_DOMINANT' if enrichment[0]>=.5*t['response_start_send_entry_ms'] else 'TIMELINE_REQUIRES_REVIEW'
  require(all(type(t[k]) in (int,float) and math.isfinite(t[k]) and t[k]>=0 for k in ('response_start_send_entry_ms','last_body_send_entry_ms','last_body_send_return_ms','body_bytes')),'DIAG_TRACE_TIMES')
  clean={k:v for k,v in t.items() if k not in ('owner','scope')}
  sample={k:row[k] for k in ('kind','width','role','n','browser_fresh','visible_canonical_rows','visible_stable_frames_ms','render_capture_upper_ms')};sample['timeline']=timeline
  result.append({'browser':sample,'ASGI':clean,'attribution':classify,'interpretation':'single diagnostic observation; nested durations overlap; ASGI/browser clocks separate; no percentile/target/production claim'})
 return result

def adapter_class(gate,core,legacy):
 class Budget(core.SmokeBudget):
  ACTIVE_SECONDS=1740
  LIMITS={'candidate':1020,'qa':300,'pg_seed':180,'smoke':180}
 class ContextCLI:
  def __init__(self,base,helpers):self.base,self.helpers=base,helpers;self.config=base.config
  @property
  def progress(self):return self.base.progress
  @progress.setter
  def progress(self,v):self.base.progress=v
  def __call__(self,args,timeout=30):
   if args[:2]==['buildx','build'] and '--target' in args and args[args.index('--target')+1]=='pf_gate_qa':args=args[:-1]+['--build-context','pf_existing_gate='+str(self.helpers),'--build-context','pf_diag_tooling='+str(ROOT)]+args[-1:]
   return self.base(args,timeout)
 class Diagnostic(core.SameJobSmoke):
  def __init__(self,product,helpers,out):
   super().__init__(product,product,out);self.helpers=helpers
   self.report={'source':{'candidate':PRODUCT,'product_tree':PRODUCT_TREE,'helper':HELPERS,'tooling_commit':os.environ['GITHUB_SHA']},'images':{},'release_status':'HOLD','scope':'TWO_NAVIGATION_WATERFALL_DIAGNOSIS_ONLY','representative':False,'p95':None,'release_authorized':False,'status':'WORKING'}
   self.budget=Budget(self.out);self.cli=ContextCLI(core.BudgetCLI(self.cli,self.budget),helpers);self.owned.cli=self.cli
  def persist(self):core.put(self.out/'diag.public.json',self.report)
  def prepare_images(self):
   self.budget.enter('candidate');self.smoke_builder,self.builder_rec=self.builder();root=(self.candidate/'Dockerfile').read_text();require(sha(self.candidate/'Dockerfile')==spec()['product_root_sha256'],'DIAG_RECIPE')
   self.build_one('candidate',root,'pf_giling_sosoh',900);self.verify_candidate_content();require(self.report['candidate_content']['binary_sha256']['padiflow-pelanggan-reader']==legacy.PROVIDER_EPOCH_SHA256,'DIAG_PROVIDER_IDENTITY')
   self.budget.enter('qa');self.build_one('qa',qa_recipe(root),'pf_gate_qa',240)
   expected={'tools/gs_gate/qa_probe.py':sha(self.helpers/'tools/gs_gate/qa_probe.py'),'tests/pg/test_gs_gate_fixture.py':sha(self.helpers/'tools/gs_gate/fixture_seed.py')}
   expected.update({'/diag/'+p.name:sha(p) for p in ROOT.iterdir() if p.is_file()});self.content('qa',expected)
   self.cli(['buildx','rm',self.smoke_builder],60);self.builder_rec['removed']=True;self.owned.save()
  prepare_pg=legacy.AppGate.prepare_pg
  def run_container(self,suffix,image,env,command=None,namespace=None):
   if command is not None:return super().run_container(suffix,image,env,command,namespace)
   require(suffix=='app-141-small-on' and image==self.candidate_id and namespace is None,'DIAG_APP_SCOPE')
   env={**env,'GS_DIAG_MODE':'1','GS_DIAG_OWNER':self.owner,'PYTHONPATH':'/diag'};ep=self.envfile(suffix,env);name=self.owner+'-'+suffix
   rec=self.owned.create('container',name,['run','-d','--name',name,'--label',core.LABEL+'='+self.owner,'--network',self.network,'--cpus','2','--memory','1g','--env-file',str(ep),'--mount','type=bind,src='+str(self.private)+',dst=/proof','--mount','type=bind,src='+str(ROOT)+',dst=/diag,readonly',image]);self.bind(rec,image);return rec
  def sidecar(self,script,extra=None,timeout=30):
   require(script in ('oracle.py','browser.py'),'DIAG_SIDECAR_ENUM');env={**self.qa_env,**(extra or {})};cmd=['-B','-c','import runpy;runpy.run_path("/diag/'+script+'",run_name="__main__")']
   self.phase('oracle_initial_page' if script=='oracle.py' else 'browser_navigation')
   rec=self.run_container('diag-'+secrets.token_hex(3),self.images['qa'],env,cmd,'container:'+self.pg['name']);code=self.cli(['wait',rec['name']],timeout)
   if code!='0' and script=='browser.py':
    path=self.private/'browser-diag.json';failure={'code':'DIAG_BROWSER_RECEIPT_MISSING','stage':'UNKNOWN'}
    if path.is_file() and not path.is_symlink() and path.stat().st_size<=65536:
     value=json.loads(path.read_text());reason=value.get('code');stage=value.get('stage')
     if type(reason) is str and re.fullmatch('DIAG_[A-Z0-9_]{1,70}',reason) and stage in ('INITIALIZE','LAUNCH','NAVIGATE','VISIBLE_CANONICAL','CAPTURE','REACT_READY','TIMELINE'):failure={'code':reason,'stage':stage}
    self.report['browser_failure']=failure
   require(code=='0','DIAG_SIDECAR_FAILED')
  def execute(self):
   self.prepare_images();self.prepare_pg();db,env=self.seed(141);self.budget.enter('smoke');self.phase('diagnostic_navigation')
   before=self.qa('fingerprint',timeout=15);self.sidecar('oracle.py');self.app=None
   try:
    env.update({f:'1' for f in self.profile['flags']});self.app=self.run_container('app-141-small-on',self.candidate_id,env);origin='http://'+self.app['name']+':8080'
    self.qa('smoke-health',origin=origin,timeout=30);legacy.AppGate.same_fixture(self,self.app);self.bind(self.app,self.candidate_id);self.identity(self.app,'candidate',True)
    self.sidecar('browser.py',{'GS_ORIGIN':origin},timeout=100)
    browser_path=self.private/'browser-diag.json';require(browser_path.is_file() and not browser_path.is_symlink() and browser_path.stat().st_size<=65536,'DIAG_BROWSER_FILE');browser=json.loads(browser_path.read_text())
    traces=[]
    for path in self.private.glob('trace-*.json'):
     require(path.is_file() and not path.is_symlink() and path.stat().st_size<=65536,'DIAG_TRACE_FILE');traces.append(json.loads(path.read_text()))
    self.report['diagnosis']=validate_samples(browser,traces,self.owner);self.report['browser_version']=browser.get('version');self.identity(self.app,'candidate',True);self.bind(self.app,self.candidate_id)
   finally:
    if self.app is not None:self.stop_app(self.app)
   after=self.qa('fingerprint',timeout=15);require(before==after,'DIAG_FIXTURE_CHANGED')
   count=self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-Atc',"SELECT count(*) FROM pg_stat_activity WHERE datname='"+db+"'"]);require(count=='0','DIAG_OPEN_SESSIONS')
   self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-v','ON_ERROR_STOP=1','-c','DROP DATABASE "'+db+'"'])
   self.report.update(status='DIAGNOSIS_COMPLETE_CLEANUP_PENDING',fixture_fingerprint_match=True,zero_sessions=True,owned_db_dropped=True,stop_rule='two route timelines only; no repeat or expanded cohort regardless of attribution');self.budget.finish_active();self.report['budget']=self.budget.receipt();self.persist()
 return Diagnostic

def main():
 parser=argparse.ArgumentParser();parser.add_argument('action',choices=['preflight','work','cleanup','finalize']);parser.add_argument('--product',type=Path,required=True);parser.add_argument('--helpers',type=Path,required=True);parser.add_argument('--tooling',type=Path,required=True);parser.add_argument('--out',type=Path,required=True);a=parser.parse_args();a.product=a.product.resolve();a.helpers=a.helpers.resolve();a.tooling=a.tooling.resolve();a.out=a.out.resolve()
 try:
  if a.action in ('preflight','work'):preflight(a.product,a.tooling,a.helpers,a.out)
  require(a.out.name=='gs-gate-'+os.environ.get('GITHUB_RUN_ID','')+'-1' and a.out.parent==Path(os.environ['RUNNER_TEMP']).resolve(),'DIAG_OUTPUT_SCOPE')
  if a.action=='finalize':
   value=json.loads((a.out/'diag.public.json').read_text()) if (a.out/'diag.public.json').is_file() else {'status':'STOP_BEFORE_WORK','scope':'TWO_NAVIGATION_WATERFALL_DIAGNOSIS_ONLY'}
   clean=json.loads((a.out/'cleanup.json').read_text()) if (a.out/'cleanup.json').is_file() else {'remaining_owned_resources':None,'private_inputs_removed':False,'errors':['CLEANUP_NOT_AVAILABLE']}
   complete=value['status']=='DIAGNOSIS_COMPLETE_CLEANUP_PENDING' and clean['remaining_owned_resources']==0 and clean['private_inputs_removed'] and not clean['errors']
   value.update(status='DIAGNOSIS_COMPLETE_NO_RELEASE' if complete else 'STOP',release_status='HOLD',release_authorized=False,cleanup={k:clean[k] for k in ('remaining_owned_resources','private_inputs_removed','errors')})
   raw=json.dumps(value);require(len(raw.encode())<=65536,'DIAG_RECEIPT_SIZE');(a.out/'diag.public.json').write_text(raw+'\n');print('GS_WATERFALL_RECEIPT_BEGIN\n'+raw+'\nGS_WATERFALL_RECEIPT_END');return 0 if complete else 2
  if a.action=='cleanup' and not (a.out/'private').exists():
   (a.out/'cleanup.json').write_text(json.dumps({'remaining_owned_resources':0,'private_inputs_removed':True,'errors':[],'no_work_initialized':True})+'\n');print('DIAG_CLEANUP_COMPLETE');return 0
  gate,core,legacy=load_adapter(a.helpers)
  if a.action=='preflight':print('DIAG_SOURCE_PREFLIGHT_OK');return 0
  if a.action=='cleanup':core.smoke_cleanup(a.out);print('DIAG_CLEANUP_COMPLETE');return 0
  adapter=adapter_class(gate,core,legacy)(a.product,a.helpers,a.out);core.put(a.out/'smoke-owner.private.json',{'owner':adapter.owner})
  try:adapter.execute()
  except BaseException as error:
   reason=str(error);reason=reason if re.fullmatch('[A-Z][A-Z0-9_:]{1,90}',reason) else 'DIAG_OPERATION_FAILED'
   adapter.report.update(status='STOP',failed_phase=adapter.report.get('active_phase','UNKNOWN'),failure_code=reason);adapter.persist();raise
  return 0
 except Exception as e:
  code=str(e);code=code if re.fullmatch('[A-Z][A-Z0-9_:]{1,90}',code) else 'DIAG_OPERATION_FAILED';print(code);return 2
if __name__=='__main__':raise SystemExit(main())
