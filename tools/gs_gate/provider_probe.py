"""One owned provider-only experiment. Original and epoch controls never authorize release."""
from pathlib import Path
import argparse,hashlib,inspect,json,math,os,re,secrets,sys,time
import app_gate as app
import gate,oci_probe as core
check=core.check
PARENT='914ade803f4b21204847fe3ad0f8d006897c233e'
REF='refs/heads/codex/padiflow-giling-sosoh-gate-v4-20261212'
JOB='giling-sosoh-provider-evidence'
VARIANTS=('original-baseline','original-candidate','epoch-baseline','epoch-candidate')
PUBLIC_PATHS=('.github/workflows/uji-rust-pelanggan.yml','gate/adapter-contract.json','gate/publication-files.json','tools/gs_gate/app_gate.py','tools/gs_gate/provider_probe.py')
ENV_KEYS=('SOURCE_DATE_EPOCH','RUSTFLAGS','CARGO_ENCODED_RUSTFLAGS','CFLAGS','CXXFLAGS','CC','CXX','AR','LD','RUSTC_WRAPPER','RUSTC_WORKSPACE_WRAPPER')
ALLOCATOR_FEATURES=frozenset(('arena','debug','debug_in_debug','extended','local_dynamic_tls','no_thp','override','secure','v2','win_direct_tls','cty'))
class Budget(core.FullImageBudget):
 ACTIVE_SECONDS=3300
 def receipt(self):return {**super().receipt(),'active_limit_seconds':3300,'build_command_cap_seconds':720,'max_builds':4}

def rust_stage(text):
 lines=text.splitlines();start=next(i for i,x in enumerate(lines) if x.startswith('FROM '));end=next(i for i in range(start+1,len(lines)) if lines[i].startswith('FROM '));body=lines[start:end];run='RUN cargo build --locked --release && cargo test --locked --release --lib';check(body.count(run)==1,'PROVIDER_STAGE_COMMAND');at=body.index(run);check(not any(x.strip() and not x.lstrip().startswith('#') for x in body[at+1:]),'PROVIDER_STAGE_TRAILING_INSTRUCTION');return '\n'.join(body[:at+1])+'\n'

