"""Accepted routine profile resource observations. No release/deployment operation."""
from pathlib import Path
import argparse,asyncio,json,math,os,re,secrets,stat,subprocess,sys,time
import gate,oci_probe as core,app_gate as previous
check=core.check
PRODUCT='f06b3c1bc658eb4d019257761a8f8a9aa807a1ad'
PARENT='d351017ba6e078ce9b41d7e0a20ec794982a9ddf'
BRANCH='refs/heads/codex/padiflow-gs-resource-f06-20261214'
PROFILE='gs-routine-4000-owner-accepted-20261213'
SHAPE={'name':'medium','processes_per_kind':8,'jeda_per_process':250}
PATHS=['.github/workflows/uji-rust-pelanggan.yml','tools/gs_gate/resource_gate.py','tools/gs_gate/resource_seed.py','gate/resource-contract.json']
READS=120
HTML_READS=9
REUSED_BINARIES={'padiflow-pelanggan-reader':'82bcd20c26f998ef8ee28289858407b4ca25da29ff61df10014fdae1f16c7018','padiflow-riwayat-navigasi':'ff4a31e228f821ea62cb1a9f140b82477c0bf1e84987b2b059a7bfa9d1c1f658'}
PAGES=(1,7,13)
def safe_load(path,limit=131072):
 p=Path(path);s=p.lstat();check(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_size<=limit,'RESOURCE_INPUT_PATH');return json.loads(p.read_text())
def validate_resources(v):
 check(type(v) is dict and set(v)=={'cpu_usage_usec','memory_current_bytes','memory_peak_bytes','memory_max_bytes','oom','oom_kill'},'RESOURCE_FIELDS')
 check(all(type(n) is int and 0<=n<2**63 for n in v.values()),'RESOURCE_COUNTER_VALUES')
 check(v['memory_max_bytes']==1024**3 and v['memory_current_bytes']<=v['memory_peak_bytes'],'RESOURCE_MEMORY_LIMIT');return v
def resource_program():
 return "from pathlib import Path;import json\np=Path('/sys/fs/cgroup');c=dict(x.split() for x in (p/'cpu.stat').read_text().splitlines());e=dict(x.split() for x in (p/'memory.events').read_text().splitlines());print(json.dumps({'cpu_usage_usec':int(c['usage_usec']),'memory_current_bytes':int((p/'memory.current').read_text()),'memory_peak_bytes':int((p/'memory.peak').read_text()),'memory_max_bytes':int((p/'memory.max').read_text()),'oom':int(e['oom']),'oom_kill':int(e['oom_kill'])}))"
def resource_delta(a,b,elapsed):
 validate_resources(a);validate_resources(b)
 check(type(elapsed) in (int,float) and math.isfinite(elapsed) and elapsed>0,'RESOURCE_INTERVAL')
 check(all(b[k]>=a[k] for k in ('cpu_usage_usec','memory_peak_bytes','oom','oom_kill')),'RESOURCE_COUNTER_RESET')
 check(a['oom']==a['oom_kill']==b['oom']==b['oom_kill']==0,'RESOURCE_OOM_EVENT')
 return {'wall_seconds':elapsed,'cpu_usage_usec_delta':b['cpu_usage_usec']-a['cpu_usage_usec'],'cpu_fraction_of_two_cpu_limit':(b['cpu_usage_usec']-a['cpu_usage_usec'])/1e6/elapsed/2,'memory_peak_cgroup_bytes':b['memory_peak_bytes'],'scope':'CPU whole application container during serial cohort, includes observation overhead and idle/background work; memory lifetime cgroup peak includes cache, not request allocation or RSS/headroom'}
