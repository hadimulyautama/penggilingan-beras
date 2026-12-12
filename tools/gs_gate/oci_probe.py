"""Owned OCI/image probe adapter. No deploy, remote Docker, or production input."""
from pathlib import Path, PurePosixPath
import argparse, hashlib, io, json, math, os, re, secrets, shutil, statistics
import subprocess, sys, tarfile, time
import gate
LABEL='hmugate.owner'
class ProbeError(RuntimeError): pass
def check(ok,code):
    if not ok: raise ProbeError(code)
def digest(b):return 'sha256:'+hashlib.sha256(b).hexdigest()
def put(path,value):
    path=Path(path);tmp=path.with_name(path.name+'.tmp');tmp.write_text(json.dumps(value,indent=2)+'\n');tmp.chmod(0o600);tmp.replace(path)
def safe_member(name):
    p=PurePosixPath(name)
    check(name and not p.is_absolute() and '..' not in p.parts and '\\' not in name and str(p)==name.rstrip('/'),'UNSAFE_ARCHIVE_PATH')
def archive_members(t):
    found={};total=0
    for m in t:
        safe_member(m.name);check(m.name not in found,'DUPLICATE_ARCHIVE_MEMBER');check(m.isdir() or m.isfile(),'ARCHIVE_LINK_OR_SPECIAL')
        total+=m.size;check(total<=8*1024**3,'ARCHIVE_TOO_LARGE');found[m.name]=m
    return found
def read_member(t,m,limit=8*1024**2):
    check(m.isfile() and m.size<=limit,'OVERSIZE_JSON');return t.extractfile(m).read()
def hash_member(t,m):
    h=hashlib.sha256();size=0
    with t.extractfile(m) as f:
        while True:
            b=f.read(1024**2)
            if not b:break
            h.update(b);size+=len(b)
    check(size==m.size,'TRUNCATED_ARCHIVE');return 'sha256:'+h.hexdigest()
def oci_verify(path):
    with tarfile.open(path,'r:*') as t:
        ms=archive_members(t);check('index.json' in ms and 'oci-layout' in ms,'OCI_LAYOUT_MISSING')
        check(json.loads(read_member(t,ms['oci-layout']))['imageLayoutVersion']=='1.0.0','OCI_LAYOUT_VERSION')
        hashes={}
        for name,m in ms.items():
            if name.startswith('blobs/'):
                check(re.fullmatch(r'blobs/sha256/[0-9a-f]{64}',name) is not None or m.isdir(),'OCI_BLOB_PATH')
                if m.isfile():
                    h=hash_member(t,m);check(h=='sha256:'+name.rsplit('/',1)[1],'OCI_BLOB_HASH');hashes[h]=m
            else:check(name in ('index.json','oci-layout') or m.isdir(),'UNEXPECTED_OCI_FILE')
        def obj(d):
            check(d.get('digest') in hashes,'OCI_REFERENCE_MISSING');m=hashes[d['digest']];check(d.get('size')==m.size,'OCI_DESCRIPTOR_SIZE');return json.loads(read_member(t,m))
        index=json.loads(read_member(t,ms['index.json']));descs=index.get('manifests',[])
        check(len(descs)==1,'OCI_SINGLE_PLATFORM_REQUIRED');desc=descs[0];v=obj(desc)
        if 'manifests' in v:
            ds=[d for d in v['manifests'] if d.get('platform',{}).get('os')=='linux' and d.get('platform',{}).get('architecture')=='amd64'];check(len(ds)==1,'OCI_AMD64_REQUIRED');desc=ds[0];v=obj(desc)
        cfg=obj(v['config']);check(cfg.get('os')=='linux' and cfg.get('architecture')=='amd64','OCI_CONFIG_PLATFORM')
        for layer in v['layers']:check(layer['digest'] in hashes and hashes[layer['digest']].size==layer['size'],'OCI_LAYER_MISSING')
        check(len(v['layers'])==len(cfg['rootfs']['diff_ids']),'OCI_LAYER_COUNT')
        return {'manifest':desc['digest'],'config':v['config']['digest'],'diff_ids':cfg['rootfs']['diff_ids'],'all_oci_blobs_verified':True,'labels':cfg.get('config',{}).get('Labels',{}) or {}}
def docker_archive_verify(path,expected_config=None,expected_diffs=None):
    with tarfile.open(path,'r:*') as t:
        ms=archive_members(t);check(all(m.isdir() or n in ('manifest.json','repositories','index.json','oci-layout') or re.fullmatch(r'(?:blobs/sha256/[0-9a-f]{64}|[0-9a-f]{64}\.json|[0-9a-f]{64}/(?:VERSION|json|layer.tar))',n) for n,m in ms.items()),'UNEXPECTED_DOCKER_ARCHIVE_FILE');check('manifest.json' in ms,'DOCKER_MANIFEST_MISSING');records=json.loads(read_member(t,ms['manifest.json']));check(len(records)==1,'DOCKER_ONE_IMAGE_REQUIRED');r=records[0]
        check(r['Config'] in ms,'DOCKER_CONFIG_MISSING');cfgbytes=read_member(t,ms[r['Config']]);h=digest(cfgbytes);cfg=json.loads(cfgbytes)
        if expected_config:check(h==expected_config,'EXPORT_CONFIG_MISMATCH')
        diffs=cfg['rootfs']['diff_ids'];check(len(diffs)==len(r['Layers']),'DOCKER_LAYER_COUNT')
        if expected_diffs is not None:check(diffs==expected_diffs,'EXPORT_DIFF_IDS_MISMATCH')
        for layer,wanted in zip(r['Layers'],diffs):check(layer in ms and hash_member(t,ms[layer])==wanted,'DOCKER_LAYER_HASH')
        return h
class CLI:
    def __init__(self,config=None):
        self.config=Path(config) if config else None
        if self.config:
            check(not self.config.is_symlink(),'DOCKER_CONFIG_SYMLINK');self.config.mkdir(mode=0o700,exist_ok=True)
    def __call__(self,args,timeout=30):
        try:r=subprocess.run(['docker',*args],capture_output=True,text=True,timeout=timeout,env={**{k:v for k,v in os.environ.items() if k in ('PATH','HOME','LANG','LC_ALL')},**({'DOCKER_CONFIG':str(self.config)} if self.config else {})})
        except subprocess.TimeoutExpired:raise ProbeError('DOCKER_COMMAND_TIMEOUT') from None
        except OSError:raise ProbeError('DOCKER_CLI_UNAVAILABLE') from None
        if r.returncode:raise ProbeError('DOCKER_COMMAND_FAILED')
        return r.stdout.strip()