def observed_provenance(root):
 """Only fixed version fields, feature names, booleans and hashes leave the image."""
 import hashlib,json,os,re,stat
 def need(ok,code):
  if not ok:raise ValueError(code)
 def read(name,limit=65536):
  fd=os.open(str(root)+'/'+name,os.O_RDONLY|os.O_NOFOLLOW)
  with os.fdopen(fd,'rb') as f:
   st=os.fstat(f.fileno());need(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and 0<st.st_size<=limit,'PROVIDER_PROVENANCE_FILE');b=f.read(limit+1);need(len(b)<=limit,'PROVIDER_PROVENANCE_SIZE');return b.decode()
 names=('rustc','cargo','cc','ld','features','environment');tools={}
 for name in names:
  need(read(name+'.rc').strip()=='0','PROVIDER_PROVENANCE_COMMAND');tools[name]=read(name+'.txt',8*1024**2 if name=='features' else 65536)
 def sha(s):return hashlib.sha256(s.encode()).hexdigest()
 def one(pattern,text):
  m=re.search(pattern,text,re.M);need(m is not None,'PROVIDER_VERSION_FORMAT');return m[1]
 rust=tools['rustc'];release=one(r'^release: ([0-9]+\.[0-9]+\.[0-9]+)$',rust);need(release=='1.99.0','PROVIDER_RUST_VERSION');cargo=one(r'^cargo ([0-9]+\.[0-9]+\.[0-9]+) ',tools['cargo']);need(cargo=='1.99.0','PROVIDER_CARGO_VERSION');cc=tools['cc'].strip();need(re.fullmatch(r'[0-9]+(?:\.[0-9]+){1,3}',cc) is not None,'PROVIDER_CC_VERSION');need(tools['ld'].startswith('GNU ld '),'PROVIDER_LD_BRAND');ld=one(r'([0-9]+\.[0-9]+(?:\.[0-9]+)?)\s*$',tools['ld'].splitlines()[0])
 compiler={'rustc_release':release,'rustc_host':one(r'^host: (x86_64-unknown-linux-gnu)$',rust),'rustc_commit':one(r'^commit-hash: ([0-9a-f]{40})$',rust),'cargo_release':cargo,'cc_version':cc,'ld_version':ld,'version_output_sha256':{k:sha(tools[k]) for k in ('rustc','cargo','cc','ld')}}
 rows=sorted(set(x.removesuffix(' (*)').strip() for x in tools['features'].splitlines() if x.strip()));need(0<len(rows)<=20000,'PROVIDER_FEATURE_COUNT');matched=[x.split('|',1)[1] for x in rows if x.startswith('libmimalloc-sys v0.1.49|')];need(bool(matched),'PROVIDER_ALLOCATOR_VERSION');features=sorted(set(f for value in matched for f in value.split(',') if f));allowed={'arena','debug','debug_in_debug','extended','local_dynamic_tls','no_thp','override','secure','v2','win_direct_tls','cty'};need(set(features)<=allowed,'PROVIDER_FEATURE_ALLOWLIST')
 env={}
 for row in tools['environment'].splitlines():
  parts=row.split('=');need(len(parts)==2 and parts[1] in ('0','1') and parts[0] not in env,'PROVIDER_ENV_FORMAT');env[parts[0]]=parts[1]=='1'
 keys={'SOURCE_DATE_EPOCH','RUSTFLAGS','CARGO_ENCODED_RUSTFLAGS','CFLAGS','CXXFLAGS','CC','CXX','AR','LD','RUSTC_WRAPPER','RUSTC_WORKSPACE_WRAPPER','EPOCH_EQUALS_ZERO'};need(set(env)==keys,'PROVIDER_ENV_KEYS')
 return {'compiler':compiler,'resolved_listing':{'sha256':sha('\n'.join(rows)),'lines':len(rows),'scope':'Cargo normal/build dependency feature listing, locked offline x86_64 target; not raw rustc invocation','allocator_version':'0.1.49','allocator_features':features},'environment_presence':env}

def inspector_main():
 import json,os,re
 result={'schema':1,'status':'STOP','release_authorized':False}
 try:
  result['binary']=provider_file_evidence('/app/bin/padiflow-pelanggan-reader');validate_provider_evidence(result['binary']);result['provenance']=observed_provenance('/proof/build');result['status']='PASS_PROVIDER_WITNESS_ONLY'
 except Exception as e:
  message=str(e);result['code']=message if type(e) is ValueError and re.fullmatch('PROVIDER_[A-Z0-9_]{1,80}',message) else 'PROVIDER_INSPECTOR_UNAVAILABLE'
 print(json.dumps(result,sort_keys=True));raise SystemExit(0 if result['status'].startswith('PASS_') else 2)

def inspector_source():
 return 'import re\ndef check(ok,code):\n if not ok:raise ValueError(code)\n'+inspect.getsource(app.provider_file_evidence)+'\n'+inspect.getsource(app.validate_provider_evidence)+'\n'+inspect.getsource(observed_provenance)+'\n'+inspect.getsource(inspector_main)+'\ninspector_main()\n'