def validate_worker(v,tenant):
 check(type(v) is dict and set(v)=={'tenant','profile','shape','rows','groups','connections_peak_sampled','canonical_parity','status'},'RESOURCE_WORKER_FIELDS')
 check(v['tenant']==tenant and v['profile']==PROFILE and v['shape']==SHAPE and v['rows']=={'jeda_proses':4000,'jeda_catatan':1344} and v['canonical_parity'] is True and v['status']=='COMPLETE','RESOURCE_PROFILE_OR_PARITY')
 check(type(v['connections_peak_sampled']) is int and 1<=v['connections_peak_sampled']<=48,'RESOURCE_CONNECTIONS')
 check(type(v['groups']) is list and [(g.get('kind'),g.get('surface')) for g in v['groups']]==[(k,s) for k in ('giling','sosoh') for s in ('rest','html')],'RESOURCE_GROUP_MATRIX')
 for g in v['groups']:
  check(set(g)=={'kind','surface','n','pages','p50_ms','p95_ms'},'RESOURCE_GROUP_FIELDS');check(g['n']==(READS if g['surface']=='rest' else HTML_READS) and g['pages']==list(PAGES),'RESOURCE_GROUP_COUNT')
  check(type(g['p50_ms']) in (int,float) and math.isfinite(g['p50_ms']) and g['p50_ms']>=0,'RESOURCE_GROUP_TIMES')
  check((g['surface']=='html' and g['p95_ms'] is None) or (g['surface']=='rest' and type(g['p95_ms']) in (int,float) and math.isfinite(g['p95_ms']) and g['p95_ms']>=g['p50_ms']),'RESOURCE_GROUP_P95')
 return v

def preflight(base,candidate,out):
 base=Path(base).resolve();candidate=Path(candidate).resolve();out=Path(out).resolve()
 check(os.environ.get('GITHUB_EVENT_NAME')=='workflow_dispatch' and os.environ.get('GITHUB_REPOSITORY')=='hadimulyautama/penggilingan-beras' and os.environ.get('GITHUB_REF')==BRANCH and os.environ.get('GITHUB_RUN_ATTEMPT')=='1' and os.environ.get('GS_INPUT_SCOPE')=='diagnosis','RESOURCE_EVENT_SCOPE')
 sha=os.environ.get('GITHUB_SHA','');check(re.fullmatch('[0-9a-f]{40}',sha),'RESOURCE_EVENT_SHA')
 check(gate.git(candidate,'rev-parse','HEAD')==sha and gate.git(candidate,'rev-parse','HEAD^')==PARENT,'RESOURCE_EXACT_PARENT')
 check(gate.git(base,'rev-parse','HEAD')==gate.BASE and gate.git(candidate,'rev-parse','refs/remotes/origin/main')==gate.BASE,'RESOURCE_BASE_MAIN')
 check(not gate.git(base,'status','--porcelain') and not gate.git(candidate,'status','--porcelain'),'RESOURCE_DIRTY_SOURCE')
 check(set(gate.git(candidate,'diff','--name-only',PARENT,sha).splitlines())==set(PATHS),'RESOURCE_PUBLIC_PATHS')
 # Every pre-existing product path must retain exact f06 blob AND mode, including Dockerfile.
 changes=gate.git(candidate,'diff','--name-only',PRODUCT,sha).splitlines()
 expected=set(gate.git(candidate,'diff','--name-only',PRODUCT,PARENT).splitlines())|set(PATHS)
 check(set(changes)<=expected,'RESOURCE_UNEXPECTED_PRODUCT_DELTA')
 for name in gate.git(candidate,'ls-tree','-r','--name-only',PRODUCT).splitlines():
  if name==PATHS[0]:continue # Already-public manual test workflow; not a runtime input.
  check(gate.git(candidate,'ls-tree',PRODUCT,'--',name)==gate.git(candidate,'ls-tree',sha,'--',name),'RESOURCE_PRODUCT_BLOB_MODE_DRIFT')
 contract=safe_load(candidate/'gate/resource-contract.json');check(contract['product']==PRODUCT and contract['parent']==PARENT and contract['profile']==PROFILE and contract['paths']==PATHS,'RESOURCE_CONTRACT_SCOPE')
 for name,wanted in contract['hashes'].items():check(name in PATHS[:-1] and gate.sha(candidate/name)==wanted,'RESOURCE_TOOL_HASH')
 check(set(contract['hashes'])==set(PATHS[:-1]),'RESOURCE_SEAL_FIELDS')
 gate.verify_overlay(candidate,gate.load(candidate/'gate/overlay63.json'));gate.validate_pins(gate.load(candidate/'gate/materials.json'))
 core.validate_output(out);check(out.parent==Path(os.environ['RUNNER_TEMP']).resolve(),'RESOURCE_OUTPUT_PARENT')
 check(out.name=='gs-gate-'+os.environ['GITHUB_RUN_ID']+'-'+os.environ['GITHUB_RUN_ATTEMPT'] and not out.is_symlink(),'RESOURCE_OUTPUT_OWNER')
 gate.recipe((base/'Dockerfile').read_text(),(candidate/'Dockerfile').read_text(),gate.load(candidate/'gate/materials.json'),gate.load(candidate/'gate/overlay63.json'))
 core.put(out/'source.public.json',{'product':PRODUCT,'dispatch':sha,'tree':gate.git(candidate,'rev-parse','HEAD^{tree}'),'parent':PARENT,'base':gate.BASE,'profile':PROFILE})

