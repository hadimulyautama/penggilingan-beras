"""One bounded drying migration image gate. No publish, deploy or production path."""
from pathlib import Path
import argparse,hashlib,json,os,re,secrets,sys,time,shutil,subprocess
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'gs_gate'))
import gate,oci_probe as core,pg_fixture_probe as pg
check=core.check
BASE='13d53c81240be55e8c106813fea738e37257d8f8'
PARENT='ba0f918966a411091a3c6348bc6145ffd4334b57'
REF='refs/heads/codex/padiflow-pengeringan-gate-20261214'
NEW=tuple('PADIFLOW_RIWAYAT_JEDA_PENGERINGAN_'+x for x in ('RUST','REST','REACT'))
OLD=('PADIFLOW_RIWAYAT_RUST','PADIFLOW_RIWAYAT_REACT','PADIFLOW_RIWAYAT_JEDA_RUST','PADIFLOW_RIWAYAT_JEDA_REST','PADIFLOW_RIWAYAT_JEDA_REACT','PADIFLOW_RIWAYAT_JEDA_SOSOH_RUST','PADIFLOW_RIWAYAT_JEDA_SOSOH_REST','PADIFLOW_RIWAYAT_JEDA_SOSOH_REACT')
PROVIDER='82bcd20c26f998ef8ee28289858407b4ca25da29ff61df10014fdae1f16c7018'
def load(p,cap=2**20):
 p=Path(p);s=p.lstat();check(p.is_file() and not p.is_symlink() and s.st_size<=cap and s.st_nlink==1,'DRYING_INPUT_PATH');return json.loads(p.read_text())
def binding(record,expected):
 check(re.fullmatch('sha256:[0-9a-f]{64}',expected) and record.get('Image')==expected,'DRYING_IMAGE_BINDING')
def same_rows(rows):
 check(len(rows)==4 and [r['mode'] for r in rows]==['on','off','rollback','restore'],'DRYING_CYCLE_ORDER')
 check(all(x['canonical']==rows[0]['canonical'] for x in rows),'DRYING_CANONICAL_CHANGED')
def fixture_contract_prebuild(candidate):
 import ast
 try:
  producer=ast.parse((candidate/'tools/drying_gate/fixture.py').read_text());consumer=ast.parse((candidate/'tools/drying_gate/worker.py').read_text())
  shapes=[n for n in ast.walk(producer) if isinstance(n,ast.Dict) and len(n.keys)==2 and all(isinstance(x,ast.Constant) and isinstance(x.value,str) for x in n.keys) and all(isinstance(x,ast.Name) for x in n.values) and {x.id for x in n.values}=={'count','notes'}]
  bounds=[n.test for n in ast.walk(producer) if isinstance(n,ast.Assert) and isinstance(n.test,ast.Compare) and isinstance(n.test.left,ast.Tuple) and [x.id if isinstance(x,ast.Name) else None for x in n.test.left.elts]==['count','notes']]
  expected=[n for n in ast.walk(consumer) if isinstance(n,ast.Compare) and isinstance(n.left,ast.Subscript) and isinstance(n.left.slice,ast.Constant) and n.left.slice.value=='row_counts' and len(n.ops)==1 and isinstance(n.ops[0],ast.Eq) and len(n.comparators)==1 and isinstance(n.comparators[0],ast.Dict)]
  check(len(shapes)==len(bounds)==len(expected)==1,'DRYING_FIXTURE_CONTRACT_PREBUILD')
  values=dict(zip(['count','notes'],ast.literal_eval(bounds[0].comparators[0])));actual={k.value:values[v.id] for k,v in zip(shapes[0].keys,shapes[0].values)}
  check(actual==ast.literal_eval(expected[0].comparators[0])=={'jeda_proses':2000,'jeda_catatan':672},'DRYING_FIXTURE_CONTRACT_PREBUILD');return actual
 except (OSError,ValueError,KeyError,TypeError,AttributeError,SyntaxError):raise core.ProbeError('DRYING_FIXTURE_CONTRACT_PREBUILD') from None