def evidence_recipe(source,pins,controlled):
 stage=rust_stage(source);run='RUN cargo build --locked --release && cargo test --locked --release --lib'
 if controlled:stage=stage.replace(run,'ENV SOURCE_DATE_EPOCH=0\n'+run,1)
 commands={'rustc':'rustc -Vv','cargo':'cargo -V','cc':'cc -dumpfullversion','ld':'ld --version','features':"cargo tree --locked --offline --target x86_64-unknown-linux-gnu --edges normal,build --prefix none --charset ascii --color never --format '{p}|{f}'"}
 suffix='\nFROM rust-reader AS pf_provider_build_witness\nRUN mkdir /provider-evidence\n'
 for name,command in commands.items():
  script=command+' > /provider-evidence/'+name+'.txt 2>/dev/null\nr=$?\nprintf \'%s\\n\' "$r" > /provider-evidence/'+name+'.rc\n';suffix+='RUN '+json.dumps(['/bin/sh','-c',script])+'\n'
 script=''
 for key in ENV_KEYS:script+=('if [ "${__KEY__+x}" = x ]; then printf \'%s\\n\' \'__KEY__=1\'; else printf \'%s\\n\' \'__KEY__=0\'; fi\n').replace('__KEY__',key)
 script+='if [ "${SOURCE_DATE_EPOCH-}" = 0 ]; then printf \'%s\\n\' \'EPOCH_EQUALS_ZERO=1\'; else printf \'%s\\n\' \'EPOCH_EQUALS_ZERO=0\'; fi\n'
 script='(\n'+script+') > /provider-evidence/environment.txt\nr=$?\nprintf \'%s\\n\' "$r" > /provider-evidence/environment.rc\n';suffix+='RUN '+json.dumps(['/bin/sh','-c',script])+'\n'
 suffix+='\nFROM '+pins['materials']['python']+' AS pf_provider_witness\nWORKDIR /proof\nCOPY --from=rust-reader /reader/target/release/padiflow-pelanggan-reader /app/bin/padiflow-pelanggan-reader\nCOPY --from=pf_provider_build_witness /provider-evidence /proof/build\nCOPY --from=pf_witness_tools /inspector.py /proof/inspector.py\nENV PYTHONDONTWRITEBYTECODE=1\nENTRYPOINT ["python","-B","/proof/inspector.py"]\n'
 return stage+suffix

def validate_witness(v):
 check(type(v) is dict and set(v)=={'schema','status','release_authorized','binary','provenance'} and v['schema']==1 and v['status']=='PASS_PROVIDER_WITNESS_ONLY' and v['release_authorized'] is False,'PROVIDER_INSPECTOR_RESULT');app.validate_provider_evidence(v['binary']);check(v['binary']['elf'].get('class')==64 and {'.text','.rodata'}<=set(v['binary']['elf'].get('sections',{})),'PROVIDER_ELF_WITNESS_REQUIRED');p=v['provenance'];check(type(p) is dict and set(p)=={'compiler','resolved_listing','environment_presence'},'PROVIDER_PROVENANCE_FIELDS')
 c=p['compiler'];check(set(c)=={'rustc_release','rustc_host','rustc_commit','cargo_release','cc_version','ld_version','version_output_sha256'} and c['rustc_release']==c['cargo_release']=='1.99.0' and c['rustc_host']=='x86_64-unknown-linux-gnu' and re.fullmatch('[0-9a-f]{40}',c['rustc_commit']) is not None,'PROVIDER_COMPILER_FIELDS')
 for k in ('cc_version','ld_version'):check(type(c[k]) is str and re.fullmatch(r'[0-9]+(?:\.[0-9]+){1,3}',c[k]) is not None,'PROVIDER_NATIVE_VERSION')
 check(type(c['version_output_sha256']) is dict and set(c['version_output_sha256'])=={'rustc','cargo','cc','ld'} and all(type(h) is str and re.fullmatch('[0-9a-f]{64}',h) is not None for h in c['version_output_sha256'].values()),'PROVIDER_VERSION_DIGESTS')
 f=p['resolved_listing'];check(set(f)=={'sha256','lines','scope','allocator_version','allocator_features'} and re.fullmatch('[0-9a-f]{64}',f['sha256']) is not None and type(f['lines']) is int and 0<f['lines']<=20000 and f['allocator_version']=='0.1.49' and type(f['allocator_features']) is list and set(f['allocator_features'])<=ALLOCATOR_FEATURES and f['allocator_features']==sorted(set(f['allocator_features'])),'PROVIDER_FEATURE_RECEIPT');check(f['scope']=='Cargo normal/build dependency feature listing, locked offline x86_64 target; not raw rustc invocation','PROVIDER_FEATURE_SCOPE')
 e=p['environment_presence'];check(type(e) is dict and set(e)==set(ENV_KEYS)|{'EPOCH_EQUALS_ZERO'} and all(type(x) is bool for x in e.values()),'PROVIDER_ENV_RECEIPT');return True