class Budget(core.SmokeBudget):
 ACTIVE_SECONDS=2100
 LIMITS={'candidate':1020,'qa':180,'pg_seed':180,'smoke':660}
class ResourceGate(previous.AppGate):
 def persist(self):
  # Private work receipt; public emission is separately allowlisted in finalize.
  core.put(self.out/'resource-work.private.json',self.report)
 def prepare_images(self):
  self.budget.enter('candidate');self.phase('resource_candidate_setup');self.smoke_builder,self.builder_rec=self.builder()
  root=gate.recipe((self.base/'Dockerfile').read_text(),(self.candidate/'Dockerfile').read_text(),self.pins,self.manifest)
  self.candidate_record=self.build_one('candidate',root,'pf_giling_sosoh',900);self.verify_candidate_content()
  check(self.report['candidate_content']['binary_sha256']==REUSED_BINARIES,'RESOURCE_REUSED_BINARY_MISMATCH')
  self.budget.enter('qa');self.phase('resource_qa_setup')
  recipe=core.qa_recipe(root)+'\nCOPY tools/gs_gate/resource_seed.py /app/tests/pg/test_gs_gate_fixture.py\nCOPY tools/gs_gate/resource_gate.py tools/gs_gate/gate.py tools/gs_gate/app_gate.py tools/gs_gate/oci_probe.py tools/gs_gate/pg_fixture_probe.py tools/gs_gate/browser_probe.py /app/tools/gs_gate/\n'
  self.build_one('qa',recipe,'pf_gate_qa',120)
  self.content('qa',{'tools/gs_gate/resource_gate.py':gate.sha(self.candidate/'tools/gs_gate/resource_gate.py'),'tests/pg/test_gs_gate_fixture.py':gate.sha(self.candidate/'tools/gs_gate/resource_seed.py'),'app/services/riwayat_jeda.py':gate.sha(self.base/'app/services/riwayat_jeda.py')})
  self.phase('resource_release_builder');self.cli(['buildx','rm',self.smoke_builder],60);self.builder_rec['removed']=True;self.owned.save()
 def seed(self,tenant):
  self.budget.enter('pg_seed');db='uji_gs_'+self.owner[3:]+'_'+str(tenant)+'_medium'
  self.phase('resource_seed_'+str(tenant));self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-v','ON_ERROR_STOP=1','-c','CREATE DATABASE "'+db+'"'])
  self.cfg=self.private/(str(tenant)+'-medium.json');secret=secrets.token_hex(40)
  self.qa_env={'DATABASE_URL':'postgresql+asyncpg://fixture:'+self.pw+'@127.0.0.1:5432/'+db,'UJI_PG_URL':'postgresql+asyncpg://fixture:'+self.pw+'@127.0.0.1:5432/'+db,'SECRET_KEY':secret,'HMU_MONITORING_ENABLED':'0','GS_OWNER':self.owner,'GS_COMPANY':str(tenant),'GS_SHAPE':json.dumps(SHAPE),'GS_CFG':'/proof/'+self.cfg.name,'APP_TIMEZONE':'Asia/Jakarta' if tenant==141 else 'America/New_York','PYTHONDONTWRITEBYTECODE':'1'}
  self.qa('seed',timeout=90);cfg=safe_load(self.cfg)
  check(cfg['owner']==self.owner and cfg['company']==tenant and cfg['shape']==SHAPE and cfg['row_counts']=={'jeda_proses':4000,'jeda_catatan':1344},'RESOURCE_SEED_IDENTITY')
  env={**cfg['env'],'DATABASE_URL':'postgresql+asyncpg://fixture:'+self.pw+'@'+self.pg['name']+':5432/'+db,'SECRET_KEY':secret,'WEB_CONCURRENCY':'4','PORT':'8080','HMU_PEKERJA_PORT':'8090','DB_POOL_SIZE':'2','DB_MAX_OVERFLOW':'1','HMU_MONITORING_ENABLED':'0','APP_TIMEZONE':self.qa_env['APP_TIMEZONE'],'PADIFLOW_RUST_PELANGGAN':'1'}
  env.update({flag:'1' for flag in self.profile['flags']});self.qa_mode='candidate';return db,env
 def identity(self,app,mode,enabled):
  self.bind(app,self.candidate_id);value=core.Adapter.identity(self,app,mode,enabled)
  check(value['binary_sha256']==self.report['candidate_content']['binary_sha256'],'RESOURCE_BINARY_CUSTODY')
  db='uji_gs_'+self.owner[3:]+'_'+self.qa_env['GS_COMPANY']+'_medium'
  code='from app import database;import json;u=database.engine.url;print(json.dumps({"same_fixture":u.host=='+repr(self.pg['name'])+' and u.port==5432 and u.database=='+repr(db)+' and u.username=="fixture"}))'
  check(json.loads(self.cli(['exec',app['name'],'python','-B','-c',code],5))=={'same_fixture':True},'RESOURCE_RUNTIME_DB');return value
 def counters(self,app):
  self.bind(app,self.candidate_id);state=self.owned.inspect(app)['State'];check(state['Running'] is True and state['OOMKilled'] is False,'RESOURCE_APP_STATE')
  return validate_resources(json.loads(self.cli(['exec',app['name'],'python','-B','-c',resource_program()],3)))
 def cohort(self,app,tenant):
  path=self.private/('resource-'+str(tenant)+'.json');check(not path.exists(),'RESOURCE_STALE_RESULT')
  env={**self.qa_env,'GS_ORIGIN':'http://'+app['name']+':8080','GS_RESOURCE_RESULT':'/proof/'+path.name}
  cmd=['-B','-c','import sys;sys.path.insert(0,"/app/tools/gs_gate");import resource_gate;resource_gate.worker()']
  before=self.counters(app);started=time.monotonic()
  rec=self.run_container('cohort-'+str(tenant),self.images['qa'],env,cmd,'container:'+self.pg['name']);code=self.cli(['wait',rec['name']],230)
  self.bind(rec,self.images['qa'])
  if code!='0':
   failure=safe_load(path);reason=failure.get('code');check(type(reason) is str and re.fullmatch('RESOURCE_[A-Z_]{1,80}',reason),'RESOURCE_WORKER_FAILURE_RECEIPT');raise core.ProbeError(reason)
  elapsed=time.monotonic()-started;after=self.counters(app);value=validate_worker(safe_load(path),tenant)
  return {'tenant':tenant,'profile':value,'cgroup_before':before,'cgroup_after':after,'delta':resource_delta(before,after,elapsed),'image_id':self.candidate_id}
 def execute(self):
  self.report.update(scope='ACCEPTED_ROUTINE_CGROUP_OBSERVATIONS_ONLY',source_product=PRODUCT,dispatch=os.environ['GITHUB_SHA'],rows=[],tenants_completed=[],release_authorized=False)
  self.report['source']['candidate']=PRODUCT
  self.budget=Budget(self.out);self.cli=core.BudgetCLI(self.cli,self.budget);self.persist();self.prepare_images();self.prepare_pg()
  for tenant in (141,142):
   db,env=self.seed(tenant);self.budget.enter('smoke');self.phase('resource_active_'+str(tenant));before=self.qa('fingerprint',timeout=30)
   app=self.run_container('app-'+str(tenant)+'-medium-on',self.candidate_id,env);origin='http://'+app['name']+':8080'
   try:
    self.qa('health',origin=origin,timeout=65);start_identity=self.identity(app,'candidate',True);self.reader_checks(app,True)
    row=self.cohort(app,tenant);row['identity_start']=start_identity;row['identity_end']=self.identity(app,'candidate',True);self.report['rows'].append(row);self.persist()
   finally:
    self.stop_app(app);self.bind(app,self.candidate_id)
   row['graceful_shutdown']=True;self.persist()
   after=self.qa('fingerprint',timeout=30);check(before==after,'RESOURCE_FINGERPRINT_CHANGED')
   count=self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-Atc',"SELECT count(*) FROM pg_stat_activity WHERE datname='"+db+"'"])
   check(count=='0','RESOURCE_SESSIONS_REMAIN');self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-v','ON_ERROR_STOP=1','-c','DROP DATABASE "'+db+'"'])
   self.report['tenants_completed'].append({'tenant':tenant,'fingerprint_unchanged':True,'zero_sessions':True,'database_dropped':True});self.persist()
  self.budget.check();self.budget.finish_active();self.report['status']='OBSERVATIONS_COMPLETE_CLEANUP_PENDING';self.persist()

