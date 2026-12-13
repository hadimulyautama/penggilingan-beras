"""Isolated application test driver. Product/provider/image recipe remain unchanged."""
from pathlib import Path
import argparse,hashlib,json,math,os,re,secrets,sys,time
import gate,oci_probe as core,pg_fixture_probe as pg,browser_probe as browser
check=core.check
ProbeError=core.ProbeError
put=core.put
require_pg_target=core.require_pg_target
validate_output=core.validate_output
qa_failure_public=core.qa_failure_public
reader_failure_public=core.reader_failure_public
BudgetCLI=core.BudgetCLI
def provider_file_evidence(path):
 """Read only bytes; export hashes/ELF structure, never executable bytes or strings."""
 import hashlib,os,re,stat,struct
 def require(ok):
  if not ok:raise ValueError('PROVIDER_ELF_UNSUPPORTED_OR_INVALID')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 with os.fdopen(fd,'rb') as f:
  before=os.fstat(f.fileno());size=before.st_size;require(stat.S_ISREG(before.st_mode) and 0<size<=256*1024**2)
  def read_at(offset,length):
   require(type(offset) is int and type(length) is int and 0<=offset<=size and 0<=length<=size-offset)
   f.seek(offset);data=f.read(length);require(len(data)==length);return data
  def digest_at(offset,length):
   require(0<=offset<=size and 0<=length<=size-offset);f.seek(offset);h=hashlib.sha256()
   while length:
    b=f.read(min(length,65536));require(bool(b));h.update(b);length-=len(b)
   return h.hexdigest()
  result={'sha256':digest_at(0,size),'bytes':size,'executable':bool(before.st_mode&0o111),'elf':{'unavailable':'UNSUPPORTED_OR_INVALID'}}
  try:
   header=read_at(0,64);require(header[:7]==b'\x7fELF\x02\x01\x01');v=struct.unpack('<16sHHIQQQIHHHHHH',header)
   _,kind,machine,_,_,phoff,shoff,_,ehsize,phsize,phnum,shsize,shnum,shstr=v
   require(machine==62 and kind in (2,3) and ehsize==64 and phsize==56 and 0<phnum<=512 and (shnum==0 or shsize==64) and shnum<=4096)
   interp=None;dynamic=False
   for i in range(phnum):
    p=struct.unpack('<IIQQQQQQ',read_at(phoff+i*phsize,56));ptype,_,offset,_,_,length,_,_=p
    if ptype==3:
     require(interp is None and length<=4096);interp={'bytes':length,'sha256':digest_at(offset,length)}
    if ptype==2:dynamic=True
   sections={};time_literals={'status':'NO_RODATA','date_sha256':[],'time_sha256':[],'truncated':False};wanted={b'.text',b'.rodata',b'.data',b'.note.gnu.build-id',b'.comment',b'.dynamic',b'.dynstr'}
   if shnum:
    require(shstr<shnum);headers=[struct.unpack('<IIQQQQIIQQ',read_at(shoff+i*shsize,64)) for i in range(shnum)];st=headers[shstr];require(st[5]<=1024**2);names=read_at(st[4],st[5])
    for section in headers:
     n=section[0];require(n<len(names));end=names.find(b'\x00',n);require(end>=n);name=names[n:end]
     if name in wanted:
      key=name.decode('ascii');require(key not in sections and section[1]!=8);sections[key]={'bytes':section[5],'sha256':digest_at(section[4],section[5])}
      if key=='.rodata':
       if section[5]>8*1024**2:time_literals['status']='NOT_SCANNED_LIMIT'
       else:
        raw=read_at(section[4],section[5]);patterns={'date_sha256':rb'(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) [ 0-3][0-9] [12][0-9]{3}\x00','time_sha256':rb'[0-2][0-9]:[0-5][0-9]:[0-5][0-9]\x00'};time_literals['status']='HEURISTIC_HASHES_ONLY'
        for field,pattern in patterns.items():
         hashes=sorted({hashlib.sha256(m.group()[:-1]).hexdigest() for m in re.finditer(pattern,raw)});time_literals[field]=hashes[:8];time_literals['truncated']=time_literals['truncated'] or len(hashes)>8
   result['elf']={'class':64,'byteorder':'little','machine':machine,'type':kind,'dynamic_segment':dynamic,'interpreter':interp,'sections':sections,'c_time_literals':time_literals}
  except (ValueError,struct.error):pass
  after=os.fstat(f.fileno());require((before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)==(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns));return result

def validate_provider_evidence(v):
 check(type(v) is dict and set(v)=={'sha256','bytes','executable','elf'},'PROVIDER_WITNESS_FIELDS')
 check(type(v['sha256']) is str and re.fullmatch('[0-9a-f]{64}',v['sha256']) is not None and type(v['bytes']) is int and 0<v['bytes']<=256*1024**2 and v['executable'] is True,'PROVIDER_WITNESS_FILE')
 e=v['elf']
 if e=={'unavailable':'UNSUPPORTED_OR_INVALID'}:return True
 check(type(e) is dict and set(e)=={'class','byteorder','machine','type','dynamic_segment','interpreter','sections','c_time_literals'} and e['class']==64 and e['byteorder']=='little' and e['machine']==62 and e['type'] in (2,3) and type(e['dynamic_segment']) is bool,'PROVIDER_WITNESS_ELF')
 def digest(v,limit):return type(v) is dict and set(v)=={'bytes','sha256'} and type(v['bytes']) is int and 0<=v['bytes']<=limit and type(v['sha256']) is str and re.fullmatch('[0-9a-f]{64}',v['sha256']) is not None
 check(e['interpreter'] is None or digest(e['interpreter'],4096),'PROVIDER_WITNESS_INTERPRETER')
 check(type(e['sections']) is dict and set(e['sections'])<={'.text','.rodata','.data','.note.gnu.build-id','.comment','.dynamic','.dynstr'} and all(digest(x,v['bytes']) for x in e['sections'].values()),'PROVIDER_WITNESS_SECTIONS')
 t=e['c_time_literals'];check(type(t) is dict and set(t)=={'status','date_sha256','time_sha256','truncated'} and t['status'] in ('NO_RODATA','NOT_SCANNED_LIMIT','HEURISTIC_HASHES_ONLY') and type(t['truncated']) is bool,'PROVIDER_WITNESS_LITERAL_FIELDS')
 for field in ('date_sha256','time_sha256'):check(type(t[field]) is list and len(t[field])<=8 and all(type(h) is str and re.fullmatch('[0-9a-f]{64}',h) is not None for h in t[field]) and t[field]==sorted(set(t[field])),'PROVIDER_WITNESS_LITERAL_DIGESTS')
 return True

def provider_witness_program():
 import inspect
 return inspect.getsource(provider_file_evidence)+"\nimport json,os\ntry:\n result={'file':provider_file_evidence('/app/bin/padiflow-pelanggan-reader'),'loader_override_present':{n:n in os.environ for n in ('LD_PRELOAD','LD_LIBRARY_PATH')}}\nexcept Exception:result={'probe_error':'PROVIDER_FILE_UNAVAILABLE'}\nprint(json.dumps(result))\n"