def guard_result(a,b):
 try:check(a==b,'PROVIDER_BINARY_CHANGED');return {'passed':True,'reason':None}
 except core.ProbeError:return {'passed':False,'reason':'PROVIDER_BINARY_CHANGED'}

def compare(rows):
 check(type(rows) is list and [x.get('variant') for x in rows]==list(VARIANTS),'PROVIDER_VARIANT_MATRIX')
 for row in rows:validate_witness(row['witness'])
 for key in ('compiler','resolved_listing'):check(all(row['witness']['provenance'][key]==rows[0]['witness']['provenance'][key] for row in rows),'PROVIDER_CONFOUNDING_PROVENANCE')
 envs=[r['witness']['provenance']['environment_presence'] for r in rows];non_epoch=set(ENV_KEYS)-{'SOURCE_DATE_EPOCH'};check(all(all(e[k]==envs[0][k] for k in non_epoch) for e in envs),'PROVIDER_CONFOUNDING_ENV_PRESENCE');check(all(e['SOURCE_DATE_EPOCH'] and e['EPOCH_EQUALS_ZERO'] for e in envs[2:]),'PROVIDER_CONTROL_EPOCH_NOT_OBSERVED')
 hashes=[x['witness']['binary']['sha256'] for x in rows];original=guard_result(*hashes[:2]);control=guard_result(*hashes[2:]);classification='ORIGINAL_FAILURE_NOT_REPRODUCED' if original['passed'] else 'ORIGINAL_MISMATCH_CAPTURED';clock=False
 if control['passed'] and not original['passed'] and not any(e['SOURCE_DATE_EPOCH'] for e in envs[:2]):
  expected_date=hashlib.sha256(b'Jan  1 1970').hexdigest();expected_time=hashlib.sha256(b'00:00:00').hexdigest();stamp=[r['witness']['binary']['elf'].get('c_time_literals',{}) for r in rows];clock=all(expected_date in s.get('date_sha256',[]) and expected_time in s.get('time_sha256',[]) for s in stamp[2:]);classification='CONTROLLED_EPOCH_PAIR_EQUAL_CLOCK_LITERALS_OBSERVED' if clock else 'CONTROLLED_PAIR_EQUAL_EPOCH_EFFECT_UNCONFIRMED'
 return {'original_equality_guard':original,'controlled_equality_guard':control,'classification':classification,'controlled_clock_literal_proof':clock,'run49053421015_sole_root_cause_proven':False,'production_recipe_corrected':False,'guard_scope':'Executable SHA equality predicate only; application runtime identity gate remains unchanged and unrun','release_authorized':False}