class Owned:
    def __init__(self,private,owner,cli):
        self.private=Path(private);self.owner=owner;self.cli=cli;self.path=self.private/'owned-resources.private.json'
        check(not self.path.is_symlink(),'STATE_PATH_SYMLINK')
        if self.path.exists():
            self.data=json.loads(self.path.read_text());check(self.data['owner']==owner,'STATE_OWNER_MISMATCH')
        else:self.data={'owner':owner,'resources':[]};self.save()
    def save(self):put(self.path,self.data)
    def reserve(self,kind,name):
        check(re.fullmatch(r'gs-[0-9a-f]{16}-(?:[a-z0-9-]+)',name) is not None,'UNSAFE_RESOURCE_NAME')
        rec={'kind':kind,'name':name,'id':None,'created':False};self.data['resources'].append(rec);self.save();return rec
    def create(self,kind,name,args):
        rec=self.reserve(kind,name)
        # Never acquire/replace an already-existing resource, even if a label matches.
        try:self.cli(['inspect','--type',kind,name]);raise ProbeError('RESOURCE_ALREADY_EXISTS')
        except ProbeError as e:
            if str(e)!='DOCKER_COMMAND_FAILED':raise
        rec['attempted']=True;self.save();out=self.cli(args,timeout=90);rec.update(id=out.splitlines()[-1] if out else None,created=True);self.save();return rec
    def validate_record(self,rec):
        check(rec.get('kind') in ('container','network','image','builder'),'RESOURCE_KIND_ALLOWLIST')
        check(type(rec.get('created')) is bool and type(rec.get('name')) is str,'RESOURCE_RECORD_TYPES')
        suffix=rec['name'].removeprefix(self.owner+'-')
        check(rec['name'].startswith(self.owner+'-') and re.fullmatch('[a-z0-9-]+(?::local)?',suffix),'RESOURCE_NAME_OWNER_PREFIX')
        if rec['kind']=='builder':check(rec['name']==self.owner+'-builder','BUILDER_OWNER_NAME')
        if rec.get('id'):check(bool(re.fullmatch('(?:sha256:)?[0-9a-f]{64}',rec['id'])),'RESOURCE_ID_FORMAT')
    def inspect(self,rec):
        self.validate_record(rec)
        raw=self.cli(['inspect','--type',rec['kind'],rec['name']]);rows=json.loads(raw);check(len(rows)==1,'INSPECT_SINGLE_REQUIRED');v=rows[0]
        labels=(v.get('Config',{}).get('Labels',{}) if rec['kind'] in ('container','image') else v.get('Labels',{})) or {}
        check(labels.get(LABEL)==self.owner,'FOREIGN_RESOURCE_LABEL')
        if rec.get('id'):check(v.get('Id','')==rec['id'],'RESOURCE_ID_CHANGED')
        return v
    def cleanup(self):
        errors=[];removed=[]
        for rec in reversed(self.data['resources']):
            if rec.get('removed'):continue
            try:
                self.validate_record(rec)
                if rec['kind']=='builder':
                    check(rec.get('created') is True,'UNCERTAIN_BUILDER_CREATION')
                    self.cli(['buildx','rm',rec['name']],90)
                else:
                    try:v=self.inspect(rec)
                    except ProbeError as e:
                        if str(e)=='DOCKER_COMMAND_FAILED':
                            check(not (rec.get('attempted') and not rec.get('created')) and not (rec.get('load_started') and not rec.get('created')),'UNCERTAIN_RESOURCE_CREATION');rec['removed']=True;self.save();continue
                        raise
                    if rec['kind']=='container':self.cli(['rm','-f',rec['name']],45)
                    elif rec['kind']=='network':self.cli(['network','rm',rec['name']])
                    elif rec['kind']=='image':self.cli(['image','rm',rec['name']],45)
                    else:raise ProbeError('UNKNOWN_RESOURCE_KIND')
                rec['removed']=True;removed.append({'kind':rec['kind'],'name':rec['name']});self.save()
            except (ProbeError,ValueError,KeyError):errors.append('CLEANUP_RESOURCE_NOT_PROVEN:'+ (rec['kind'] if rec.get('kind') in ('container','image','network','builder') else 'unknown'))
        # Inventory is limited to our unpredictable owner label, never broad prune.
        try:
            for kind,cmd in [('container',['ps','-aq']),('network',['network','ls','-q']),('image',['images','-q'])]:
                ids=self.cli([*cmd,'--filter','label='+LABEL+'='+self.owner])
                if ids:errors.append('OWNED_'+kind.upper()+'_REMAINS')
        except ProbeError:errors.append('CLEANUP_INVENTORY_UNAVAILABLE')
        return {'owned_resource_ids_only':True,'removed':removed,'remaining_owned_resources':0 if not errors else None,'errors':errors}
def stats(values):
    check(values and all(type(v) in (int,float) and math.isfinite(v) and v>=0 for v in values),'INVALID_TIMING')
    n=len(values);return {'n':n,'p50_ms':statistics.median(values),'p95_ms':sorted(values)[math.ceil(.95*n)-1] if n>=20 else None,'p95_method':'nearest-rank; suppressed below20','target_evaluable':n>=120,'samples_ms':values}
def require_pg_target(value):
    check(type(value) is str and re.match(r'^18\.6(?:\s|$)',value) is not None,'WRONG_TARGET_PG_BEFORE_SEED')
def assert_runtime(ident,mode,event_sha,manifest,provider):
    check(ident['komit']==(gate.BASE if mode=='baseline' else event_sha),'RUNTIME_KOMIT_MISMATCH')
    for name,h in provider.items():
        if name.startswith('app/'):check(ident['hashes'].get(name)==h,'RUNTIME_PROVIDER_CHANGED')
    if mode!='baseline':
        for name,h in manifest['code'].items():
            if name.startswith('app/') or name==gate.BUNDLE or name.endswith('/THIRD-PARTY-LICENSES.txt'):check(ident['hashes'].get(name)==h,'RUNTIME_ASSET_OR_SOURCE_HASH')
def qa_recipe(candidate_text):
    check(gate.sha(gate.ROOT/'Dockerfile')==gate.load(gate.ROOT/'gate/adapter-contract.json')['production_root_sha256'],'QA_PRODUCTION_ROOT_HASH')
    check(candidate_text==(gate.ROOT/'Dockerfile').read_text(),'QA_ROOT_BYTES_CHANGED')
    # Only QA gets the canonical test tools; candidate release image uses root bytes alone.
    return candidate_text+'''
FROM pf_giling_sosoh AS pf_gate_qa
COPY --from=pf_baseline_source tests /app/tests
COPY --from=pf_baseline_source requirements-dev.txt /app/requirements-dev.txt
RUN PIP_INDEX_URL=https://pypi.org/simple python -m pip install --no-cache-dir -r /app/requirements-dev.txt
COPY tools/gs_gate/fixture_seed.py /app/tests/pg/test_gs_gate_fixture.py
COPY tools/gs_gate/qa_probe.py /app/tools/gs_gate/qa_probe.py
ENV PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT []
CMD ["python", "-B", "/app/tools/gs_gate/qa_probe.py"]
'''