def provider_declared_inputs(base,candidate,pins):
 """Declared build inputs only. No live environment or tool-version assertions."""
 import tomllib
 rows={}
 for mode,root in (('baseline',Path(base)),('candidate',Path(candidate))):
  root=root.resolve();manifest=root/'rust-reader/Cargo.toml';lock=root/'rust-reader/Cargo.lock';docker=(root/'Dockerfile').read_text();lines=docker.splitlines();start=next(i for i,x in enumerate(lines) if x.startswith('FROM '));end=next(i for i in range(start+1,len(lines)) if lines[i].startswith('FROM '));stage='\n'.join(x for x in lines[start:end] if x.strip() and not x.lstrip().startswith('#'))
  tree={}
  for prefix in ('rust-reader/src','backend/src'):
   for p in sorted((root/prefix).rglob('*')):
    check(not p.is_symlink(),'PROVIDER_INPUT_SYMLINK')
    if p.is_file():tree[str(p.relative_to(root))]=gate.sha(p)
  spec=tomllib.loads(manifest.read_text());profile=spec.get('profile',{}).get('release',{});dependencies=spec.get('dependencies',{});dep_features={k:{'default_features':x.get('default-features',True),'features':x.get('features',[])} for k,x in dependencies.items() if type(x) is dict}
  rows[mode]={'manifest_sha256':gate.sha(manifest),'lock_sha256':gate.sha(lock),'copy_tree':tree,'copy_tree_sha256':hashlib.sha256(json.dumps(tree,sort_keys=True,separators=(',',':')).encode()).hexdigest(),'rust_stage_sha256':hashlib.sha256(stage.encode()).hexdigest(),'workdir':'/reader' if 'WORKDIR /reader' in stage else None,'build_command_sha256':hashlib.sha256('cargo build --locked --release && cargo test --locked --release --lib'.encode()).hexdigest(),'expected_build_command_present':'RUN cargo build --locked --release && cargo test --locked --release --lib' in stage,'release_profile_sha256':hashlib.sha256(json.dumps(profile,sort_keys=True).encode()).hexdigest(),'dependency_features_sha256':hashlib.sha256(json.dumps(dep_features,sort_keys=True).encode()).hexdigest(),'git_commit_arg_declared_in_provider_stage':bool(re.search(r'^ARG RAILWAY_GIT_COMMIT_SHA(?:\s|=|$)',stage,re.M)),'rustflags_explicitly_declared_in_stage':bool(re.search(r'^(ARG|ENV) .*RUSTFLAGS',stage,re.M)),'installed_provider_path':'/app/bin/padiflow-pelanggan-reader','copy_provider_binary_present':'COPY --from=rust-reader /reader/target/release/padiflow-pelanggan-reader /app/bin/padiflow-pelanggan-reader' in docker}
 return {'status':'DECLARED_INPUTS_ONLY','rust_material':pins['materials']['rust'],'platform':'linux/amd64','build_environment_observed':False,'compiler_linker_versions_observed':False,'resolved_feature_closure_observed':False,'rows':rows}

class SmokeBudget(core.SmokeBudget):
 ACTIVE_SECONDS=3300
 LIMITS={'candidate':1020,'qa':360,'baseline':900,'pg_seed':180,'smoke':780}
class BudgetedPGEngine:
 def __init__(self,cli):self.cli=cli
 def status(self,args,timeout=3):
  try:return {'docker_rc':0,'stdout':self.cli(args,timeout=timeout),'timeout':False}
  except core.ProbeError as e:
   if str(e)=='DOCKER_COMMAND_TIMEOUT':return {'docker_rc':None,'stdout':'','timeout':True}
   if str(e)=='DOCKER_COMMAND_FAILED':return {'docker_rc':None,'stdout':'','timeout':False}
   raise  # Disk/group/global budget denial must not become a retryable PG error.
class AttachedPGBarrier(pg.Fixture):
 def __init__(self,adapter):
  self.adapter=adapter;self.clock=adapter.budget.clock;self.sleep=time.sleep;self.started=self.clock();self.pg=adapter.pg;self.engine=BudgetedPGEngine(adapter.cli);self.operation='setup'
  self.report={'scope':'AUTHENTICATED_PG_BARRIER_ONLY','status':'RUNNING','image':pg.PG_IMAGE,'events':[],'events_dropped':0,'first_transient':None,'first_failure':None,'version_number':None,'version_response_sha256':None,'readonly':False};self.persist()
 def persist(self):self.adapter.report['pg_barrier']=json.loads(json.dumps(self.report));self.adapter.persist()