def validate_context(base,candidate,out):
 core.validate_context(base,candidate,out);app.validate_seal(candidate);check(os.environ.get('GITHUB_JOB')==JOB and os.environ.get('GITHUB_RUN_ATTEMPT')=='1' and os.environ.get('GITHUB_REF')==REF,'PROVIDER_JOB_CONTEXT');sha=os.environ['GITHUB_SHA'];check(gate.git(candidate,'rev-parse','HEAD')==sha and gate.git(candidate,'rev-parse',sha+'^')==PARENT,'PROVIDER_PARENT_GUARD');check(not gate.git(candidate,'status','--porcelain'),'PROVIDER_DIRTY_CHECKOUT');changed=gate.git(candidate,'diff','--name-only',PARENT,sha).splitlines();check(changed==list(PUBLIC_PATHS),'PROVIDER_PUBLIC_SCOPE')
 spec=gate.load(Path(candidate)/'gate/adapter-contract.json')['provider_only_job'];check(spec['basis_parent']==PARENT and spec['input']=='provider' and spec['variants']==list(VARIANTS) and spec['active_seconds']==3300 and spec['build_seconds_each']==720 and spec['job_minutes']==70 and spec['production_recipe_changed'] is False and spec['release_authorized'] is False,'PROVIDER_SEAL_CONFIG');expected={'tools/gs_gate/provider_probe.py','.github/workflows/uji-rust-pelanggan.yml'};check(set(spec['file_sha256'])==expected,'PROVIDER_SEAL_PATHS')
 for name,want in spec['file_sha256'].items():
  p=Path(candidate)/name;check(not p.is_symlink() and gate.sha(p)==want,'PROVIDER_TOOLING_HASH');check(gate.git(candidate,'ls-tree',sha,'--',name).startswith('100644 blob '),'PROVIDER_TOOLING_MODE')
 check(rust_stage((Path(base)/'Dockerfile').read_text())==rust_stage((Path(candidate)/'Dockerfile').read_text()),'PROVIDER_RUST_PREFIX_CHANGED');return True