async def sample(cfg,env):
 import httpx
 from app import database
 from app.services.riwayat_jeda import riwayat_jeda
 from sqlalchemy import text
 from bs4 import BeautifulSoup
 check(cfg['shape']==SHAPE and cfg['row_counts']=={'jeda_proses':4000,'jeda_catatan':1344},'RESOURCE_WORKER_PROFILE')
 owner=cfg['owner'];tenant=cfg['company'];check(re.fullmatch('gs-[0-9a-f]{16}',owner) and tenant in (141,142) and env['GS_OWNER']==owner and env['GS_COMPANY']==str(tenant),'RESOURCE_WORKER_OWNER')
 from urllib.parse import urlsplit
 u=urlsplit(env['DATABASE_URL']);check(u.scheme=='postgresql+asyncpg' and u.hostname=='127.0.0.1' and u.port==5432 and u.username=='fixture' and u.path=='/uji_gs_'+owner[3:]+'_'+str(tenant)+'_medium' and not u.query and not u.fragment,'RESOURCE_WORKER_DB')
 check(env['GS_ORIGIN']=='http://'+owner+'-app-'+str(tenant)+'-medium-on:8080','RESOURCE_WORKER_ORIGIN')
 result={'tenant':tenant,'profile':PROFILE,'shape':SHAPE,'rows':cfg['row_counts'],'groups':[],'connections_peak_sampled':0,'canonical_parity':True,'status':'COMPLETE'}
 try:
  expected={}
  async with database.SessionLocal() as db:
   for kind in ('giling','sosoh'):
    for page in PAGES:expected[kind,page]=await riwayat_jeda(db,jenis='giling' if kind=='giling' else 'penyosohan',id_=cfg['ids'][kind],params={'halaman_jeda':str(page)})
  async with httpx.AsyncClient(base_url=env['GS_ORIGIN'],trust_env=False,timeout=8,follow_redirects=False) as h:
   for kind in ('giling','sosoh'):
    for surface,n in [('rest',READS),('html',HTML_READS)]:
     values=[];url=('/api/padiflow/v1/riwayat/'+kind+'/' if surface=='rest' else '/riwayat-'+kind+'/')+str(cfg['ids'][kind])+('/jeda' if surface=='rest' else '')
     for i in range(n+3):
      page=PAGES[i%3];params={'halaman_jeda':str(page)}
      if surface=='html':params['tab_detail']='riwayat'
      started=time.monotonic();q=await h.get(url,params=params,headers={'Cookie':cfg['cookie_name']+'='+cfg['cookies']['admin']});elapsed=(time.monotonic()-started)*1000
      check(q.status_code==200,'RESOURCE_HTTP')
      if surface=='rest':check(q.json()==expected[kind,page] and q.headers.get('cache-control')=='private, no-store','RESOURCE_CANONICAL_REST')
      else:
       body=BeautifulSoup(q.text,'html.parser').get_text(' ',strip=True);check(all(x['sebab'] in body for x in expected[kind,page]['items']),'RESOURCE_CANONICAL_HTML')
      if i>=3:values.append(elapsed)
      if i%10==0:
       async with database.SessionLocal() as db:count=int(await db.scalar(text('SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()')))
       result['connections_peak_sampled']=max(result['connections_peak_sampled'],count)
     s=core.stats(values);result['groups'].append({'kind':kind,'surface':surface,'n':n,'pages':list(PAGES),'p50_ms':s['p50_ms'],'p95_ms':s['p95_ms']})
 finally:await database.engine.dispose()
 return validate_worker(result,tenant)