class AppGate(core.SameJobSmoke):
 def persist(self):
  value=core.smoke_public(self);value['pg_barrier']=self.report.get('pg_barrier');value['browser_failure']=self.report.get('browser_failure');value.update({k:self.report.get(k) for k in ('browser_preflight','old_image','old_image_cycles','old_image_failure','provider_binary_witnesses','provider_declared_inputs','provider_witness_errors')});core.put(self.out/'smoke-work.public.json',value)
 def prepare_pg(self):
  self.budget.enter('pg_seed');self.phase('smoke_pg_image_prepare');core.check(self.pins['materials']['postgres']==pg.PG_IMAGE,'PG_PIN_BRIDGE_MISMATCH')
  try:self.cli(['image','inspect',pg.PG_IMAGE],5)
  except core.ProbeError as e:
   if str(e)!='DOCKER_COMMAND_FAILED':raise
   self.cli(['pull','--platform','linux/amd64',pg.PG_IMAGE],60)
  values=json.loads(self.cli(['image','inspect',pg.PG_IMAGE,'--format','{{json .RepoDigests}}'],5));core.check(type(values) is list and any(type(v) is str and v.endswith('@'+pg.PG_IMAGE.rsplit('@',1)[1]) for v in values),'PG_PINNED_IMAGE_NOT_PROVEN')
  self.phase('smoke_pg_startup');net=self.owned.create('network',self.owner+'-net',['network','create','--internal','--label',core.LABEL+'='+self.owner,self.owner+'-net']);self.network=net['name']
  self.pw=secrets.token_hex(24);ep=self.envfile('postgres',{'POSTGRES_USER':'fixture','POSTGRES_PASSWORD':self.pw,'POSTGRES_DB':'postgres'})
  self.pg=self.owned.create('container',self.owner+'-pg',['run','-d','--pull=never','--platform','linux/amd64','--name',self.owner+'-pg','--label',core.LABEL+'='+self.owner,'--network',self.network,'--cpus','1','--memory','768m','--env-file',str(ep),'--tmpfs','/var/lib/postgresql:rw,nosuid,nodev,size=512m',pg.PG_IMAGE,'-c','max_connections=48','-c','shared_buffers=64MB'])
  barrier=AttachedPGBarrier(self)
  try:barrier.probe()
  except pg.Stop as e:raise core.ProbeError(str(e)) from None
  self.report['server_version']=barrier.report['version_number'];core.require_pg_target(self.report['server_version']);self.persist()
 def prepare_images(self):
  self.budget.enter('candidate');self.phase('smoke_candidate_setup');self.smoke_builder,self.builder_rec=self.builder()
  root=gate.recipe((self.base/'Dockerfile').read_text(),(self.candidate/'Dockerfile').read_text(),self.pins,self.manifest)
  self.candidate_record=self.build_one('candidate',root,'pf_giling_sosoh',900);self.phase('verify_candidate_content');self.verify_candidate_content();self.persist()
  self.budget.enter('qa');self.phase('smoke_qa_setup')
  recipe=core.qa_recipe(root)+'\nCOPY tools/gs_gate/browser_probe.py /app/tools/gs_gate/browser_probe.py\nCOPY tools/gs_gate/app_gate.py tools/gs_gate/oci_probe.py tools/gs_gate/pg_fixture_probe.py tools/gs_gate/gate.py /app/tools/gs_gate/\nENV PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers\nRUN python -c \'import importlib.metadata,platform; o=platform.freedesktop_os_release(); assert (o["ID"],o["VERSION_ID"]) in {("debian","12"),("debian","13"),("ubuntu","22.04"),("ubuntu","24.04")}; assert importlib.metadata.version("playwright")=="1.62.0"\' && python -m playwright install --with-deps webkit && chmod -R a+rX /opt/pw-browsers\n'
  self.build_one('qa',recipe,'pf_gate_qa',240)
  expected={'tools/gs_gate/qa_probe.py':gate.sha(self.candidate/'tools/gs_gate/qa_probe.py'),'tools/gs_gate/browser_probe.py':gate.sha(self.candidate/'tools/gs_gate/browser_probe.py'),'tests/pg/test_gs_gate_fixture.py':gate.sha(self.candidate/'tools/gs_gate/fixture_seed.py'),'app/services/riwayat_jeda.py':gate.sha(self.base/'app/services/riwayat_jeda.py')}
  expected.update({name:gate.sha(self.candidate/name) for name in ('tools/gs_gate/app_gate.py','tools/gs_gate/oci_probe.py','tools/gs_gate/pg_fixture_probe.py','tools/gs_gate/gate.py')})
  self.content('qa',expected);self.report['qa_content_verified']=True;self.verify_webkit_available();self.build_old_image();self.phase('release_builder');self.cli(['buildx','rm',self.smoke_builder],60);self.builder_rec['removed']=True;self.owned.save()

 def verify_webkit_available(self):
  self.phase('qa_webkit_available')
  code="import json\nvalue={'ready':False,'reason':'QA_PREFLIGHT_NOT_COMPLETE','version':None}\ntry:\n import bs4,httpx,sqlalchemy,asyncpg,importlib.metadata\n from playwright.sync_api import sync_playwright\n assert importlib.metadata.version('playwright')=='1.62.0'\n with sync_playwright() as p:\n  b=p.webkit.launch(headless=True);page=b.new_page();page.goto('data:text/html,<title>owned QA preflight</title>');value={'ready':page.title()=='owned QA preflight','reason':'QA_PREFLIGHT_COMPLETE','version':b.version};b.close()\nexcept ImportError:value['reason']='QA_IMPORT_UNAVAILABLE'\nexcept Exception:value['reason']='QA_BROWSER_LAUNCH_FAILED'\nprint(json.dumps(value));raise SystemExit(0 if value['ready'] else 2)\n"
  rec=self.run_container('browser-available',self.images['qa'],{},['-B','-c',code],'none');status=self.cli(['wait',rec['name']],30);raw=self.cli(['logs',rec['name']],3);check(len(raw.encode())<=1024,'QA_WEBKIT_RECEIPT_SIZE');v=json.loads(raw)
  reason=v.get('reason');check(reason in ('QA_PREFLIGHT_COMPLETE','QA_IMPORT_UNAVAILABLE','QA_BROWSER_LAUNCH_FAILED','QA_PREFLIGHT_NOT_COMPLETE'),'QA_WEBKIT_REASON');self.report['browser_preflight']={'ready':v.get('ready') is True,'reason':reason,'version':v.get('version') if type(v.get('version')) is str and re.fullmatch('[0-9.]{1,40}',v['version']) else None,'qa_image_id':self.images['qa'],'network':'none'};self.persist()
  check(status=='0' and self.report['browser_preflight']['ready'] and self.report['browser_preflight']['version'] is not None,'QA_WEBKIT_UNAVAILABLE')

 def build_old_image(self):
  self.budget.enter('baseline');self.phase('old_image_prepare')
  text=gate.baseline_recipe((self.base/'Dockerfile').read_text(),self.pins);recipe=self.private/'baseline.Dockerfile';recipe.write_text(text);tag=self.owner+'-baseline:local';rec=self.owned.reserve('image',self.owner+'-baseline');rec['name']=tag
  archive=self.private/'baseline.docker.tar';oci=self.private/'baseline.oci.tar';self.budget.start_image('baseline');self.phase('build_export_baseline')
  args=['buildx','build','--progress=plain','--builder',self.smoke_builder,'--platform','linux/amd64','-f',str(recipe),'--target','pf_native_runtime','--tag',tag,'--label',core.LABEL+'='+self.owner,'--build-arg','RAILWAY_GIT_COMMIT_SHA='+gate.BASE,'--provenance=false','--output','type=docker,compression=uncompressed,force-compression=true,dest='+str(archive),'--output','type=oci,dest='+str(oci),str(self.base)]
  progress=core.BuildProgress(self.budget.clock);self.cli.progress=progress
  try:self.cli(args,780)
  finally:self.cli.progress=None;self.report.setdefault('build_progress',{})['baseline']=progress.receipt();self.persist()
  self.phase('verify_exports_baseline');self.budget.verify_archive(archive);self.budget.verify_archive(oci);ev=core.oci_verify(oci);check(ev['labels'].get(core.LABEL)==self.owner,'OLD_IMAGE_OWNER');config=core.docker_archive_verify(archive,ev['config'],ev['diff_ids'])
  self.phase('load_config_baseline');rec['load_started']=True;self.owned.save();self.cli(['load','--input',str(archive)],120);rec.update(id=config,created=True);self.owned.save();loaded=self.owned.inspect(rec);check(loaded['Id']==config,'OLD_IMAGE_CONFIG_MISMATCH');ev['loaded_container_config_matches']=True
  self.images['baseline']=config;self.baseline_record=rec;self.report['images']['baseline']=ev
  self.report['old_image']={'source':gate.BASE,'source_root_sha256':gate.sha(self.base/'Dockerfile'),'recipe_sha256':gate.sha(recipe),'config':config,'manifest':ev['manifest'],'all_oci_blobs_verified':True,'loaded_config_verified':True,'exports':[{'format':'docker' if p==archive else 'oci','sha256':gate.sha(p),'bytes':p.stat().st_size} for p in (archive,oci)],'comparison':'source9bb rebuilt with approved pinned Python base; not claimed identical to historical production digest'}
  for p in (archive,oci):check(p.parent==self.private and p.is_file() and not p.is_symlink(),'OLD_IMAGE_EXPORT_SCOPE');p.unlink()
  self.budget.finish_image();check(progress.receipt()['steps'] and not progress.receipt()['unavailable'],'OLD_IMAGE_BUILD_PROGRESS');self.persist()
 def run_container(self,suffix,image,env,command=None,namespace=None):
  if image==self.images.get('baseline'):
   check(command is None and namespace is None and re.fullmatch('app-(141|142)-small-baseline',suffix) is not None,'OLD_IMAGE_RUN_SCOPE');check(self.owned.inspect(self.baseline_record)['Id']==image,'OLD_IMAGE_ID_CHANGED')
   rec=core.Adapter.run_container(self,suffix,image,env,command,namespace);self.bind(rec,image);return rec
  return super().run_container(suffix,image,env,command,namespace)
 def observe_provider_before_guard(self,app,mode,enabled):
  check(mode in ('candidate','baseline') and type(enabled) is bool,'PROVIDER_WITNESS_MODE');expected=self.candidate_id if mode=='candidate' else self.images['baseline'];self.bind(app,expected)
  rows=self.report.setdefault('provider_binary_witnesses',[]);errors=self.report.get('provider_witness_errors',[]);check(type(rows) is list and type(errors) is list and len(rows)+len(errors)<16,'PROVIDER_WITNESS_LIMIT')
  if 'provider_declared_inputs' not in self.report:
   try:self.report['provider_declared_inputs']=provider_declared_inputs(self.base,self.candidate,self.pins)
   except Exception:self.report['provider_declared_inputs']={'status':'DECLARED_INPUTS_UNAVAILABLE','build_environment_observed':False,'compiler_linker_versions_observed':False,'resolved_feature_closure_observed':False}
  program=provider_witness_program()
  try:raw=self.cli(['exec',app['name'],'python','-B','-c',program],5)
  except core.ProbeError:
   self.report.setdefault('provider_witness_errors',[]).append({'mode':mode,'image_id':expected,'code':'PROVIDER_WITNESS_ENGINE_OR_BUDGET_FAILURE'});self.persist();raise
  try:
   check(type(raw) is str and len(raw.encode())<=16384,'PROVIDER_WITNESS_SIZE');value=json.loads(raw);check(type(value) is dict and set(value)=={'file','loader_override_present'},'PROVIDER_WITNESS_PAYLOAD');validate_provider_evidence(value['file']);flags=value['loader_override_present'];check(type(flags) is dict and set(flags)=={'LD_PRELOAD','LD_LIBRARY_PATH'} and all(type(x) is bool for x in flags.values()),'PROVIDER_WITNESS_ENV_FLAGS')
   rows.append({'mode':mode,'enabled':enabled,'image_id':expected,'status':'OBSERVED_BEFORE_UNCHANGED_GUARD','evidence':value['file'],'loader_override_present':flags})
  except (core.ProbeError,ValueError,TypeError,KeyError):
   self.report.setdefault('provider_witness_errors',[]).append({'mode':mode,'image_id':expected,'code':'PROVIDER_WITNESS_UNAVAILABLE'})
  self.persist()
 def identity(self,app,mode,enabled):
  self.observe_provider_before_guard(app,mode,enabled)
  result=super().identity(app,mode,enabled);self.same_fixture(app);result['same_fixture_db']=True;return result
 def same_fixture(self,rec):
  from urllib.parse import urlsplit
  db=urlsplit(self.qa_env['DATABASE_URL']).path[1:];tenant=self.qa_env['GS_COMPANY'];check(tenant in ('141','142') and re.fullmatch('uji_gs_'+self.owner[3:]+'_'+tenant+'_small',db) is not None,'RUNTIME_DB_EXPECTATION_SCOPE')
  host=self.pg['name'];check(host==self.owner+'-pg','RUNTIME_PG_EXPECTATION_SCOPE')
  code='import json;from app import database;u=database.engine.url;print(json.dumps({"same_fixture":u.host=='+repr(host)+' and u.port==5432 and u.database=='+repr(db)+' and u.username=="fixture"}))'
  value=json.loads(self.cli(['exec',rec['name'],'python','-B','-c',code],5));check(value=={'same_fixture':True},'RUNTIME_DB_CONFIG_MISMATCH')
 def old_native_probe(self,origin,tenant):
  path=self.private/('old-native-'+str(tenant)+'.json');check(not path.exists(),'OLD_NATIVE_STALE_RECEIPT');env={**self.qa_env,'GS_CFG':'/proof/'+self.cfg.name,'GS_ORIGIN':origin,'GS_OLD_RESULT':'/proof/'+path.name}
  command=['-B','-c','import sys,runpy;sys.path.insert(0,"/app/tools/gs_gate");g=runpy.run_path("/app/tools/gs_gate/app_gate.py");g["old_native_cli"]()']
  rec=self.run_container('old-qa-'+str(tenant),self.images['qa'],env,command,'container:'+self.pg['name'])
  try:code=self.cli(['wait',rec['name']],50)
  except core.ProbeError as e:
   self.report['old_image_failure']={'tenant':tenant,'code':'OLD_NATIVE_WAIT_TIMEOUT' if str(e)=='DOCKER_COMMAND_TIMEOUT' else 'OLD_NATIVE_ENGINE_FAILED','exit_code':None};self.persist();raise
  if not (path.is_file() and not path.is_symlink() and path.stat().st_size<=65536):
   self.report['old_image_failure']={'tenant':tenant,'code':'OLD_NATIVE_NO_RECEIPT','exit_code':int(code) if re.fullmatch('[0-9]{1,3}',code) and int(code)<=255 else None};self.persist();raise core.ProbeError('OLD_NATIVE_RECEIPT_PATH')
  v=gate.load(path)
  if code!='0':
   reason=v.get('code','');reason=reason if type(reason) is str and re.fullmatch('OLD_[A-Z0-9_]{1,80}',reason) else 'OLD_NATIVE_EXECUTION_FAILED';self.report['old_image_failure']={'tenant':tenant,'code':reason};self.persist();raise core.ProbeError('OLD_NATIVE_QA_FAILED')
  validate_old_native(v,tenant);return v
 def old_cycle(self,tenant,env):
  self.budget.admit(120);app=None;row=None;prior=getattr(self,'qa_mode','candidate');self.qa_mode='baseline';image=self.images['baseline']
  try:
   with self.budget.window('old_cycle',120):
    with self.budget.window('old_health',30):
     self.phase('old_image_start_'+str(tenant));settings=dict(env)
     for flag in self.profile['flags']:settings[flag]='0'
     app=self.run_container('app-'+str(tenant)+'-small-baseline',image,settings);origin='http://'+app['name']+':8080';self.qa('smoke-health',origin=origin,off=True,timeout=30)
    try:
     with self.budget.window('old_reads',50):
      self.phase('old_image_reads_'+str(tenant));identity=self.identity(app,'baseline',False);readers=self.reader_checks(app,False);probe=self.old_native_probe(origin,tenant)
      row={'tenant':tenant,'candidate_image_id':self.candidate_id,'start_image_id':image,'identity_start_verified':True,'binary_flags':identity,'readers':readers,'probe':probe,'source':gate.BASE}
    except BaseException as e:self.record_failure(e);raise
    finally:
     with self.budget.window('old_shutdown',40):
      self.phase('old_image_shutdown_'+str(tenant))
      if row is not None:self.identity(app,'baseline',False);row['identity_end_verified']=True
      self.stop_app(app);self.bind(app,image)
    row.update(end_image_id=image,graceful_shutdown=True);self.report.setdefault('old_image_cycles',[]).append(row);self.persist()
  finally:self.qa_mode=prior

 def browser_failure(self,rec,tenant,code,stage,exit_code=None):
  state={'available':False}
  try:
   value=json.loads(self.cli(['inspect','--type','container',rec['name']],2));value=value[0];raw=value['State'];number=raw['ExitCode']
   if value['Id']==rec['id'] and value['Config']['Labels'].get(core.LABEL)==self.owner and value['Image']==self.images['qa'] and type(raw['Running']) is bool and type(raw['OOMKilled']) is bool and type(number) is int and 0<=number<=255:state={'available':True,'running':raw['Running'],'oom_killed':raw['OOMKilled'],'exit_code':number}
  except Exception:pass  # Diagnostics cannot replace the first work error.
  number=int(exit_code) if type(exit_code) is str and re.fullmatch('[0-9]{1,3}',exit_code) and int(exit_code)<=255 else None
  self.report['browser_failure']={'tenant':tenant,'code':code,'stage':stage,'exit_code':number,'container_state':state};self.persist()
 def browser(self,origin,tenant):
  path=self.private/('browser-'+str(tenant)+'.json');core.check(not path.exists(),'BROWSER_STALE_RECEIPT')
  env={**self.qa_env,'GS_CFG':'/proof/'+self.cfg.name,'GS_ORIGIN':origin,'GS_BROWSER_RESULT':'/proof/'+path.name}
  command=['-B','-c','import runpy; runpy.run_path("/app/tools/gs_gate/browser_probe.py",run_name="__main__")']
  rec=self.run_container('browser-'+str(tenant),self.images['qa'],env,command,'container:'+self.pg['name'])
  try:code=self.cli(['wait',rec['name']],40)
  except core.ProbeError as e:
   self.browser_failure(rec,tenant,'BROWSER_WAIT_TIMEOUT' if str(e)=='DOCKER_COMMAND_TIMEOUT' else 'BROWSER_ENGINE_FAILED','WAIT');raise
  if not (path.is_file() and not path.is_symlink() and path.stat().st_size<=65536):
   self.browser_failure(rec,tenant,'BROWSER_NO_RECEIPT','MISSING_RECEIPT',code);raise core.ProbeError('BROWSER_RECEIPT_PATH')
  value=gate.load(path)
  if code!='0':
   reason=value.get('code','');reason=reason if type(reason) is str and re.fullmatch('BROWSER_[A-Z0-9_]{1,80}',reason) else 'BROWSER_EXECUTION_FAILED'
   self.report['browser_failure']={'tenant':tenant,'code':reason,'stage':value.get('stage') if value.get('stage') in browser.STAGES else 'UNKNOWN'};self.persist();raise core.ProbeError('BROWSER_QA_FAILED')
  try:browser.validate_result(value,tenant)
  except AssertionError as e:
   reason=str(e) if re.fullmatch('BROWSER_[A-Z0-9_]{1,80}',str(e)) else 'BROWSER_RESULT';self.report['browser_failure']={'tenant':tenant,'code':reason,'stage':'RECEIPT'};self.persist();raise core.ProbeError('BROWSER_RECEIPT_INVALID') from None
  return value

 def cycle(self,tenant,mode,env):
     on=mode=='on';fallback=tenant==141 and on;duration=(120 if fallback else 90)+(45 if on else 0)
     self.budget.admit(duration);result=None;app=None
     with self.budget.window('cycle',duration):
         with self.budget.window('health',30):
             self.phase('smoke_start_'+str(tenant)+'_'+mode);settings=dict(env)
             for flag in self.profile['flags']:settings[flag]='1' if on else '0'
             # Check the originally verified image tag has not been rebound, but run by ID.
             check(self.owned.inspect(self.candidate_record)['Id']==self.candidate_id,'SMOKE_CANDIDATE_ID_CHANGED')
             app=self.run_container('app-'+str(tenant)+'-small-'+mode,self.candidate_id,settings);origin='http://'+app['name']+':8080'
             self.qa('smoke-health',origin=origin,off=not on,timeout=30)
         try:
             with self.budget.window('reads',20):
                 self.phase('smoke_reads_'+str(tenant)+'_'+mode);self.bind(app,self.candidate_id);identity=self.identity(app,'candidate',on);check(identity['binary_sha256']==self.report['candidate_content']['binary_sha256'],'SMOKE_RUNTIME_BINARY_CUSTODY');readers=self.reader_checks(app,on)
                 probe=self.qa('smoke',origin=origin,off=not on,timeout=20)
                 result={'tenant':tenant,'mode':mode,'start_image_id':self.candidate_id,'identity_start_verified':True,'source_binary_flags':identity,'readers':readers,'probe':probe,'flag_restore_only':mode=='rollback'}
             if on:
                 with self.budget.window('browser',45):
                     self.phase('smoke_browser_'+str(tenant));result['browser']=self.browser(origin,tenant)
             if fallback:
                 with self.budget.window('fallback',30):
                     self.phase('smoke_fallback');self.reader_checks(app,True,kill=True)
                     check(self.qa('smoke-fallback',origin=origin,off=False,timeout=20)['fallback_503'] is True,'SMOKE_FALLBACK_NOT_PROVEN');result['fallback_503']=True
             # Verify source/binary/flags while still running, then verify ID after graceful stop.
         except BaseException as e:
             self.record_failure(e);raise
         finally:
             with self.budget.window('shutdown',40):
                 self.phase('smoke_shutdown_'+str(tenant)+'_'+mode)
                 if result is not None:self.identity(app,'candidate',on);result['identity_end_verified']=True
                 self.stop_app(app);self.bind(app,self.candidate_id)
         result['end_image_id']=self.candidate_id;result['graceful_shutdown']=True
     self.report['cycles'].append(result);self.persist()

 def execute(self):
     self.report.update(scope='SAME_JOB_ACTIVE_BROWSER_SOURCE9BB_IMAGE_RECOVERY',engineering_status='WORK_IN_PROGRESS_CLEANUP_PENDING',release_status='HOLD_OLD_IMAGE_ROLLBACK_FULL_PROFILE_BROWSER_UNPROVEN',cycles=[],tenants_completed=[])
     self.budget=SmokeBudget(self.out);self.cli=BudgetCLI(self.cli,self.budget);self.persist()
     self.prepare_images();self.prepare_pg()
     for tenant in (141,142):
         db,env=self.seed(tenant);self.budget.enter('smoke')
         self.phase('smoke_fingerprint_before_'+str(tenant))
         with self.budget.window('fingerprint',15):before=self.qa('fingerprint',timeout=15)
         for mode in (('off','on','rollback') if tenant==141 else ('on',)):self.cycle(tenant,mode,env)
         self.old_cycle(tenant,env)
         with self.budget.window('fingerprint_drop',15):
             self.phase('smoke_fingerprint_after_'+str(tenant));after=self.qa('fingerprint',timeout=15);check(before==after,'BUSINESS_FINGERPRINT_CHANGED')
             self.phase('smoke_drop_'+str(tenant))
             count=self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-Atc',"SELECT count(*) FROM pg_stat_activity WHERE datname='"+db+"'"])
             check(count=='0','FIXTURE_CONNECTIONS_NOT_CLOSED');self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-v','ON_ERROR_STOP=1','-c','DROP DATABASE "'+db+'"'])
             self.report['tenants_completed'].append({'tenant':tenant,'business_auth_fingerprint_match':True,'zero_sessions':True,'exact_db_dropped':True,'metadata_scope':'existing canonical oracle excludes native monitoring/usage telemetry'});self.persist()
     self.report['engineering_status']='WORK_COMPLETE_CLEANUP_PENDING';self.budget.check();self.budget.finish_active();self.persist();return self.report