class ProviderOnly(core.Adapter):
 def persist(self):
  if hasattr(self,'budget'):self.report['budget']=self.budget.receipt();self.report['timeline']=self.budget.timeline()
  core.put(self.out/'provider-work.public.json',self.report)
 def phase(self,name):
  self.report['active_phase']=name
  if hasattr(self,'budget'):self.budget.phase(name)
  self.persist()
 def execute(self):
  self.report={'schema':1,'scope':'PROVIDER_ONLY_ORIGINAL_VS_EPOCH0','source':self.report['source'],'status':'RUNNING','rows':[],'release_authorized':False,'production_recipe_changed':False,'application_pg_browser_started':False}
  self.budget=Budget(self.out);self.cli=core.BudgetCLI(self.cli,self.budget);self.owned.cli=self.cli;self.phase('provider_preconditions');self.preconditions();self.report['declared_inputs']=app.provider_declared_inputs(self.base,self.candidate,self.pins);self.phase('provider_builder');builder=self.owner+'-builder';rec=self.owned.reserve('builder',builder)
  try:self.cli(['buildx','inspect',builder],5);raise core.ProbeError('PROVIDER_BUILDER_ALREADY_EXISTS')
  except core.ProbeError as e:
   if str(e)!='DOCKER_COMMAND_FAILED':raise
  self.cli(['buildx','create','--name',builder,'--driver','docker-container','--driver-opt','image='+self.pins['materials']['buildkit']],90);rec['created']=True;self.owned.save();tools=self.private/'probe-tools';tools.mkdir();(tools/'inspector.py').write_text(inspector_source());self.report['inspector_sha256']=gate.sha(tools/'inspector.py');self.persist()
  for variant in VARIANTS:self.one(variant,builder,tools)
  self.phase('provider_compare');self.report['comparison']=compare(self.report['rows']);self.persist();check(self.report['comparison']['controlled_equality_guard']['passed'],'PROVIDER_CONTROL_BINARY_CHANGED');self.report['status']='WORK_COMPLETE_CLEANUP_PENDING';self.budget.finish_active();self.persist();return self.report
 def one(self,variant,builder,tools):
  controlled=variant.startswith('epoch-');kind='baseline' if variant.endswith('baseline') else 'candidate';root=self.base if kind=='baseline' else self.candidate;source=(root/'Dockerfile').read_text();text=evidence_recipe(source,self.pins,controlled);recipe=self.private/(variant+'.Dockerfile');recipe.write_text(text);tag=self.owner+'-'+variant+':local';image=self.owned.reserve('image',self.owner+'-'+variant);image['name']=tag;archive=self.private/(variant+'.docker.tar');oci=self.private/(variant+'.oci.tar');self.budget.start_image(kind);self.phase('build_'+variant);progress=core.BuildProgress(self.budget.clock);self.cli.progress=progress
  try:self.cli(['buildx','build','--progress=plain','--builder',builder,'--platform','linux/amd64','--no-cache-filter','rust-reader','--build-context','pf_witness_tools='+str(tools),'-f',str(recipe),'--target','pf_provider_witness','--tag',tag,'--label',core.LABEL+'='+self.owner,'--provenance=false','--output','type=docker,compression=uncompressed,force-compression=true,dest='+str(archive),'--output','type=oci,dest='+str(oci),str(root)],720)
  finally:self.cli.progress=None;self.report.setdefault('build_progress',{})[variant]=progress.receipt();self.persist()
  self.phase('verify_'+variant);self.budget.verify_archive(archive);self.budget.verify_archive(oci);proof=core.oci_verify(oci);check(proof['labels'].get(core.LABEL)==self.owner,'PROVIDER_IMAGE_OWNER');config=core.docker_archive_verify(archive,proof['config'],proof['diff_ids']);compiler=[x for x in progress.receipt()['steps'] if x['category']=='rust-reader:run'];check(len(compiler)==1 and compiler[0]['complete'] and not compiler[0]['cache_hit'],'PROVIDER_INDEPENDENT_COMPILE_REQUIRED')
  self.phase('load_'+variant);image['load_started']=True;self.owned.save();self.cli(['load','--input',str(archive)],60);image.update(id=config,created=True);self.owned.save();check(self.owned.inspect(image)['Id']==config,'PROVIDER_LOADED_ID');row={'variant':variant,'source_ref':gate.BASE if kind=='baseline' else self.report['source']['candidate'],'recipe_sha256':gate.sha(recipe),'root_Dockerfile_sha256':gate.sha(root/'Dockerfile'),'compiler_stage_independent':True,'image':{k:proof[k] for k in ('manifest','config','all_oci_blobs_verified')},'loaded_config_verified':True,'exports':[{'format':'docker' if p==archive else 'oci','bytes':p.stat().st_size,'sha256':gate.sha(p)} for p in (archive,oci)]};self.report['rows'].append(row);self.persist()
  for p in (archive,oci):check(p.parent==self.private and p.is_file() and not p.is_symlink(),'PROVIDER_EXPORT_SCOPE');p.unlink()
  self.budget.finish_image();self.phase('inspect_'+variant);container=self.owned.create('container',self.owner+'-inspect-'+variant,['run','-d','--pull=never','--platform','linux/amd64','--name',self.owner+'-inspect-'+variant,'--label',core.LABEL+'='+self.owner,'--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user','65532:65532','--cpus','1','--memory','256m',config]);value=self.owned.inspect(container);check(value['Image']==config,'PROVIDER_CONTAINER_CONFIG');exitcode=self.cli(['wait',container['name']],15);raw=self.cli(['logs',container['name']],5);check(len(raw.encode())<=65536,'PROVIDER_INSPECTOR_SIZE')
  try:w=json.loads(raw)
  except (ValueError,TypeError):raise core.ProbeError('PROVIDER_INSPECTOR_JSON') from None
  if type(w) is dict and w.get('binary') is not None:
   app.validate_provider_evidence(w['binary']);row['binary_before_validation']=w['binary'];self.persist()
  validate_witness(w);row['witness']=w;row['container_config_verified']=True;row['container_exited_zero']=exitcode=='0';self.persist();check(exitcode=='0','PROVIDER_INSPECTOR_EXIT')
  # Early release is owner/ID checked; the ledger keeps removed records for final audit.
  self.owned.inspect(container);self.cli(['rm',container['name']],15);container['removed']=True;self.owned.save();self.owned.inspect(image);self.cli(['image','rm',image['name']],30);image['removed']=True;self.owned.save()