def binary_receipt(value,mode):
    expected={'padiflow-pelanggan-reader'}|({'padiflow-riwayat-navigasi'} if mode!='baseline' else set())
    check(set(value)==expected,'RUNTIME_BINARY_SET')
    for record in value.values():
        check(type(record) is dict and record.get('executable') is True and type(record.get('sha256')) is str and re.fullmatch('[0-9a-f]{64}',record.get('sha256','')) is not None,'RUNTIME_BINARY_INVALID')
    return {name:record['sha256'] for name,record in value.items()}

# Private full-image test budget; no product runtime or acceptance-rule changes.
class FullImageBudget:
    GIB=1024**3
    INITIAL_FREE=64*GIB
    MIN_FREE=16*GIB
    MAX_TOTAL_GROWTH=48*GIB
    MIN_IMAGE_START_FREE=40*GIB
    MAX_IMAGE_GROWTH=24*GIB
    ARCHIVE_CAP=4*GIB
    ACTIVE_SECONDS=1800
    def __init__(self,path,free_fn=None,clock=None):
        self.path=Path(path);self.free_fn=free_fn or (lambda:shutil.disk_usage(self.path).free);self.clock=clock or time.monotonic
        self.started=self.clock();self.initial_free=self.free_fn();check(self.initial_free>=self.INITIAL_FREE,'FULL_DISK_INITIAL_RESERVE')
        self.events=[];self.current=None;self.image_free=None;self.active_finished=None;self.min_free=self.initial_free;self.max_growth=0
    def update(self):
        now=self.clock();free=self.free_fn();self.min_free=min(self.min_free,free);self.max_growth=max(self.max_growth,self.initial_free-free)
        if self.current:self.current.update(elapsed_ms=(now-self.current['started_at_monotonic'])*1000,free_bytes=free)
        return now,free
    def check(self):
        now,free=self.update();check(now-self.started<=self.ACTIVE_SECONDS,'FULL_ACTIVE_TIME_BUDGET')
        check(free>=self.MIN_FREE,'FULL_DISK_RESERVE');check(self.initial_free-free<=self.MAX_TOTAL_GROWTH,'FULL_TOTAL_DISK_BUDGET')
        if self.image_free is not None:check(self.image_free-free<=self.MAX_IMAGE_GROWTH,'FULL_IMAGE_DISK_BUDGET')
    def phase(self,name):
        check(bool(re.fullmatch('[a-z0-9_-]{1,80}',name)),'FULL_PHASE_ENUM');self.update();check(len(self.events)<128,'FULL_TIMELINE_LIMIT')
        row={'phase':name,'started_at_monotonic':self.clock(),'offset_ms':(self.clock()-self.started)*1000,'elapsed_ms':0,'free_bytes':self.free_fn(),'engine_commands':0};self.events.append(row);self.current=row
    def start_image(self,kind):
        check(kind in ('baseline','candidate','qa'),'FULL_IMAGE_KIND');self.check();self.image_free=self.free_fn();check(self.image_free>=self.MIN_IMAGE_START_FREE,'FULL_IMAGE_START_RESERVE');self.phase('build_export_'+kind)
    def verify_archive(self,path):
        check(path.is_file() and not path.is_symlink() and path.stat().st_size<=self.ARCHIVE_CAP,'FULL_ARCHIVE_CAP');self.check()
    def finish_image(self):self.update();self.image_free=None
    def finish_active(self):
        if self.active_finished is None:self.active_finished=self.clock()
    def receipt(self):
        check(not getattr(self,'evidence_unavailable',False),'FULL_BUDGET_EVIDENCE_UNAVAILABLE');self.update()
        return {'initial_free_bytes':self.initial_free,'minimum_free_bytes':self.min_free,'maximum_observed_growth_bytes':self.max_growth,'active_elapsed_ms':((self.active_finished if self.active_finished is not None else self.clock())-self.started)*1000,'cleanup_elapsed_ms':(self.clock()-self.active_finished)*1000 if self.active_finished is not None else 0,'total_elapsed_ms':(self.clock()-self.started)*1000,'initial_required_bytes':self.INITIAL_FREE,'minimum_required_bytes':self.MIN_FREE,'growth_cap_bytes':self.MAX_TOTAL_GROWTH,'per_image_growth_cap_bytes':self.MAX_IMAGE_GROWTH,'per_archive_cap_bytes':self.ARCHIVE_CAP,'watchdog_poll_seconds':1,'filesystem_hard_quota':False}
    def timeline(self):return [{k:v for k,v in row.items() if k!='started_at_monotonic'} for row in self.events]