def validate_seal(candidate):
 root=Path(candidate).resolve();spec=gate.load(root/'gate/adapter-contract.json');core.check(spec.get('implementation_status')=='IMPLEMENTED_UNIT_REVIEWED_RUNTIME_UNVERIFIED' and spec.get('driver')=='tools/gs_gate/app_gate.py' and spec.get('driver_sha256')==gate.sha(root/'tools/gs_gate/app_gate.py'),'APP_GATE_SEAL')
 existing={'tools/gs_gate/gate.py','tools/gs_gate/oci_probe.py','tools/gs_gate/qa_probe.py','tools/gs_gate/fixture_seed.py','gate/read-profile.json','gate/materials.json','gate/overlay63.json','gate/protected28.json','gate/publication-files.json','Dockerfile'}
 added={'tools/gs_gate/app_gate.py','tools/gs_gate/browser_probe.py','tools/gs_gate/pg_fixture_probe.py'};core.check(set(spec['code_files'])==existing|added,'APP_GATE_SEAL_FILESET')
 gate.validate_adapter_files(root,{**spec,'code_files':{name:spec['code_files'][name] for name in existing}})
 for name in added:
  path=root/name;core.check(path.is_file() and not path.is_symlink() and root in path.resolve().parents,'APP_GATE_SEAL_PATH');core.check(gate.sha(path)==spec['code_files'][name],'APP_GATE_EXTRA_HASH')