def work(base,candidate,out):
 validate_context(base,candidate,out);start=Path(out)/'setup-start.monotonic';check(start.is_file() and not start.is_symlink() and 0<=time.monotonic()-float(start.read_text())<=180,'PROVIDER_SETUP_BUDGET');a=ProviderOnly(base,candidate,out);core.put(Path(out)/'smoke-owner.private.json',{'owner':a.owner,'source':a.report['source']})
 try:return a.execute()
 except BaseException as e:
  code=str(e) if isinstance(e,core.ProbeError) and re.fullmatch('[A-Z0-9_:]+',str(e)) else 'PROVIDER_UNEXPECTED_FAILURE';a.report['status']='STOP';a.report.setdefault('first_failure',{'phase':a.report.get('active_phase'),'reason':code})
  if hasattr(a,'budget'):a.budget.finish_active()
  a.persist();raise core.ProbeError(code) from None

def finalize(out,base,candidate):
 out=Path(out);core.validate_output(out);result={'schema':1,'scope':'PROVIDER_ONLY_ORIGINAL_VS_EPOCH0','status':'STOP','release_authorized':False};error=None
 try:
  validate_context(base,candidate,out)
  p=out/'provider-work.public.json';check(p.is_file() and not p.is_symlink() and p.stat().st_size<=1024**2,'PROVIDER_WORK_RECEIPT');v=gate.load(p);result=v;check(v.get('schema')==1 and v.get('scope')=='PROVIDER_ONLY_ORIGINAL_VS_EPOCH0' and v.get('application_pg_browser_started') is False and v.get('production_recipe_changed') is False and v.get('release_authorized') is False,'PROVIDER_SCOPE_PROOF');src=v['source'];check(src.get('base')==gate.BASE and src.get('candidate')==os.environ.get('GITHUB_SHA') and all(src.get(k) is True for k in ('code63_verified','provider27_unchanged','baseline_root_verified')) and src.get('candidate_root_sha256')==gate.load(gate.ROOT/'gate/adapter-contract.json')['production_root_sha256'],'PROVIDER_SOURCE_PROOF');clean=gate.load(out/'cleanup.json');result['cleanup']=clean;check(not (out/'private').exists() and clean.get('remaining_owned_resources')==0 and clean.get('private_inputs_removed') is True and not clean.get('errors'),'PROVIDER_CLEANUP_PROOF');check(v.get('status')=='WORK_COMPLETE_CLEANUP_PENDING','PROVIDER_WORK_INCOMPLETE');b=v['budget'];check(b.get('active_limit_seconds')==3300 and b.get('build_command_cap_seconds')==720 and b.get('max_builds')==4,'PROVIDER_BUDGET_CONFIGURATION');check(type(b['active_elapsed_ms']) in (int,float) and math.isfinite(b['active_elapsed_ms']) and 0<=b['active_elapsed_ms']<=3300000 and b['initial_free_bytes']>=64*1024**3 and b['minimum_free_bytes']>=16*1024**3 and b['maximum_observed_growth_bytes']<=48*1024**3,'PROVIDER_BUDGET_PROOF');check([r['variant'] for r in v['rows']]==list(VARIANTS),'PROVIDER_VARIANT_MATRIX')
  for row in v['rows']:
   kind='baseline' if row['variant'].endswith('baseline') else 'candidate';root=Path(base) if kind=='baseline' else Path(candidate);want_recipe=hashlib.sha256(evidence_recipe((root/'Dockerfile').read_text(),gate.load(gate.ROOT/'gate/materials.json'),row['variant'].startswith('epoch-')).encode()).hexdigest();check(row.get('recipe_sha256')==want_recipe,'PROVIDER_ROW_RECIPE_HASH');check(row.get('source_ref')==(gate.BASE if kind=='baseline' else src['candidate']),'PROVIDER_ROW_SOURCE');check(re.fullmatch('[0-9a-f]{64}',row.get('recipe_sha256','')) is not None and row.get('root_Dockerfile_sha256')==(gate.load(gate.ROOT/'gate/protected28.json')['Dockerfile'] if kind=='baseline' else src['candidate_root_sha256']),'PROVIDER_ROW_RECIPE');check(all(row.get(k) is True for k in ('compiler_stage_independent','loaded_config_verified','container_config_verified','container_exited_zero')) and row['image'].get('all_oci_blobs_verified') is True and re.fullmatch('sha256:[0-9a-f]{64}',row['image']['config']) is not None and re.fullmatch('sha256:[0-9a-f]{64}',row['image']['manifest']) is not None,'PROVIDER_IMAGE_CUSTODY');check([x['format'] for x in row['exports']]==['docker','oci'] and all(type(x['bytes']) is int and 0<x['bytes']<=4*1024**3 and re.fullmatch('[0-9a-f]{64}',x['sha256']) is not None for x in row['exports']),'PROVIDER_EXPORT_PROOF')
  result['comparison']=compare(v['rows']);check(result['comparison']['controlled_equality_guard']['passed'],'PROVIDER_CONTROL_BINARY_CHANGED');result['status']='PASS_PROVIDER_DIAGNOSTIC_ONLY'
 except (core.ProbeError,OSError,ValueError,KeyError,TypeError) as e:
  error=e;result['status']='STOP'
  early=out/'provider-preflight.public.json'
  if not result.get('first_failure') and early.is_file() and not early.is_symlink() and early.stat().st_size<=4096:
   ev=gate.load(early)
   if ev.get('status')=='STOP' and type(ev.get('reason')) is str and re.fullmatch('[A-Z0-9_]{1,100}',ev['reason']):result['first_failure']={'phase':'preflight','reason':ev['reason']}
  result.setdefault('first_failure',{'phase':'finalize','reason':str(e) if isinstance(e,core.ProbeError) else 'PROVIDER_FINALIZE_UNAVAILABLE'})
  try:
   q=out/'cleanup.json'
   if q.is_file() and not q.is_symlink() and q.stat().st_size<=65536:result['cleanup']=gate.load(q)
  except (OSError,ValueError,TypeError):pass
 result['release_authorized']=False;result['release_status']='HOLD_REAL_ROLLBACK_TENANT142_FINGERPRINT_AND_OFFICIAL_GATES';core.put(out/'provider-summary.public.json',result)
 if error:raise core.ProbeError('PROVIDER_DIAGNOSTIC_NOT_PROVEN') from None
 return result

def main():
 p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--preflight',action='store_true');g.add_argument('--work',action='store_true');g.add_argument('--cleanup',action='store_true');g.add_argument('--finalize',action='store_true');p.add_argument('--base',required=True);p.add_argument('--candidate',required=True);p.add_argument('--out',required=True);a=p.parse_args()
 if a.preflight:
  core.validate_output(a.out)
  try:validate_context(a.base,a.candidate,a.out)
  except core.ProbeError as e:
   reason=str(e) if re.fullmatch('[A-Z0-9_]{1,100}',str(e)) else 'PROVIDER_PREFLIGHT_NOT_PROVEN';core.put(Path(a.out)/'provider-preflight.public.json',{'status':'STOP','reason':reason});raise
  core.put(Path(a.out)/'provider-preflight.public.json',{'status':'PASS','source':os.environ.get('GITHUB_SHA')})
 elif a.work:work(a.base,a.candidate,a.out)
 elif a.cleanup:core.smoke_cleanup(a.out)
 else:finalize(a.out,a.base,a.candidate)
if __name__=='__main__':
 try:main()
 except core.ProbeError as e:print(str(e));raise SystemExit(2)