def preflight(base,candidate,out):
 core.validate_output(out);spec=load(candidate/'gate/drying-contract.json');meta={k:os.environ.get(k,'') for k in ('GITHUB_EVENT_NAME','GITHUB_REPOSITORY','GITHUB_REF','GITHUB_RUN_ATTEMPT','GITHUB_SHA','GITHUB_JOB','DRYING_SCOPE')}
 check(meta['GITHUB_EVENT_NAME']=='workflow_dispatch' and meta['GITHUB_REPOSITORY']=='hadimulyautama/penggilingan-beras' and meta['GITHUB_REF']==REF and meta['GITHUB_RUN_ATTEMPT']=='1' and meta['GITHUB_JOB']=='pengeringan-linux' and meta['DRYING_SCOPE']=='diagnosis','DRYING_WORKFLOW_CONTEXT')
 sha=meta['GITHUB_SHA'];check(re.fullmatch('[0-9a-f]{40}',sha),'DRYING_EVENT_SHA');check(gate.git(base,'rev-parse','HEAD')==BASE and gate.git(candidate,'rev-parse','HEAD')==sha and gate.git(candidate,'rev-parse',sha+'^')==PARENT,'DRYING_SOURCE_PARENT')
 check(gate.git(candidate,'rev-parse','refs/remotes/origin/main')==BASE,'DRYING_MAIN_ADVANCED');check(not gate.git(base,'status','--porcelain') and not gate.git(candidate,'status','--porcelain'),'DRYING_DIRTY_SOURCE')
 check(spec['base']==BASE and spec['parent']==PARENT and spec['ref']==REF and spec['job_minutes']==70 and spec['active_seconds']==3600,'DRYING_CONTRACT')
 correction=['gate/drying-contract.json','tools/drying_gate/image_gate.py','tools/drying_gate/worker.py']
 check(spec['correction_paths']==correction and gate.git(candidate,'diff','--name-only',PARENT,sha).splitlines()==correction,'DRYING_PUBLIC_SCOPE')
 for rel,want in spec['hashes'].items():
  check(rel in spec['paths'] and gate.sha(candidate/rel)==want and gate.git(candidate,'ls-tree',sha,'--',rel).startswith('100644 blob '),'DRYING_HASH_MODE')
 check(set(spec['hashes'])==set(spec['paths'])-{'gate/drying-contract.json'},'DRYING_SEAL_FIELDS')
 for rel,info in spec['product'].items():check(gate.sha(candidate/rel)==info['sha256'],'DRYING_PRODUCT_HASH')
 protected=('app/services/berjalan.py','app/services/riwayat_jeda.py','backend/src/business/services/riwayat_jeda.rs','backend/src/persistence/dao/riwayat_jeda.rs','backend/src/presentation/endpoints/riwayat_jeda.rs','rust-reader/src/pelanggan.rs','rust-reader/Cargo.toml','rust-reader/Cargo.lock','requirements.txt','docker/entrypoint.sh')
 for p in protected:check((base/p).read_bytes()==(candidate/p).read_bytes(),'DRYING_SHARED_SOURCE_CHANGED')
 fixture_contract_prebuild(candidate)
 # Templates, CSS, schema and writer code must have no product delta.
 check(not any(p.startswith(('migrations/','app/web/templates/','hmu_tampilan/')) for p in spec['product']),'DRYING_PROTECTED_UI_OR_SCHEMA')
 return spec
class Budget(core.SmokeBudget):
 ACTIVE_SECONDS=3600
 LIMITS={'baseline':1140,'candidate':1140,'qa':420,'pg_seed':180,'smoke':720}
class Barrier(pg.Fixture):
 def __init__(self,adapter):
  self.a=adapter;self.pg=adapter.pg;self.engine=pg.Engine(adapter.cli.config);self.clock=adapter.budget.clock;self.sleep=time.sleep;self.started=self.clock();self.operation='ready';self.report={'events':[],'first_transient':None,'first_failure':None,'status':'RUNNING','events_dropped':0,'version_number':None,'readonly':False}
 def persist(self):self.a.report['pg_barrier']=self.report;self.a.persist()