def work(base,candidate,out):
 core.validate_context(base,candidate,out);validate_seal(candidate)
 clock=Path(out)/'setup-start.monotonic';core.check(clock.is_file() and not clock.is_symlink() and clock.stat().st_size<=64,'SMOKE_SETUP_CLOCK_REQUIRED');elapsed=time.monotonic()-float(clock.read_text());core.check(math.isfinite(elapsed) and 0<=elapsed<=180,'SMOKE_SETUP_TIME_BUDGET')
 adapter=AppGate(base,candidate,out);core.put(Path(out)/'smoke-owner.private.json',{'owner':adapter.owner,'source':adapter.report['source']})
 try:return adapter.execute()
 except BaseException as e:
  adapter.record_failure(e);adapter.report['engineering_status']='STOP';adapter.report['reason']=adapter.report['first_failure']['reason']
  if hasattr(adapter,'budget'):adapter.budget.finish_active()
  adapter.persist();raise core.ProbeError(adapter.report['reason']) from None
def validate_barrier(value):
 core.check(type(value) is dict and value.get('scope')=='AUTHENTICATED_PG_BARRIER_ONLY' and value.get('status')=='SQL_PROBE_PASS_CLEANUP_PENDING' and value.get('version_number')=='18.6' and value.get('readonly') is True and value.get('first_failure') is None,'APP_PG_BARRIER_NOT_PROVEN')
 events=value.get('events',[]);core.check(type(events) is list and 1<=len(events)<=64 and re.fullmatch('[0-9a-f]{64}',value.get('version_response_sha256','')) is not None,'APP_PG_BARRIER_RECEIPT')
 core.check(events[-1].get('operation')=='version_readonly' and events[-1].get('docker_rc')==0 and events[-1].get('client_rc')==0 and events[-1].get('timeout') is False,'APP_PG_SQL_NOT_PROVEN')
 return True