class BudgetCLI:
    def __init__(self,base,budget):self.base=base;self.budget=budget;self.config=base.config
    def __call__(self,args,timeout=30):
        import signal
        self.budget.check();started=self.budget.clock()
        env={k:v for k,v in os.environ.items() if k in ('PATH','HOME','LANG','LC_ALL')}
        if self.config:env['DOCKER_CONFIG']=str(self.config)
        try:p=subprocess.Popen(['docker',*args],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=env,start_new_session=True)
        except OSError:raise ProbeError('DOCKER_CLI_UNAVAILABLE') from None
        try:
            while True:
                self.budget.check();check(self.budget.clock()-started<=timeout,'DOCKER_COMMAND_TIMEOUT')
                try:out,_=p.communicate(timeout=1);break
                except subprocess.TimeoutExpired:continue
            check(p.returncode==0,'DOCKER_COMMAND_FAILED');self.budget.check();return out.strip()
        except BaseException:
            if p.poll() is None:
                try:os.killpg(p.pid,signal.SIGTERM)
                except ProcessLookupError:pass
                try:p.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    try:os.killpg(p.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                    p.communicate(timeout=5)
            raise
        finally:
            if self.budget.current:self.budget.current['engine_commands']+=1
            try:self.budget.update()
            except OSError:self.budget.evidence_unavailable=True


class Adapter:
    def __init__(self,base,candidate,out,cli=None):
        self.base=Path(base).resolve();self.candidate=Path(candidate).resolve();self.out=Path(out).resolve();self.cli=cli
        self.owner='gs-'+secrets.token_hex(8);self.private=self.out/'private';self.private.mkdir(mode=0o700,exist_ok=False);(self.private/'OWNER').write_text(self.owner)
        self.cli=cli or CLI(self.private/'docker-config');self.owned=Owned(self.private,self.owner,self.cli);self.pins=gate.load(gate.ROOT/'gate/materials.json');self.profile=gate.load(gate.ROOT/'gate/read-profile.json');self.manifest=gate.load(gate.ROOT/'gate/overlay63.json');self.provider=gate.load(gate.ROOT/'gate/protected28.json');self.images={};self.report={'source':{'base':gate.BASE,'candidate':os.environ.get('GITHUB_SHA'),'code63_verified':True,'provider27_unchanged':True,'baseline_root_verified':True,'candidate_root_sha256':gate.sha(self.candidate/'Dockerfile')},'images':{},'runs':[],'release_status':'HOLD_RUNTIME_OR_PERFORMANCE_UNPROVEN'}
    def envfile(self,name,data):
        check(all(re.fullmatch('[A-Z][A-Z0-9_]*',k) and '\n' not in str(v) and '\r' not in str(v) for k,v in data.items()),'UNSAFE_ENV_FILE')
        p=self.private/(name+'.env');p.write_text('\n'.join(k+'='+str(v) for k,v in data.items())+'\n');p.chmod(0o600);return p
    def preconditions(self):
        check(not os.environ.get('DOCKER_HOST') and not os.environ.get('DOCKER_CONTEXT'),'REMOTE_DOCKER_NOT_ALLOWED')
        check(self.cli(['context','show'])=='default','NONDEFAULT_DOCKER_CONTEXT')
        check(self.cli(['info','--format','{{.OSType}}'])=='linux','LINUX_DOCKER_REQUIRED')
        version=self.cli(['buildx','version']);m=re.search(r'v?(\d+)\.(\d+)\.',version);check(m and tuple(map(int,m.groups()))>=(0,13),'BUILDX_VERSION_OR_EXPORT_SUPPORT')
        check(shutil.disk_usage(self.private).free>=12*1024**3,'INSUFFICIENT_OWNED_DISK_BUDGET')
        check(self.profile['shapes']==[{'name':'small','processes_per_kind':2,'jeda_per_process':22},{'name':'medium','processes_per_kind':8,'jeda_per_process':250}],'UNAPPROVED_WORKLOAD_EXPANSION')
    def build(self):
        self.budget=FullImageBudget(self.out);self.cli=BudgetCLI(self.cli,self.budget);self.phase('engine_preconditions');self.preconditions();self.phase('prepare_builder');builder=self.owner+'-builder';r=self.owned.reserve('builder',builder)
        try:self.cli(['buildx','inspect',builder]);raise ProbeError('BUILDER_ALREADY_EXISTS')
        except ProbeError as e:
            if str(e)!='DOCKER_COMMAND_FAILED':raise
        self.cli(['buildx','create','--name',builder,'--driver','docker-container','--driver-opt','image='+self.pins['materials']['buildkit']],90);r['created']=True;self.owned.save()
        source=(self.candidate/'Dockerfile').read_text()
        text=gate.recipe((self.base/'Dockerfile').read_text(),source,self.pins,self.manifest)
        recipes={'baseline':gate.baseline_recipe((self.base/'Dockerfile').read_text(),self.pins),'candidate':text,'qa':qa_recipe(text)}
        self.report['recipe_sha256']=gate.sha(self.candidate/'Dockerfile');self.report['recipe_hashes']={}
        for kind,target in [('baseline','pf_native_runtime'),('candidate','pf_giling_sosoh'),('qa','pf_gate_qa')]:
            recipe=self.private/(kind+'.Dockerfile');recipe.write_text(recipes[kind]);self.report['recipe_hashes'][kind]=gate.sha(recipe)
            if kind=='candidate':check(recipe.read_bytes()==(self.candidate/'Dockerfile').read_bytes(),'CANDIDATE_ROOT_NOT_IDENTICAL')
            tag=self.owner+'-'+kind+':local';imgrec=self.owned.reserve('image',self.owner+'-'+kind);imgrec['name']=tag
            self.budget.start_image(kind);self.report['active_phase']='build_export_'+kind
            archive=self.private/(kind+'.docker.tar');outputs=['--output','type=docker,compression=uncompressed,force-compression=true,dest='+str(archive)]
            if kind!='qa':outputs+=['--output','type=oci,dest='+str(self.private/(kind+'.oci.tar'))]
            commit=gate.BASE if kind=='baseline' else self.report['source']['candidate']
            context=self.base if kind=='baseline' else self.candidate
            args=['buildx','build','--builder',builder,'--platform','linux/amd64','-f',str(recipe),'--target',target,'--tag',tag,'--label',LABEL+'='+self.owner,'--build-arg','RAILWAY_GIT_COMMIT_SHA='+commit,'--provenance=false']
            if kind=='qa':args+=['--build-context','pf_baseline_source='+str(self.base)]
            self.cli([*args,*outputs,str(context)],{'baseline':720,'candidate':600,'qa':360}[kind])
            self.phase('verify_exports_'+kind);self.budget.verify_archive(archive)
            if kind!='qa':self.budget.verify_archive(self.private/(kind+'.oci.tar'))
            evidence=oci_verify(self.private/(kind+'.oci.tar')) if kind!='qa' else None
            config=docker_archive_verify(archive,evidence['config'] if evidence else None,evidence['diff_ids'] if evidence else None)
            self.phase('load_config_'+kind)
            imgrec['load_started']=True;self.owned.save();self.cli(['load','--input',str(archive)],120);imgrec.update(id=config,created=True);self.owned.save();loaded=self.owned.inspect(imgrec);check(loaded['Id']==config,'LOADED_IMAGE_CONFIG_MISMATCH');self.images[kind]=tag
            if evidence:evidence.update(loaded_container_config_matches=True);self.report['images'][kind]=evidence
            files=[archive]+([self.private/(kind+'.oci.tar')] if kind!='qa' else [])
            self.report.setdefault('build_stages',[]).append({'kind':kind,'config':config,'loaded_config_verified':True,'exports':[{'format':'docker' if p==archive else 'oci','sha256':gate.sha(p),'bytes':p.stat().st_size} for p in files]})
            self.phase('release_exports_'+kind)
            for p in files:
                check(p.parent==self.private and p.is_file() and not p.is_symlink(),'FULL_EXPORT_CLEANUP_SCOPE');p.unlink()
            self.budget.finish_image()
        self.phase('release_builder');self.cli(['buildx','rm',builder],90);r['removed']=True;self.owned.save();self.report['builder_released_before_runtime']=True
    def phase(self,name):
        self.report['active_phase']=name
        if hasattr(self,'budget'):self.budget.phase(name)
    def run_container(self,suffix,image,env,command=None,namespace=None):
        name=self.owner+'-'+suffix;ep=self.envfile(suffix,env);args=['run','-d','--name',name,'--label',LABEL+'='+self.owner,'--network',namespace or self.network,'--cpus','2','--memory','1g','--env-file',str(ep)]
        if command:args+=['--user',str(os.getuid())+':'+str(os.getgid()),'--mount','type=bind,src='+str(self.private)+',dst=/proof','--entrypoint','python']
        rec=self.owned.create('container',name,[*args,image,*(command or [])]);return rec
    def qa(self,action,cfg=None,origin=None,off=False,fallback=False,timeout=150):
        cfg=cfg or self.cfg;env=dict(self.qa_env);env['GS_CFG']='/proof/'+cfg.name
        if origin:env['GS_ORIGIN']=origin
        env['GS_RUNTIME_KIND']=getattr(self,'qa_mode','candidate');env['GS_EXPECT_OFF']='1' if off else '0';env['GS_EXPECT_FALLBACK']='1' if fallback else '0';env['GS_RESULT']='/proof/result.json'
        if action=='seed':cmd=['-B','-m','pytest','-p','no:cacheprovider','-o','addopts=','-q','-x','tests/pg/test_gs_gate_fixture.py']
        else:cmd=['-B','/app/tools/gs_gate/qa_probe.py',action]
        rec=self.run_container('qa-'+secrets.token_hex(3),self.images['qa'],env,cmd,'container:'+self.pg['name'])
        code=self.cli(['wait',rec['name']],timeout);check(code=='0','QA_FIXTURE_OR_PROBE_FAILED')
        if action!='seed':return gate.load(self.private/'result.json')
    def stop_app(self,rec):
        self.owned.inspect(rec);self.cli(['stop','-t','30',rec['name']],40);v=self.owned.inspect(rec);check(not v['State']['Running'] and v['State']['ExitCode']==0,'UNCLEAN_APP_SHUTDOWN')
    def identity(self,app,mode,enabled):
        paths={n for n in self.provider if n.startswith('app/')}
        if mode!='baseline':paths.update(n for n in self.manifest['code'] if n.startswith('app/') or n==gate.BUNDLE or n.endswith('/THIRD-PARTY-LICENSES.txt'))
        code='import pathlib,hashlib,json;root=pathlib.Path("/app");paths='+repr(sorted(paths))+';print(json.dumps({"komit":(root/"KOMIT").read_text(),"hashes":{n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in paths}}))'
        ident=json.loads(self.cli(['exec',app['name'],'python','-c',code]));assert_runtime(ident,mode,self.report['source']['candidate'],self.manifest,self.provider)
        names=['padiflow-pelanggan-reader']+(['padiflow-riwayat-navigasi'] if mode!='baseline' else [])
        flags=self.profile['flags'];wanted='1' if enabled else '0'
        probe='from pathlib import Path;import hashlib,json,os;root=Path("/app/bin");names='+repr(names)+';flags='+repr(flags)+';wanted='+repr(wanted)+';print(json.dumps({"binaries":{n:{"sha256":hashlib.sha256((root/n).read_bytes()).hexdigest(),"executable":os.access(root/n,os.X_OK)} for n in names},"flag_match":{n:os.environ.get(n,"0")==wanted for n in flags}}))'
        evidence=json.loads(self.cli(['exec',app['name'],'python','-c',probe]));values=binary_receipt(evidence['binaries'],mode)
        check(set(evidence['flag_match'])==set(flags) and all(v is True for v in evidence['flag_match'].values()),'CONTROLLED_FLAG_OVERRIDE_MISMATCH')
        self.report.setdefault('controlled_flag_status',{})[mode+('on' if enabled else 'off')]=evidence['flag_match']

        known=self.report.setdefault('runtime_binary_sha256',{})
        for prior in known.values():check(prior['padiflow-pelanggan-reader']==values['padiflow-pelanggan-reader'],'PROVIDER_BINARY_CHANGED')
        if mode in known:check(known[mode]==values,'RUNTIME_BINARY_CHANGED_BETWEEN_RUNS')
        known[mode]=values
        return {'binary_sha256':values,'flags_match':evidence['flag_match']}

    def reader_checks(self,app,on,kill=False):
        # Only exact executable basenames from owned app, no /proc env/secret output.
        code='''import pathlib,json,os,signal,urllib.request,urllib.error
rows=[]
for p in pathlib.Path('/proc').iterdir():
 if not p.name.isdigit():continue
 try:a=(p/'cmdline').read_bytes().decode().split(chr(0))
 except OSError:continue
 name=pathlib.Path(a[0]).name
 if name not in ('padiflow-pelanggan-reader','padiflow-riwayat-navigasi'):continue
 if '--port' not in a or '--host' not in a or a[a.index('--host')+1]!='127.0.0.1':raise RuntimeError('reader_scope')
 port=int(a[a.index('--port')+1]);rows.append({'pid':int(p.name),'name':name,'port':port})
for row in rows:
 try:urllib.request.urlopen('http://127.0.0.1:'+str(row['port'])+'/api/readiness',timeout=2);raise RuntimeError('unsigned_ready')
 except urllib.error.HTTPError as e:
  if e.code!=403:raise
if KILL:
 for r in rows:
  if r['name']=='padiflow-riwayat-navigasi':os.kill(r['pid'],signal.SIGTERM)
print(json.dumps({'official':sum(r['name']=='padiflow-pelanggan-reader' for r in rows),'riwayat':sum(r['name']=='padiflow-riwayat-navigasi' for r in rows),'unique_ports':len({r['port'] for r in rows})==len(rows),'unsigned_ready_denied':True}))
'''.replace('if KILL:','if '+str(bool(kill))+':')
        result=json.loads(self.cli(['exec',app['name'],'python','-c',code]));check(result['official']==4 and result['riwayat']==(4 if on else 0) and result['unique_ports'],'READER_COEXISTENCE_OR_READINESS');return result
    def resource_counters(self,app):
        code='import pathlib,json;r=pathlib.Path("/sys/fs/cgroup");v=dict(x.split() for x in (r/"cpu.stat").read_text().splitlines());print(json.dumps({"cpu_usec":int(v["usage_usec"]),"memory_peak":int((r/"memory.peak").read_text())}))'
        v=json.loads(self.cli(['exec',app['name'],'python','-c',code]));check(v['cpu_usec']>=0 and v['memory_peak']>0,'CGROUP_COUNTERS_UNAVAILABLE');return v
    def execute(self):
        self.build();self.phase('postgres_startup');net=self.owned.create('network',self.owner+'-net',['network','create','--internal','--label',LABEL+'='+self.owner,self.owner+'-net']);self.network=net['name']
        pw=secrets.token_hex(24);pgenv=self.envfile('postgres',{'POSTGRES_USER':'fixture','POSTGRES_PASSWORD':pw,'POSTGRES_DB':'postgres'})
        self.pg=self.owned.create('container',self.owner+'-pg',['run','-d','--name',self.owner+'-pg','--label',LABEL+'='+self.owner,'--network',self.network,'--cpus','1','--memory','768m','--env-file',str(pgenv),'--tmpfs','/var/lib/postgresql:rw,nosuid,nodev,size=512m',self.pins['materials']['postgres'],'-c','max_connections=48','-c','shared_buffers=64MB'])
        deadline=time.monotonic()+45
        while True:
            try:self.cli(['exec',self.pg['name'],'pg_isready','-U','fixture'],3);break
            except ProbeError:
                check(time.monotonic()<deadline,'PG_STARTUP_TIMEOUT');time.sleep(.2)
        version=self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-Atc','SHOW server_version']);require_pg_target(version);self.report['server_version']=version
        for shape in self.profile['shapes']:
            for tenant in [141,142]:
                db='uji_gs_'+self.owner[3:]+'_'+str(tenant)+'_'+shape['name'];check(re.fullmatch('uji_gs_[0-9a-f]{16}_(141|142)_(small|medium)',db),'FIXTURE_DB_ALLOWLIST')
                self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-v','ON_ERROR_STOP=1','-c','CREATE DATABASE "'+db+'"'])
                self.cfg=self.private/(str(tenant)+'-'+shape['name']+'.json');secret=secrets.token_hex(40)
                self.qa_env={'DATABASE_URL':'postgresql+asyncpg://fixture:'+pw+'@127.0.0.1:5432/'+db,'UJI_PG_URL':'postgresql+asyncpg://fixture:'+pw+'@127.0.0.1:5432/'+db,'SECRET_KEY':secret,'HMU_MONITORING_ENABLED':'0','GS_OWNER':self.owner,'GS_COMPANY':str(tenant),'GS_SHAPE':json.dumps(shape,separators=(',',':')),'GS_CFG':'/proof/'+self.cfg.name,'APP_TIMEZONE':'Asia/Jakarta' if tenant==141 else 'America/New_York','PYTHONDONTWRITEBYTECODE':'1'}
                self.phase('seed_'+str(tenant)+'_'+shape['name']);self.qa('seed');cfg=gate.load(self.cfg);check(cfg['company']==tenant and cfg['owner']==self.owner,'FIXTURE_IDENTITY')
                appenv={**cfg['env'],'DATABASE_URL':'postgresql+asyncpg://fixture:'+pw+'@'+self.pg['name']+':5432/'+db,'SECRET_KEY':secret,'WEB_CONCURRENCY':'4','PORT':'8080','HMU_PEKERJA_PORT':'8090','DB_POOL_SIZE':'2','DB_MAX_OVERFLOW':'1','HMU_MONITORING_ENABLED':'0','APP_TIMEZONE':self.qa_env['APP_TIMEZONE']}
                order=['baseline','off','on','rollback'] if tenant==141 else ['on','baseline','off','rollback']
                before=self.qa('fingerprint')
                for mode in order:
                    enabled=mode=='on';kind='baseline' if mode in ('baseline','rollback') else 'candidate';e=dict(appenv)
                    for flag in self.profile['flags']:e[flag]='1' if enabled else '0'
                    e['PADIFLOW_RUST_PELANGGAN']='1';name='app-'+str(tenant)+'-'+shape['name']+'-'+mode
                    self.phase('startup_'+str(tenant)+'_'+shape['name']+'_'+mode);self.qa_mode=kind;start=time.monotonic();app=self.run_container(name,self.images[kind],e);origin='http://'+app['name']+':8080'
                    try:
                        self.qa('health',origin=origin,off=not enabled,timeout=90);boot_ms=(time.monotonic()-start)*1000;runtime_identity=self.identity(app,kind,enabled);readers=self.reader_checks(app,enabled);resources_before=self.resource_counters(app)
                        self.phase('read_profile_'+str(tenant)+'_'+shape['name']+'_'+mode);result=self.qa('probe',origin=origin,off=not enabled);result.update(company=tenant,shape=shape['name'],mode=mode,boot_to_ready_ms=boot_ms,readers=readers,image_config=self.report['images'][kind]['config'],runtime_identity=runtime_identity)
                        resources_after=self.resource_counters(app);result['resource_counters']={'cpu_usec_delta':resources_after['cpu_usec']-resources_before['cpu_usec'],'memory_peak_cgroup_bytes':resources_after['memory_peak'],'scope':'container cgroup, includes cache; not processRSS; CPU cumulative during probe'};check(result['resource_counters']['cpu_usec_delta']>=0,'CPU_COUNTER_REGRESSION');self.report['runs'].append(result);put(self.out/'image-receipts.private.json',self.report)
                        if enabled:
                            self.phase('fallback_'+str(tenant)+'_'+shape['name']);self.reader_checks(app,True,kill=True);check(self.qa('probe',origin=origin,fallback=True).get('fallback_503') is True,'FALLBACK_RECEIPT_MISSING');result['fallback_503']=True
                    except BaseException as e:
                        code=str(e) if isinstance(e,ProbeError) and re.fullmatch('[A-Z0-9_:]+',str(e)) else type(e).__name__
                        self.report.setdefault('first_failure',{'phase':self.report.get('active_phase'),'reason':code});raise
                    finally:
                        self.phase('shutdown_'+str(tenant)+'_'+shape['name']+'_'+mode);self.stop_app(app)
                self.phase('fingerprint_drop_'+str(tenant)+'_'+shape['name']);after=self.qa('fingerprint');check(before==after,'BUSINESS_FINGERPRINT_CHANGED')
                connections=self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-Atc',"SELECT count(*) FROM pg_stat_activity WHERE datname='"+db+"'"])
                check(connections=='0','FIXTURE_CONNECTIONS_NOT_CLOSED')
                self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-v','ON_ERROR_STOP=1','-c','DROP DATABASE "'+db+'"'])
        check(len(self.report['runs'])==16,'MISSING_IMAGE_MODES')
        self.report['engineering_status']='PASS_IMAGE_FUNCTIONAL_DELTA';self.report['release_status']='HOLD_DOM_AND_PRODUCTION_REPRESENTATIVENESS_UNPROVEN';return self.report
    def cleanup(self):
        if hasattr(self,'budget'):
            try:self.budget.finish_active();self.phase('cleanup_owned')
            except (ProbeError,OSError):self.report['cleanup_timeline_unavailable']=True
        result=self.owned.cleanup()
        if not result['errors']:
            check((self.private/'OWNER').read_text()==self.owner and self.private.parent==self.out,'PRIVATE_PATH_OWNER')
            check(not self.private.is_symlink(),'PRIVATE_PATH_SYMLINK');shutil.rmtree(self.private);result['private_inputs_removed']=not self.private.exists()
        else:result['private_inputs_removed']=False
        put(self.out/'cleanup.json',result);return result

# Private proposal: embedded in the existing sealed test driver; no new public path.
PROBE_ARCHIVE_LIMIT=16*1024**2
PROBE_DECODE_LIMIT=8*1024**2

def probe_layer_evidence(path,expected_config,expected_diffs):
    import gzip
    with tarfile.open(path,'r:*') as t:
        ms=archive_members(t)
        # Original traversal/link/duplicate/size rules remain, plus the tiny probe cap.
        check(sum(m.size for m in ms.values())<=PROBE_ARCHIVE_LIMIT,'PROBE_ARCHIVE_LIMIT')
        records=json.loads(read_member(t,ms['manifest.json']));check(len(records)==1,'DOCKER_ONE_IMAGE_REQUIRED');r=records[0]
        cfgbytes=read_member(t,ms[r['Config']]);check(digest(cfgbytes)==expected_config,'EXPORT_CONFIG_MISMATCH')
        cfg=json.loads(cfgbytes);check(cfg['rootfs']['diff_ids']==expected_diffs and len(r['Layers'])==len(expected_diffs),'EXPORT_DIFF_IDS_MISMATCH')
        rows=[]
        for index,(name,wanted) in enumerate(zip(r['Layers'],expected_diffs)):
            check(bool(re.fullmatch(r'blobs/sha256/[0-9a-f]{64}',name)) and name in ms,'PROBE_LAYER_REFERENCE')
            stored=hash_member(t,ms[name]);check(stored=='sha256:'+name.rsplit('/',1)[1],'PROBE_STORED_BLOB_HASH')
            with t.extractfile(ms[name]) as f:magic=f.read(4)
            encoding='gzip' if magic.startswith(b'\x1f\x8b\x08') else 'raw'
            check(not magic.startswith(b'\x28\xb5\x2f\xfd'),'PROBE_UNSUPPORTED_ENCODING')
            h=hashlib.sha256();size=0
            with t.extractfile(ms[name]) as f:
                stream=gzip.GzipFile(fileobj=f) if encoding=='gzip' else f
                try:
                    while True:
                        b=stream.read(min(65536,PROBE_DECODE_LIMIT-size+1))
                        if not b:break
                        size+=len(b);check(size<=PROBE_DECODE_LIMIT,'PROBE_DECODE_LIMIT');h.update(b)
                except (OSError,EOFError):raise ProbeError('PROBE_INVALID_COMPRESSED_LAYER') from None
                finally:
                    if encoding=='gzip':stream.close()
            decoded='sha256:'+h.hexdigest();check(decoded==wanted,'PROBE_DECODED_DIFF_ID')
            rows.append({'index':index,'stored_bytes':ms[name].size,'decoded_bytes':size,'stored_sha256':stored,'diff_id':decoded,'encoding':encoding})
        return rows

class FormatProbe(Adapter):
    def execute(self):
        # No application image, PostgreSQL, QA fixture, app process or product runtime.
        self.preconditions();start=time.monotonic();initial_free=shutil.disk_usage(self.private).free
        self.report['release_status']='HOLD_PROBE_ONLY_APPLICATION_GATES_NOT_RUN'
        context=self.private/'tiny-context';context.mkdir()
        (context/'Dockerfile').write_text('FROM scratch\nCOPY fixture.txt /fixture.txt\n')
        (context/'fixture.txt').write_text('synthetic PadiFlow export probe only\n')
        for p in context.iterdir():os.utime(p,(0,0))
        check(sum(p.stat().st_size for p in context.iterdir())<=8192,'PROBE_CONTEXT_LIMIT')
        builder=self.owner+'-builder';owned=self.owned.reserve('builder',builder)
        try:self.cli(['buildx','inspect',builder]);raise ProbeError('BUILDER_ALREADY_EXISTS')
        except ProbeError as e:
            if str(e)!='DOCKER_COMMAND_FAILED':raise
        self.cli(['buildx','create','--name',builder,'--driver','docker-container','--driver-opt','image='+self.pins['materials']['buildkit']],90);owned['created']=True;self.owned.save()
        config=None;diffs=None;versions=None
        for variant in ('default','raw'):
            check(time.monotonic()-start<300,'PROBE_TIME_BUDGET')
            row={'purpose':'SYNTHETIC_EXPORT_LOAD_PROBE_ONLY','variant':variant,'phase':'build_export'};self.report['runs'].append(row)
            archive=self.private/(variant+'.docker.tar');oci=self.private/(variant+'.oci.tar');tag=self.owner+'-format-'+variant+':local'
            output='type=docker,dest='+str(archive)
            if variant=='raw':output='type=docker,compression=uncompressed,force-compression=true,dest='+str(archive)
            self.cli(['buildx','build','--builder',builder,'--platform','linux/amd64','--tag',tag,'--label',LABEL+'='+self.owner,'--provenance=false','--build-arg','SOURCE_DATE_EPOCH=0','--output',output,'--output','type=oci,dest='+str(oci),str(context)],150)
            row['phase']='verify_archives'
            if versions is None:
                bx=self.cli(['buildx','version']);bi=self.cli(['buildx','inspect',builder]);dv=self.cli(['version','--format','{{.Server.Version}}'])
                vx=re.search(r'v[0-9]+\.[0-9]+\.[0-9]+[A-Za-z0-9.+-]*',bx);vi=re.search(r'BuildKit(?: version)?:\s*(v?[0-9][A-Za-z0-9.+-]{0,63})',bi,re.I)
                check(vx and vi and re.fullmatch(r'[0-9A-Za-z.+-]{1,64}',dv),'PROBE_ENGINE_VERSION_NOT_PROVEN')
                versions={'docker_server':dv,'buildx':vx.group(0),'buildkit':vi.group(1),'pinned_buildkit_image':self.pins['materials']['buildkit']}
            row['versions']=versions
            free=shutil.disk_usage(self.private).free;check(free>=8*1024**3 and initial_free-free<=4*1024**3,'PROBE_DISK_BUDGET')
            check(archive.stat().st_size<=PROBE_ARCHIVE_LIMIT and oci.stat().st_size<=PROBE_ARCHIVE_LIMIT,'PROBE_ARCHIVE_LIMIT')
            ev=oci_verify(oci);check(ev['labels'].get(LABEL)==self.owner,'PROBE_IMAGE_OWNER');check(len(ev['diff_ids'])==1,'PROBE_EXPECTED_ONE_LAYER')
            if config is None:config=ev['config'];diffs=ev['diff_ids']
            check(ev['config']==config and ev['diff_ids']==diffs,'PROBE_VARIANT_CONFIG_CHANGED')
            self.report['images']['probe_'+variant]={'manifest':ev['manifest'],'config':ev['config']};row['phase']='verify_layer_domains'
            layers=probe_layer_evidence(archive,config,diffs)
            strict='PASS'
            try:actual=docker_archive_verify(archive,config,diffs)
            except ProbeError as e:
                # Diagnostic result only: a failing default export is NEVER loaded.
                if variant!='default' or str(e)!='DOCKER_LAYER_HASH':raise
                strict='DOCKER_LAYER_HASH';actual=None
            loaded=False
            if variant=='raw':
                check(actual==config and all(x['encoding']=='raw' for x in layers),'PROBE_RAW_EXPORT_NOT_PROVEN')
                rec=self.owned.reserve('image',self.owner+'-format-raw');rec['name']=tag
                try:self.cli(['inspect','--type','image',tag]);raise ProbeError('RESOURCE_ALREADY_EXISTS')
                except ProbeError as e:
                    if str(e)!='DOCKER_COMMAND_FAILED':raise
                rec['load_started']=True;self.owned.save()
                row['phase']='load_verified_raw'
                self.cli(['load','--input',str(archive)],60);rec.update(id=config,created=True);self.owned.save();loaded=self.owned.inspect(rec)['Id']==config;check(loaded,'PROBE_LOAD_CONFIG_MISMATCH')
            self.report['images']['probe_'+variant]={'manifest':ev['manifest'],'config':ev['config']}
            row.update({'phase':'complete','source_bytes':sum(p.stat().st_size for p in context.iterdir()),'docker_archive_sha256':gate.sha(archive),'oci_archive_sha256':gate.sha(oci),'docker_archive_bytes':archive.stat().st_size,'oci_archive_bytes':oci.stat().st_size,'strict_original_verifier':strict,'layers':layers,'load_config_verified':loaded,'disk_delta_bytes':max(0,initial_free-free),'free_bytes':free,'elapsed_seconds':time.monotonic()-start})
        check(len(self.report['runs'])==2 and self.report['runs'][-1]['load_config_verified'],'PROBE_INCOMPLETE')
        self.report['engineering_status']='PASS_EXPORT_LOAD_PROBE_ONLY'
        return self.report

def run_format_probe(base,candidate,out):
    validate_context(base,candidate,out)
    return supervise(FormatProbe(base,candidate,out))


def validate_context(base,candidate,out):
    validate_output(out)
    meta={'event':os.environ.get('GITHUB_EVENT_NAME',''),'repository':os.environ.get('GITHUB_REPOSITORY',''),'ref':os.environ.get('GITHUB_REF',''),'sha':os.environ.get('GITHUB_SHA','')}
    gate.preflight(base,candidate,meta)
def validate_output(out):
    runid=os.environ.get('GITHUB_RUN_ID','');attempt=os.environ.get('GITHUB_RUN_ATTEMPT','');temp=os.environ.get('RUNNER_TEMP','')
    check(runid.isdecimal() and attempt.isdecimal() and temp,'GITHUB_RUN_ID_REQUIRED')
    out=Path(out);check(not out.is_symlink() and out.resolve().parent==Path(temp).resolve() and out.name=='gs-gate-'+runid+'-'+attempt,'OUTPUT_OWNERSHIP_SCOPE')
def supervise(adapter):
    error=None
    try:adapter.execute()
    except BaseException as e:
        error=str(e) if isinstance(e,ProbeError) and re.fullmatch('[A-Z0-9_:]+',str(e)) else type(e).__name__;adapter.report['engineering_status']='STOP';adapter.report['reason']=error;adapter.report.setdefault('first_failure',{'phase':adapter.report.get('active_phase'),'reason':error})
    finally:
        try:clean=adapter.cleanup()
        except BaseException:clean={'errors':['CLEANUP_UNCONFIRMED'],'remaining_owned_resources':None,'private_inputs_removed':False};put(adapter.out/'cleanup.json',clean)
        adapter.report['cleanup']=clean
        if hasattr(adapter,'budget'):
            try:adapter.report['budget']=adapter.budget.receipt();adapter.report['timeline']=adapter.budget.timeline()
            except (ProbeError,OSError):
                adapter.report['engineering_status']='STOP';adapter.report.setdefault('reason','FULL_BUDGET_EVIDENCE_UNAVAILABLE');error=error or 'FULL_BUDGET_EVIDENCE_UNAVAILABLE'
        if clean['errors'] or clean.get('private_inputs_removed') is not True:
            adapter.report['engineering_status']='STOP';adapter.report.setdefault('reason','CLEANUP_NOT_PROVEN')
        # Numeric metrics and reasons only. No fixture cookies/env/SQL rows or raw stdout.
        public={'source':adapter.report['source'],'engineering_status':adapter.report.get('engineering_status','STOP'),'release_status':adapter.report['release_status'],'reason':adapter.report.get('reason'),'first_failure':adapter.report.get('first_failure'),'active_phase':adapter.report.get('active_phase'),'server_version':adapter.report.get('server_version'),'budget':adapter.report.get('budget'),'timeline':adapter.report.get('timeline',[]),'build_stages':adapter.report.get('build_stages',[]),'builder_released_before_runtime':adapter.report.get('builder_released_before_runtime'),'images':{k:{**{a:v[a] for a in ('manifest','config','all_oci_blobs_verified','loaded_container_config_matches') if a in v},**({'layer_count':len(v['diff_ids'])} if 'diff_ids' in v else {})} for k,v in adapter.report['images'].items()},'runs':adapter.report['runs'],'cleanup':clean,'deploy_authorized':False}
        put(adapter.out/'summary.json',public);put(adapter.out/'public-metrics.json',{'runs':adapter.report['runs'],'release_status':adapter.report['release_status']});put(adapter.out/'public-materials.json',{'source':adapter.report['source'],'images':public['images'],'server_version':adapter.report.get('server_version'),'build_stages':adapter.report.get('build_stages',[]),'recipe_sha256':adapter.report.get('recipe_sha256'),'recipe_hashes':adapter.report.get('recipe_hashes',{}),'runtime_binary_sha256':adapter.report.get('runtime_binary_sha256',{}),'controlled_flag_status':adapter.report.get('controlled_flag_status',{})})
    check(not error and not clean['errors'] and clean['private_inputs_removed'],'IMAGE_GATE_STOP_OR_CLEANUP_FAILED');return adapter.report
def run(base,candidate,out):
    validate_context(base,candidate,out)
    return supervise(Adapter(base,candidate,out))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--base',required=True);p.add_argument('--candidate',required=True);p.add_argument('--out',required=True);p.add_argument('--format-probe-only',action='store_true');a=p.parse_args()
    try:
        if a.format_probe_only:run_format_probe(a.base,a.candidate,a.out)
        else:run(a.base,a.candidate,a.out)
    except (ProbeError,gate.Stop,OSError,ValueError,KeyError) as e:
        code=str(e) if isinstance(e,(ProbeError,gate.Stop)) and re.fullmatch('[A-Z0-9_:]+',str(e)) else type(e).__name__;print('STOP:'+code);raise SystemExit(2)