class DryingGate(core.SameJobSmoke):
 def __init__(self,base,candidate,out,spec):
  super().__init__(base,candidate,out);self.spec=spec;self.report={'source':{'base':BASE,'candidate':os.environ['GITHUB_SHA'],'product_commit_private':spec['product_commit'],'product_tree':spec['product_tree']},'images':{},'cycles':[],'production':False,'status':'RUNNING','release_authorized':False};self.profile['flags']=list(OLD+NEW)
 def persist(self):core.put(self.out/'drying-work.json',self.report)
 def run_container(self,suffix,image,env,command=None,namespace=None):
  check(image in self.images.values(),'DRYING_UNKNOWN_IMAGE');rec=core.Adapter.run_container(self,suffix,image,env,command,namespace);binding(self.owned.inspect(rec),image);return rec
 def bind(self,rec,expected):v=self.owned.inspect(rec);binding(v,expected);return v
 def build_image(self,kind,root,timeout):
  source=self.base if kind=='baseline' else self.candidate;target='pf_gate_qa' if kind=='qa' else 'pf_giling_sosoh';recipe=self.private/(kind+'.Dockerfile');recipe.write_text(root)
  if kind!='qa':check(recipe.read_bytes()==(source/'Dockerfile').read_bytes(),'DRYING_RECIPE_CHANGED')
  self.report.setdefault('recipe_hashes',{})[kind]=gate.sha(recipe);self.budget.start_image(kind);self.phase('build_export_'+kind);self.persist();tag=self.owner+'-'+kind+':local';rec=self.owned.reserve('image',self.owner+'-'+kind);rec['name']=tag
  archive=self.private/(kind+'.docker.tar');oci=self.private/(kind+'.oci.tar');args=['buildx','build','--progress=plain','--builder',self.smoke_builder,'--platform','linux/amd64','-f',str(recipe),'--target',target,'--tag',tag,'--label',core.LABEL+'='+self.owner,'--build-arg','RAILWAY_GIT_COMMIT_SHA='+(BASE if kind=='baseline' else os.environ['GITHUB_SHA']),'--provenance=false','--output','type=docker,compression=uncompressed,force-compression=true,dest='+str(archive)]
  if kind!='qa':args+=['--output','type=oci,dest='+str(oci)]
  else:args+=['--build-context','pf_baseline_source='+str(self.base)]
  progress=core.BuildProgress(self.budget.clock);self.cli.progress=progress
  try:self.cli([*args,str(source)],timeout)
  finally:self.cli.progress=None;self.report.setdefault('build_progress',{})[kind]=progress.receipt();self.persist()
  self.phase('verify_export_'+kind);self.budget.verify_archive(archive);ev=None
  if kind!='qa':self.budget.verify_archive(oci);ev=core.oci_verify(oci);check(ev['labels'].get(core.LABEL)==self.owner,'DRYING_IMAGE_OWNER')
  config=core.docker_archive_verify(archive,ev['config'] if ev else None,ev['diff_ids'] if ev else None);rec['load_started']=True;self.owned.save();self.cli(['load','--input',str(archive)],120);rec.update(id=config,created=True);self.owned.save();loaded=self.owned.inspect(rec);check(loaded['Id']==config,'DRYING_LOADED_ID');self.images[kind]=config
  if ev:ev['loaded_container_config_matches']=True
  else:check(loaded['RootFS']['Layers'][:len(self.report['images']['candidate']['diff_ids'])]==self.report['images']['candidate']['diff_ids'],'DRYING_QA_ROOTFS');ev={'config':config,'candidate_rootfs_prefix':True}
  self.report['images'][kind]=ev;self.report.setdefault('exports',{})[kind]=[{'sha256':gate.sha(p),'bytes':p.stat().st_size} for p in ([archive,oci] if kind!='qa' else [archive])]
  for p in ([archive,oci] if kind!='qa' else [archive]):check(p.parent==self.private and not p.is_symlink(),'DRYING_ARCHIVE_OWNER');p.unlink()
  self.budget.finish_image();check(progress.receipt()['steps'] and not progress.receipt()['unavailable'],'DRYING_BUILD_PROGRESS');self.persist()
 def image_identity(self,kind):
  code='from pathlib import Path;import hashlib,json,os;r=Path("/app");print(json.dumps({"komit":(r/"KOMIT").read_text(),"binaries":{n:hashlib.sha256((r/"bin"/n).read_bytes()).hexdigest() for n in ("padiflow-pelanggan-reader","padiflow-riwayat-navigasi")},"bundle":hashlib.sha256((r/"frontend/riwayat-navigasi/dist/riwayat-nav.js").read_bytes()).hexdigest(),"new_flags_default_off":all(os.environ.get(k,"0")=="0" for k in '+repr(NEW)+')}))'
  rec=self.run_container('identity-'+kind,self.images[kind],{},['-B','-c',code],'none');check(self.cli(['wait',rec['name']],15)=='0','DRYING_IDENTITY_PROBE');v=json.loads(self.cli(['logs',rec['name']],3));check(v['komit']==(BASE if kind=='baseline' else os.environ['GITHUB_SHA']) and v['binaries']['padiflow-pelanggan-reader']==PROVIDER and v['new_flags_default_off'],'DRYING_CONTENT_IDENTITY')
  check(v['bundle']==gate.sha((self.base if kind=='baseline' else self.candidate)/'frontend/riwayat-navigasi/dist/riwayat-nav.js'),'DRYING_CONTENT_BUNDLE');self.report.setdefault('image_content',{})[kind]=v;return v
 def prepare_images(self):
  self.budget.enter('baseline');self.smoke_builder,self.builder_rec=self.builder();self.build_image('baseline',(self.base/'Dockerfile').read_text(),1000);self.image_identity('baseline')
  self.budget.enter('candidate');self.build_image('candidate',(self.candidate/'Dockerfile').read_text(),1000);self.candidate_id=self.images['candidate'];self.image_identity('candidate')
  self.budget.enter('qa');root=(self.candidate/'Dockerfile').read_text()+'''\nFROM pf_giling_sosoh AS pf_gate_qa
COPY --from=pf_baseline_source tests /app/tests
COPY --from=pf_baseline_source requirements-dev.txt /app/requirements-dev.txt
COPY --from=pf_baseline_source app/web/templates/_kerangka_langsung_registry.html /oracle/app/web/templates/_kerangka_langsung_registry.html
COPY --from=pf_baseline_source frontend/riwayat-navigasi/dist/riwayat-nav.js /oracle/frontend/riwayat-navigasi/dist/riwayat-nav.js
COPY tools/drying_gate /app/tools/drying_gate
COPY tools/gs_gate/gate.py tools/gs_gate/oci_probe.py /app/tools/gs_gate/
RUN PIP_INDEX_URL=https://pypi.org/simple python -m pip install --no-cache-dir -r /app/requirements-dev.txt
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers
RUN python -c 'import importlib.metadata; assert importlib.metadata.version("playwright")=="1.62.0"' && python -m playwright install --with-deps webkit && chmod -R a+rX /opt/pw-browsers
ENTRYPOINT []
CMD ["python"]
'''
  self.build_image('qa',root,360);self.cli(['buildx','rm',self.smoke_builder],60);self.builder_rec['removed']=True;self.owned.save()
 def prepare_pg(self):
  self.budget.enter('pg_seed');self.cli(['pull','--platform','linux/amd64',pg.PG_IMAGE],60);v=json.loads(self.cli(['image','inspect',pg.PG_IMAGE,'--format','{{json .RepoDigests}}'],5));check(any(x.endswith('@'+pg.PG_IMAGE.rsplit('@',1)[1]) for x in v),'DRYING_PG_PIN')
  self.network=self.owned.create('network',self.owner+'-net',['network','create','--internal','--label',core.LABEL+'='+self.owner,self.owner+'-net'])['name'];self.pw=secrets.token_hex(24);ep=self.envfile('pg',{'POSTGRES_USER':'fixture','POSTGRES_PASSWORD':self.pw,'POSTGRES_DB':'postgres'})
  self.pg=self.owned.create('container',self.owner+'-pg',['run','-d','--pull=never','--name',self.owner+'-pg','--label',core.LABEL+'='+self.owner,'--network',self.network,'--memory','768m','--cpus','1','--env-file',str(ep),'--tmpfs','/var/lib/postgresql:rw,nosuid,nodev,size=512m',pg.PG_IMAGE,'-c','max_connections=64','-c','shared_buffers=64MB']);Barrier(self).probe()
  self.cfg={'owner':self.owner,'secret_key':secrets.token_hex(32),'databases':{str(c):{'name':'uji_'+self.owner.replace('-','_')+'_'+str(c)} for c in (141,142)}}
  for c,d in self.cfg['databases'].items():d['url']='postgresql+asyncpg://fixture:'+self.pw+'@127.0.0.1:5432/'+d['name']
  self.cfgpath=self.private/'fixture-config.json';core.put(self.cfgpath,self.cfg)
 def sidecar(self,c,action,mode=None):
  d=self.cfg['databases'][str(c)];env={'DATABASE_URL':d['url'],'UJI_PG_URL':d['url'],'DRYING_FIXTURE_CONFIG':'/proof/fixture-config.json','GS_COMPANY':str(c),'SECRET_KEY':self.cfg['secret_key'],'MODE_UJI':'true','PERAN_PROSES':'web','PYTHONDONTWRITEBYTECODE':'1','HMU_MONITORING_ENABLED':'0'}
  result=self.private/('result-'+secrets.token_hex(6)+'.json');env.update(DRYING_RESULT='/proof/'+result.name,DRYING_ACTION=action)
  if mode:env.update(DRYING_MODE=mode,DRYING_ORIGIN='http://'+self.owner+'-app-'+str(c)+'-'+mode+':8080')
  command=['-B','-c','import runpy;runpy.run_path("/app/tools/drying_gate/worker.py",run_name="__main__")']
  if action=='seed':command=['-B','-c','import subprocess,sys,runpy;subprocess.run([sys.executable,"-m","alembic","upgrade","head"],check=True);subprocess.run([sys.executable,"-m","pytest","-p","no:cacheprovider","-o","addopts=","-q","-x","/app/tools/drying_gate/fixture.py"],check=True);runpy.run_path("/app/tools/drying_gate/complete_fixture.py",run_name="__main__")']
  rec=self.run_container('qa-'+secrets.token_hex(5),self.images['qa'],env,command,'container:'+self.pg['name']);status=self.cli(['wait',rec['name']],240 if action in ('seed','read') else 30)
  if action=='seed':check(status=='0','DRYING_SEED_FAILED');return load(self.private/('fixture-'+str(c)+'.json'))
  v=load(result)
  if status!='0' or v.get('status')!='PASS':
   self.report['first_worker_failure']={k:v.get(k) for k in ('status','reason','frames')};self.persist();raise core.ProbeError(v.get('reason','DRYING_WORKER_FAILED'))
  return v['data']
 def runtime_identity(self,app,kind,enabled):
  paths=[p for p in self.spec['product'] if p.startswith('app/')]
  code='from pathlib import Path;import hashlib,json,os;r=Path("/app");print(json.dumps({"komit":(r/"KOMIT").read_text(),"binaries":{n:hashlib.sha256((r/"bin"/n).read_bytes()).hexdigest() for n in ("padiflow-pelanggan-reader","padiflow-riwayat-navigasi")},"app_hashes":{n:hashlib.sha256((r/n).read_bytes()).hexdigest() for n in '+repr(paths)+'},"old_flags_active":all(os.environ.get(k)=="1" for k in '+repr(OLD)+'),"new_flags_match":all(os.environ.get(k,"0")=='+repr('1' if enabled else '0')+' for k in '+repr(NEW)+'),"runtime_epoch_present":"SOURCE_DATE_EPOCH" in os.environ}))'
  value=json.loads(self.cli(['exec',app['name'],'python','-B','-c',code],8));known=self.report['image_content'][kind];check(value['komit']==known['komit'] and value['binaries']==known['binaries'] and value['old_flags_active'] and value['new_flags_match'] and not value['runtime_epoch_present'],'DRYING_RUNTIME_IDENTITY')
  root=self.base if kind=='baseline' else self.candidate;check(value['app_hashes']=={p:gate.sha(root/p) for p in paths},'DRYING_RUNTIME_SOURCE_HASH');return value
 def counters(self,app):
  code='from pathlib import Path;import json;r=Path("/sys/fs/cgroup");c=dict(x.split() for x in (r/"cpu.stat").read_text().splitlines());e=dict(x.split() for x in (r/"memory.events").read_text().splitlines());print(json.dumps({"cpu_usec":int(c["usage_usec"]),"memory_current_bytes":int((r/"memory.current").read_text()),"memory_peak_bytes":int((r/"memory.peak").read_text()),"memory_limit_bytes":int((r/"memory.max").read_text()),"oom":int(e["oom"]),"oom_kill":int(e["oom_kill"])}))'
  v=json.loads(self.cli(['exec',app['name'],'python','-B','-c',code],5));check(set(v)=={'cpu_usec','memory_current_bytes','memory_peak_bytes','memory_limit_bytes','oom','oom_kill'} and all(type(x) is int and 0<=x<2**63 for x in v.values()),'DRYING_CGROUP_VALUES');check(v['memory_limit_bytes']==1024**3 and v['oom']==v['oom_kill']==0 and v['memory_current_bytes']<=v['memory_peak_bytes'],'DRYING_CGROUP_LIMIT');return v
 def cycle(self,c,f,mode):
  self.phase('drying_'+str(c)+'_'+mode);self.persist();enabled=mode in ('on','restore');kind='baseline' if mode=='rollback' else 'candidate';d=self.cfg['databases'][str(c)];env={**f['env'],'DATABASE_URL':d['url'].replace('@127.0.0.1:5432/','@'+self.pg['name']+':5432/'),'SECRET_KEY':self.cfg['secret_key'],'MODE_UJI':'true','PORT':'8080','HMU_PEKERJA_PORT':'8090','WEB_CONCURRENCY':'4','DB_POOL_SIZE':'2','DB_MAX_OVERFLOW':'1','HMU_MONITORING_ENABLED':'0','PADIFLOW_RUST_PELANGGAN':'1',**{k:'1' for k in OLD},**{k:'1' if enabled else '0' for k in NEW}}
  app=self.run_container('app-'+str(c)+'-'+mode,self.images[kind],env)
  try:
   binding(self.owned.inspect(app),self.images[kind]);start=time.monotonic();a=self.counters(app);ident=self.runtime_identity(app,kind,enabled);v=self.sidecar(c,'read',mode);v['private_reader_layout']=self.reader_checks(app,True,kill=(c==141 and mode=='on'));v['missing_reader']=self.sidecar(c,'missing',mode) if c==141 and mode=='on' else {'reused_generic_fallback':True};v['identity_start']=ident;v['identity_end']=self.runtime_identity(app,kind,enabled);check(v['identity_start']==v['identity_end'],'DRYING_IDENTITY_CHANGED');b=self.counters(app);elapsed=time.monotonic()-start;check(b['cpu_usec']>=a['cpu_usec'] and b['memory_peak_bytes']>=a['memory_peak_bytes'],'DRYING_CGROUP_RESET');v['resources']={'before':a,'after':b,'wall_seconds':elapsed,'cpu_fraction_of_two_cpu_limit':(b['cpu_usec']-a['cpu_usec'])/1e6/elapsed/2,'scope':'whole container startup plus canonical/role/browser read cohort, not per-request CPU; lifetime cgroup memory includes cache'};binding(self.owned.inspect(app),self.images[kind]);return v
  finally:self.stop_app(app);state=self.bind(app,self.images[kind])['State'];check(state['Running'] is False and state['OOMKilled'] is False and state['ExitCode']==0,'DRYING_SHUTDOWN')
 def execute(self):
  self.budget=Budget(self.out);self.cli=core.BudgetCLI(self.cli,self.budget);self.owned.cli=self.cli;self.persist();self.prepare_images();self.prepare_pg()
  for c in (141,142):
   self.budget.enter('pg_seed');self.phase('seed_'+str(c));self.persist();d=self.cfg['databases'][str(c)];self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-v','ON_ERROR_STOP=1','-c','CREATE DATABASE "'+d['name']+'"']);f=self.sidecar(c,'seed');self.budget.enter('smoke');before=self.sidecar(c,'fingerprint');rows=[]
   for mode in ('on','off','rollback','restore'):
    rows.append(self.cycle(c,f,mode));self.report['cycles_in_progress']={'company':c,'rows':rows};self.persist()
   same_rows(rows);check(before==self.sidecar(c,'fingerprint'),'DRYING_FINGERPRINT_CHANGED');self.report['cycles'].append({'company':c,'rows':rows,'fingerprint_unchanged':True,'fingerprint':before});self.persist()
   count=self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-Atc',"SELECT count(*) FROM pg_stat_activity WHERE datname='"+d['name']+"'"]);check(count=='0','DRYING_SESSIONS_REMAIN');self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-v','ON_ERROR_STOP=1','-c','DROP DATABASE "'+d['name']+'"'])
  self.budget.check();self.budget.finish_active();self.report['status']='PASS_PENDING_CLEANUP';self.persist()