def smoke_complete(value,clean):
    check(value.get('engineering_status')=='WORK_COMPLETE_CLEANUP_PENDING','SMOKE_WORK_INCOMPLETE')
    check(not clean.get('errors') and clean.get('remaining_owned_resources')==0 and clean.get('private_inputs_removed') is True,'SMOKE_CLEANUP_NOT_PROVEN')
    require_pg_target(value.get('server_version'))
    b=value.get('budget',{});check(b.get('active_limit_seconds')==3300 and type(b.get('active_elapsed_ms')) in (int,float) and math.isfinite(b['active_elapsed_ms']) and 0<=b['active_elapsed_ms']<=3300000,'SMOKE_BUDGET_PROOF')
    used=b.get('group_used_seconds',{});check(set(used)==set(SmokeBudget.LIMITS) and all(type(used[k]) in (int,float) and math.isfinite(used[k]) and 0<=used[k]<=limit for k,limit in SmokeBudget.LIMITS.items()),'SMOKE_PHASE_BUDGET_PROOF')
    check(b.get('initial_free_bytes',0)>=64*1024**3 and b.get('minimum_free_bytes',0)>=16*1024**3 and 0<=b.get('maximum_observed_growth_bytes',-1)<=48*1024**3,'SMOKE_DISK_PROOF')
    source=value['source'];check(source.get('base')==gate.BASE and all(source.get(k) is True for k in ('code63_verified','provider27_unchanged','baseline_root_verified')),'SMOKE_SOURCE_PROOF')
    check(source.get('candidate_root_sha256')==gate.load(gate.ROOT/'gate/adapter-contract.json')['production_root_sha256'],'SMOKE_ROOT_PROOF')
    image=value['images']['candidate'];expected=value['candidate_id']
    check(re.fullmatch('sha256:[0-9a-f]{64}',expected) and expected==image['config'] and re.fullmatch('sha256:[0-9a-f]{64}',image.get('manifest','')) and image.get('all_oci_blobs_verified') is True and image.get('loaded_container_config_matches') is True,'SMOKE_CUSTODY_IMAGE')
    content=value.get('candidate_content',{});check(content.get('source_and_komit_match') is True and content.get('default_flags_off') is True and content.get('application_started') is False,'SMOKE_CANDIDATE_CONTENT_PROOF')
    check(value.get('qa_content_verified') is True and value.get('qa_rootfs_prefix_verified') is True,'SMOKE_QA_CUSTODY')
    wanted=[(141,'off'),(141,'on'),(141,'rollback'),(142,'on')];rows=value.get('cycles',[])
    check([(r.get('tenant'),r.get('mode')) for r in rows]==wanted,'SMOKE_CYCLE_MATRIX')
    for row in rows:
        check(row.get('start_image_id')==expected==row.get('end_image_id') and row.get('identity_start_verified') is True and row.get('identity_end_verified') is True and row.get('graceful_shutdown') is True,'SMOKE_CYCLE_CUSTODY')
        check(row.get('source_binary_flags',{}).get('binary_sha256')==content.get('binary_sha256'),'SMOKE_RUNTIME_BINARY_CUSTODY')
        matches=row.get('source_binary_flags',{}).get('flags_match',{});check(set(matches)==set(gate.load(gate.ROOT/'gate/read-profile.json')['flags']) and all(v is True for v in matches.values()),'SMOKE_FLAG_PROOF')
        check(row.get('probe',{}).get('parity') is True and row['probe'].get('permissions') is True,'SMOKE_CYCLE_FUNCTION')
    check(rows[1].get('fallback_503') is True and rows[2].get('flag_restore_only') is True,'SMOKE_FLAG_FALLBACK')
    done=value.get('tenants_completed',[]);check([r.get('tenant') for r in done]==[141,142] and all(all(r.get(k) is True for k in ('business_auth_fingerprint_match','zero_sessions','exact_db_dropped')) for r in done),'SMOKE_FIXTURE_COMPLETION')
    stages=value.get('build_stages',[]);check([r.get('kind') for r in stages]==['candidate','qa'],'SMOKE_BUILD_STAGES')
    for stage in stages:
        check(stage.get('loaded_config_verified') is True and stage.get('config')==value['images'][stage['kind']]['config'],'SMOKE_STAGE_LOAD')
        formats=[v.get('format') for v in stage.get('exports',[])];check(formats==(['docker','oci'] if stage['kind']=='candidate' else ['docker']),'SMOKE_ARCHIVE_SET')
        for export in stage['exports']:check(type(export.get('bytes')) is int and 0<export['bytes']<=4*1024**3 and re.fullmatch('[0-9a-f]{64}',export.get('sha256','')),'SMOKE_ARCHIVE_PROOF')
    return True