def worker():
 result_path=None;writable=False
 try:
  env=dict(os.environ);path=Path(env['GS_CFG']);check(path.parent==Path('/proof'),'RESOURCE_CFG_PATH');cfg=safe_load(path)
  result_path=Path(env['GS_RESOURCE_RESULT']);check(result_path==Path('/proof')/('resource-'+str(cfg['company'])+'.json') and not result_path.exists(),'RESOURCE_RESULT_PATH');writable=True
  os.environ.update(cfg['env']);value=asyncio.run(asyncio.wait_for(sample(cfg,env),210));raw=json.dumps(value,allow_nan=False);check(len(raw.encode())<=131072,'RESOURCE_RESULT_SIZE')
  fd=os.open(result_path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
  with os.fdopen(fd,'w') as f:f.write(raw)
 except Exception as error:
  reason=str(error) if isinstance(error,core.ProbeError) and re.fullmatch('RESOURCE_[A-Z_]{1,80}',str(error)) else ('RESOURCE_WORKER_TIMEOUT' if isinstance(error,TimeoutError) else 'RESOURCE_WORKER_STOP')
  if writable:
   try:
    fd=os.open(result_path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as f:json.dump({'status':'STOP','code':reason},f)
   except OSError:pass
  print(reason);raise SystemExit(2)

def validate_completed(v,source):
 check(source.get('product')==PRODUCT and source.get('dispatch')==os.environ.get('GITHUB_SHA') and source.get('parent')==PARENT and source.get('base')==gate.BASE and source.get('profile')==PROFILE,'RESOURCE_FINAL_SOURCE')
 check(v.get('source_product')==PRODUCT and v.get('dispatch')==source['dispatch'] and v.get('status')=='OBSERVATIONS_COMPLETE_CLEANUP_PENDING' and [x['tenant'] for x in v.get('rows',[])]==[141,142],'RESOURCE_INCOMPLETE')
 check(v.get('tenants_completed')==[{'tenant':t,'fingerprint_unchanged':True,'zero_sessions':True,'database_dropped':True} for t in (141,142)],'RESOURCE_FINAL_TENANT_CLEANUP')
 image=v.get('images',{}).get('candidate',{});config=image.get('config')
 check(type(config) is str and re.fullmatch('sha256:[0-9a-f]{64}',config) and image.get('all_oci_blobs_verified') is True and image.get('loaded_container_config_matches') is True,'RESOURCE_FINAL_IMAGE')
 check(type(image.get('manifest')) is str and re.fullmatch('sha256:[0-9a-f]{64}',image['manifest']) and type(image.get('diff_ids')) is list and image['diff_ids'] and all(type(d) is str and re.fullmatch('sha256:[0-9a-f]{64}',d) for d in image['diff_ids']),'RESOURCE_FINAL_DIGESTS')
 check(v.get('runtime_binary_sha256',{}).get('candidate')==REUSED_BINARIES,'RESOURCE_FINAL_BINARY_REUSE')
 flags=set(gate.load(gate.ROOT/'gate/read-profile.json')['flags'])
 for row in v['rows']:
  validate_worker(row['profile'],row['tenant']);resource_delta(row['cgroup_before'],row['cgroup_after'],row['delta']['wall_seconds'])
  check(row.get('image_id')==config and row.get('graceful_shutdown') is True,'RESOURCE_FINAL_RUNTIME_CUSTODY')
  for key in ('identity_start','identity_end'):
   ident=row.get(key,{});f=ident.get('flags_match',{});check(ident.get('binary_sha256')==REUSED_BINARIES and type(f) is dict and set(f)==flags and all(x is True for x in f.values()),'RESOURCE_FINAL_ACTIVE_IDENTITY')
 return True

def finalize_success(out):
 out=Path(out);core.validate_output(out);v=safe_load(out/'resource-work.private.json',2**20);clean=safe_load(out/'cleanup.json');source=safe_load(out/'source.public.json')
 check(clean.get('remaining_owned_resources')==0 and clean.get('private_inputs_removed') is True and not clean.get('errors'),'RESOURCE_CLEANUP')
 validate_completed(v,source)
 # No promotion of old strict HOLD; no new resource acceptance threshold invented.
 result={'status':'RESOURCE_OBSERVATIONS_COMPLETE_NO_RELEASE_AUTHORIZATION','source':source,'rows':v['rows'],'tenants_completed':v['tenants_completed'],'images':v['images'],'build_stages':v['build_stages'],'runtime_binary_sha256':v['runtime_binary_sha256'],'cleanup':{'remaining_owned_resources':0,'private_inputs_removed':True},'historical_strict_verifier':'UNCHANGED_HOLD','api_p95_200ms_observed':all(g['p95_ms']<=200 for row in v['rows'] for g in row['profile']['groups'] if g['surface']=='rest'),'owner_250ms_acceptance_waived':True,'production':False,'release_authorized':False}
 raw=json.dumps(result,allow_nan=False);check(len(raw.encode())<=262144,'RESOURCE_PUBLIC_SIZE');core.put(out/'resource-summary.public.json',result);print('GS_RESOURCE_RECEIPTS_BEGIN\n'+raw+'\nGS_RESOURCE_RECEIPTS_END')
def finalize(out):
 try:return finalize_success(out)
 except Exception as error:
  out=Path(out);core.validate_output(out)
  code=str(error) if isinstance(error,core.ProbeError) and re.fullmatch('[A-Z0-9_:.-]{1,120}',str(error)) else 'RESOURCE_FINALIZE_STOP'
  result={'status':'STOP','code':code,'release_authorized':False,'production':False,'historical_strict_verifier':'UNCHANGED_HOLD'}
  try:
   work=safe_load(out/'resource-work.private.json',2**20);failure=work.get('first_failure',{});reason=failure.get('reason','');phase=failure.get('phase','')
   if type(reason) is str and re.fullmatch('[A-Z0-9_:.-]{1,120}',reason) and type(phase) is str and re.fullmatch('[a-z0-9_-]{1,80}',phase):result['first_failure']={'phase':phase,'reason':reason}
   result['completed_tenants']=[v['tenant'] for v in work.get('tenants_completed',[]) if type(v) is dict and v.get('tenant') in (141,142)]
  except Exception:pass
  try:
   clean=safe_load(out/'cleanup.json');result['cleanup']={'remaining_owned_resources':clean.get('remaining_owned_resources'),'private_inputs_removed':clean.get('private_inputs_removed') is True,'error_count':len(clean.get('errors',[]))}
  except Exception:result['cleanup']={'available':False}
  raw=json.dumps(result,allow_nan=False);check(len(raw.encode())<=8192,'RESOURCE_STOP_RECEIPT_SIZE');core.put(out/'resource-summary.public.json',result);print('GS_RESOURCE_RECEIPTS_BEGIN\n'+raw+'\nGS_RESOURCE_RECEIPTS_END');raise core.ProbeError('RESOURCE_FINAL_STOP') from None

def main():
 p=argparse.ArgumentParser();p.add_argument('action',choices=['preflight','run','cleanup','finalize']);p.add_argument('--base',required=True);p.add_argument('--candidate',required=True);p.add_argument('--out',required=True);a=p.parse_args()
 try:
  if a.action=='preflight':preflight(a.base,a.candidate,a.out)
  elif a.action=='cleanup':core.smoke_cleanup(a.out)
  elif a.action=='finalize':finalize(a.out)
  else:
   check((Path(a.out)/'source.public.json').is_file(),'RESOURCE_PREFLIGHT_MISSING');obj=ResourceGate(a.base,a.candidate,a.out)
   core.put(Path(a.out)/'smoke-owner.private.json',{'owner':obj.owner})
   try:obj.execute()
   except BaseException as e:obj.record_failure(e);obj.persist();raise
 except Exception as error:
  code=str(error) if isinstance(error,core.ProbeError) and re.fullmatch('[A-Z0-9_:.-]{1,120}',str(error)) else 'RESOURCE_HOST_STOP'
  print(code);raise SystemExit(2)
if __name__=='__main__':main()