def main():
 a=argparse.ArgumentParser();a.add_argument('command',choices=('preflight','run','cleanup','report'));a.add_argument('--base',type=Path,required=True);a.add_argument('--candidate',type=Path,required=True);a.add_argument('--out',type=Path,required=True);args=a.parse_args()
 if args.command=='cleanup':core.smoke_cleanup(args.out);return
 if args.command=='report':
  v=load(args.out/'drying-work.json');clean=load(args.out/'cleanup.json');clean_ok=clean.get('remaining_owned_resources')==0 and clean.get('private_inputs_removed') is True and not clean.get('errors');v['cleanup']=clean;passed=v['status']=='PASS_PENDING_CLEANUP' and clean_ok;v['status']='PASS_IMAGE_DELTA_NO_DEPLOY' if passed else 'STOP';print('DRYING_IMAGE_RECEIPTS_BEGIN');print(json.dumps(v,sort_keys=True,allow_nan=False));print('DRYING_IMAGE_RECEIPTS_END');check(passed,'DRYING_NOT_PASSED');return
 spec=preflight(args.base,args.candidate,args.out)
 if args.command=='preflight':print('DRYING_PREFLIGHT_OK');return
 adapter=DryingGate(args.base,args.candidate,args.out,spec)
 try:adapter.execute()
 except BaseException as e:adapter.report.update(status='STOP',reason=str(e) if isinstance(e,(core.ProbeError,pg.Stop)) and re.fullmatch('[A-Z0-9_:]{1,120}',str(e)) else 'DRYING_'+type(e).__name__.upper());raise
 finally:
  if hasattr(adapter,'budget'):
   try:adapter.report.update(budget=adapter.budget.receipt(),timeline=adapter.budget.timeline())
   except BaseException:adapter.report.update(status='STOP',reason='DRYING_BUDGET_UNAVAILABLE')
  adapter.persist()
if __name__=='__main__':main()