def finalize_smoke(out):
    out=Path(out);validate_output(out);path=out/'smoke-work.public.json';value={}
    try:
        check(path.is_file() and not path.is_symlink() and path.stat().st_size<=1024**2,'SMOKE_WORK_RECEIPT_MISSING')
        value=gate.load(path);check(type(value) is dict,'SMOKE_WORK_RECEIPT_TYPE');check(value['source']['base']==gate.BASE and value['source']['candidate']==os.environ.get('GITHUB_SHA'),'SMOKE_SOURCE_CONTEXT')
        cp=out/'cleanup.json';check(cp.is_file() and not cp.is_symlink() and cp.stat().st_size<=65536,'SMOKE_CLEANUP_RECEIPT_PATH');clean=gate.load(cp);check(type(clean) is dict,'SMOKE_CLEANUP_RECEIPT_TYPE');check(not (out/'private').exists(),'SMOKE_PRIVATE_INPUTS_REMAIN');smoke_complete(value,clean)
        value['engineering_status']='PASS_CANDIDATE_FIRST_SMOKE'
    except (ProbeError,OSError,KeyError,ValueError,TypeError) as e:
        if type(value) is not dict:value={}
        value['engineering_status']='STOP';value.setdefault('reason',str(e) if isinstance(e,ProbeError) else type(e).__name__)
        try:
            cp=out/'cleanup.json';check(cp.is_file() and not cp.is_symlink() and cp.stat().st_size<=65536,'SMOKE_CLEANUP_RECEIPT_PATH');clean=gate.load(cp);check(type(clean) is dict,'SMOKE_CLEANUP_RECEIPT_TYPE')
        except (ProbeError,OSError,ValueError,TypeError):clean={'errors':['CLEANUP_RECEIPT_MISSING_OR_INVALID'],'remaining_owned_resources':None,'private_inputs_removed':False}
    allowed=('source','scope','engineering_status','release_status','reason','first_failure','active_phase','server_version','build_progress','build_stages','recipe_hashes','candidate_content','qa_content_verified','qa_rootfs_prefix_verified','candidate_id','cycles','tenants_completed','images','budget','timeline','deploy_authorized','cleanup_pending','qa_failure','reader_probe_failure')
    value={k:v for k,v in value.items() if k in allowed}
    if 'qa_failure' in value:value['qa_failure']=qa_failure_public(value['qa_failure'])
    if 'reader_probe_failure' in value:value['reader_probe_failure']=reader_failure_public(value['reader_probe_failure'])
    value.update(cleanup=clean,cleanup_pending=False,deploy_authorized=False,release_status='HOLD_OLD_IMAGE_ROLLBACK_FULL_PROFILE_BROWSER_UNPROVEN')
    put(out/'summary.json',value);put(out/'public-materials.json',{k:value.get(k) for k in ('source','images','candidate_id','build_stages','qa_content_verified','qa_rootfs_prefix_verified')});put(out/'public-metrics.json',{'cycles':value.get('cycles',[]),'scope':'first smoke only; no p95 or DOM proof'})
    check(value['engineering_status']=='PASS_CANDIDATE_FIRST_SMOKE','SMOKE_NOT_PROVEN');return value


def finalize(out):
 out=Path(out);value={};error=None
 try:
  value=finalize_smoke(out);raw=gate.load(out/'smoke-work.public.json');validate_barrier(raw.get('pg_barrier'));value['pg_barrier']=raw['pg_barrier']
  rows=[r for r in value['cycles'] if r['mode']=='on'];core.check([r['tenant'] for r in rows]==[141,142],'APP_BROWSER_TENANTS')
  for row in rows:browser.validate_result(row.get('browser'),row['tenant'])
  for k in ('browser_preflight','old_image','old_image_cycles','provider_binary_witnesses','provider_declared_inputs','provider_witness_errors'):value[k]=raw.get(k)
  validate_old_image(value)
  value['engineering_status']='PASS_FUNCTIONAL_ACTIVE_BROWSER_OLD_IMAGE_ROLLBACK'
 except (core.ProbeError,AssertionError,OSError,KeyError,ValueError,TypeError) as e:
  error=e
  if (out/'summary.json').is_file():value=gate.load(out/'summary.json')
  if (out/'smoke-work.public.json').is_file():
   raw=gate.load(out/'smoke-work.public.json')
   for key in ('pg_barrier','browser_failure','browser_preflight','old_image','old_image_cycles','old_image_failure','provider_binary_witnesses','provider_declared_inputs','provider_witness_errors'):
    if raw.get(key) is not None:value[key]=raw[key]
  value['engineering_status']='STOP';value.setdefault('reason',str(e) if isinstance(e,(core.ProbeError,AssertionError)) and re.fullmatch('[A-Z0-9_:]+',str(e)) else 'APP_GATE_NOT_PROVEN')
 value['deploy_authorized']=False;value['release_status']='HOLD_ACCEPTED_PROFILE_AND_DOM_TARGET_UNPROVEN';value['old_image_rollback_verified']=error is None
 core.put(out/'summary.json',value);core.put(out/'public-metrics.json',{'cycles':value.get('cycles',[]),'scope':'small active WebKit plus source9bb image rollback; no p95/production or historical39acc image equivalence claim'})
 if error:raise core.ProbeError('APP_GATE_NOT_PROVEN') from None
 return value
def validate_old_native(v,tenant):
 check(type(v) is dict and v.get('status')=='PASS' and v.get('company')==tenant,'OLD_NATIVE_RESULT')
 check(all(v.get(k) is True for k in ('canonical_history','permissions','foreign_denied','old_rest_absent','old_asset_absent')),'OLD_NATIVE_PROOF')
 rows=v.get('reads');check(type(rows) is list and [(x.get('kind'),x.get('page')) for x in rows]==[(k,p) for k in ('giling','sosoh') for p in (1,2,999)],'OLD_NATIVE_MATRIX')
 return True
async def old_native_reads(cfg,origin):
 import httpx
 from bs4 import BeautifulSoup
 from app import database
 from app.services.riwayat_jeda import riwayat_jeda
 import qa_probe
 cfg['cookies']['foreign_other']=qa_probe.smoke_foreign(cfg)
 result={'status':'PASS','company':cfg['company'],'canonical_history':True,'permissions':True,'foreign_denied':True,'old_rest_absent':True,'old_asset_absent':True,'reads':[]}
 try:
  async with httpx.AsyncClient(base_url=origin,trust_env=False,timeout=5,follow_redirects=False) as h:
   async def get(path,role='admin',params=None):return await h.get(path,params=params,headers={} if role=='guest' else {'Cookie':cfg['cookie_name']+'='+cfg['cookies'][role]})
   for kind,allowed,denied in [('giling','g1','g2'),('sosoh','g2','g1')]:
    leaf='/riwayat-'+kind+'/'+str(cfg['ids'][kind]);api='/api/padiflow/v1/riwayat/'+kind+'/'+str(cfg['ids'][kind])+'/jeda'
    for role,status in ((allowed,200),(denied,403),('guest',303),('foreign_other',303)):
     q=await get(leaf,role);check(q.status_code==status,'OLD_NATIVE_ACCESS')
     if status==303:check(q.headers.get('location','').startswith('/masuk?next='),'OLD_NATIVE_LOGIN_DESTINATION')
    check((await get(api)).status_code==404,'OLD_NATIVE_REST_NOT_ABSENT')
    for page in (1,2,999):
     params={'halaman_jeda':str(page)}
     async with database.SessionLocal() as db:expected=await riwayat_jeda(db,jenis='giling' if kind=='giling' else 'penyosohan',id_=cfg['ids'][kind],params=params)
     response=await get(leaf,params=params);check(response.status_code==200,'OLD_NATIVE_HTML_STATUS');body=BeautifulSoup(response.text,'html.parser').get_text(' ',strip=True);check(all(x['sebab'] in body for x in expected['items']),'OLD_NATIVE_HISTORY_PARITY')
     result['reads'].append({'kind':kind,'page':page,'canonical_page':expected['halaman'],'canonical_total':expected['jumlah']})
   check((await get('/riwayat-ui/riwayat-nav.js')).status_code==404,'OLD_NATIVE_ASSET_NOT_ABSENT')
  return result
 finally:await database.engine.dispose()
def old_native_cli():
 import asyncio
 from urllib.parse import urlsplit
 result={'status':'STOP','code':'OLD_NATIVE_NOT_COMPLETE'};path=Path(os.environ['GS_OLD_RESULT']);check(path.parent==Path('/proof'),'OLD_NATIVE_OUTPUT_SCOPE')
 try:
  config=Path(os.environ['GS_CFG']);check(config.parent==Path('/proof') and config.is_file() and not config.is_symlink() and config.stat().st_size<=65536,'OLD_NATIVE_CFG_SCOPE');cfg=gate.load(config);owner=cfg['owner'];tenant=cfg['company'];check(re.fullmatch('gs-[0-9a-f]{16}',owner) is not None and tenant in (141,142) and str(tenant)==os.environ['GS_COMPANY'] and owner==os.environ['GS_OWNER'],'OLD_NATIVE_OWNER')
  origin=os.environ['GS_ORIGIN'];check(origin=='http://'+owner+'-app-'+str(tenant)+'-small-baseline:8080','OLD_NATIVE_ORIGIN');url=urlsplit(os.environ['DATABASE_URL']);check(url.hostname=='127.0.0.1' and url.port==5432 and url.path[1:]=='uji_gs_'+owner[3:]+'_'+str(tenant)+'_small','OLD_NATIVE_DB_SCOPE');os.environ.update(cfg['env']);result=asyncio.run(asyncio.wait_for(old_native_reads(cfg,origin),45));validate_old_native(result,tenant)
 except Exception as e:result={'status':'STOP','code':str(e) if isinstance(e,core.ProbeError) and re.fullmatch('OLD_[A-Z0-9_]{1,80}',str(e)) else 'OLD_NATIVE_EXECUTION_FAILED'}
 core.put(path,result);print('OLD_NATIVE_'+result['status']);raise SystemExit(0 if result['status']=='PASS' else 2)
def validate_old_image(value):
 old=value.get('old_image',{});image=value.get('images',{}).get('baseline',{});config=old.get('config');comparison=gate.load(gate.ROOT/'gate/adapter-contract.json')['comparison'];check(old.get('recipe_sha256')==comparison['recipe_sha256'],'OLD_IMAGE_RECIPE_PROOF');check(old.get('source')==gate.BASE and old.get('source_root_sha256')==gate.load(gate.ROOT/'gate/protected28.json')['Dockerfile'],'OLD_IMAGE_SOURCE_PROOF');check(type(config) is str and re.fullmatch('sha256:[0-9a-f]{64}',config) is not None and config==image.get('config') and config!=value.get('candidate_id'),'OLD_IMAGE_CONFIG_PROOF')
 check(old.get('all_oci_blobs_verified') is True and old.get('loaded_config_verified') is True and image.get('all_oci_blobs_verified') is True and image.get('loaded_container_config_matches') is True and old.get('manifest')==image.get('manifest') and re.fullmatch('sha256:[0-9a-f]{64}',old.get('manifest','')) is not None,'OLD_IMAGE_OCI_PROOF')
 exports=old.get('exports',[]);check([x.get('format') for x in exports]==['docker','oci'] and all(type(x.get('bytes')) is int and 0<x['bytes']<=4*1024**3 and re.fullmatch('[0-9a-f]{64}',x.get('sha256','')) for x in exports),'OLD_IMAGE_EXPORT_PROOF')
 rows=value.get('old_image_cycles',[]);check([r.get('tenant') for r in rows]==[141,142],'OLD_IMAGE_TENANT_MATRIX');candidate=value['candidate_content']['binary_sha256']['padiflow-pelanggan-reader'];flags=gate.load(gate.ROOT/'gate/read-profile.json')['flags']
 for row in rows:
  check(row.get('source')==gate.BASE and row.get('candidate_image_id')==value['candidate_id'] and row.get('start_image_id')==config==row.get('end_image_id') and all(row.get(k) is True for k in ('identity_start_verified','identity_end_verified','graceful_shutdown')),'OLD_IMAGE_CYCLE_CUSTODY')
  check(row.get('binary_flags',{}).get('same_fixture_db') is True,'OLD_IMAGE_DATABASE_CUSTODY')
  check(row.get('binary_flags',{}).get('binary_sha256')=={'padiflow-pelanggan-reader':candidate},'OLD_IMAGE_PROVIDER_BINARY');matches=row.get('binary_flags',{}).get('flags_match',{});check(set(matches)==set(flags) and all(x is True for x in matches.values()),'OLD_IMAGE_FLAGS');validate_old_native(row.get('probe'),row['tenant'])
 check(all(r.get('source_binary_flags',{}).get('same_fixture_db') is True for r in value['cycles']),'CANDIDATE_DATABASE_CUSTODY')
 pre=value.get('browser_preflight',{});check(pre.get('ready') is True and pre.get('qa_image_id')==value['images']['qa']['config'] and type(pre.get('version')) is str and re.fullmatch('[0-9.]{1,40}',pre['version']) is not None,'QA_WEBKIT_PREFLIGHT_PROOF')
 return True

def main():
 parser=argparse.ArgumentParser();g=parser.add_mutually_exclusive_group(required=True);g.add_argument('--same-job-smoke',action='store_true');g.add_argument('--smoke-cleanup',action='store_true');g.add_argument('--smoke-finalize',action='store_true');parser.add_argument('--base',required=True);parser.add_argument('--candidate',required=True);parser.add_argument('--out',required=True);a=parser.parse_args()
 if a.same_job_smoke:work(a.base,a.candidate,a.out)
 elif a.smoke_cleanup:core.smoke_cleanup(a.out)
 else:finalize(a.out)
if __name__=='__main__':
 try:main()
 except core.ProbeError as e:print(str(e));raise SystemExit(2)
