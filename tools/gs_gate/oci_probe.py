"""Owned OCI/image probe adapter. No deploy, remote Docker, or production input."""
from pathlib import Path, PurePosixPath
import argparse, hashlib, io, json, math, os, re, secrets, shutil, statistics
import stat, subprocess, sys, tarfile, time
import gate
LABEL='hmugate.owner'
class ProbeError(RuntimeError): pass

QA_ACTIONS=frozenset(('seed','fingerprint','health','probe','smoke-health','smoke','smoke-fallback'))
QA_CATEGORIES=frozenset(('IMPORT_ERROR','TIMEOUT','ASSERTION','OTHER'))
def qa_failure_public(value):
    if type(value) is not dict:return {'diagnostic':'invalid'}
    action=value.get('action');state=value.get('diagnostic');category=value.get('category')
    if type(action) is not str or action not in QA_ACTIONS or type(state) is not str or state not in ('missing','invalid','recorded'):return {'diagnostic':'invalid'}
    expected={'action','diagnostic','category'} if state=='recorded' else {'action','diagnostic'}
    if set(value)!=expected or (state=='recorded' and (type(category) is not str or category not in QA_CATEGORIES)):return {'diagnostic':'invalid'}
    return {k:value[k] for k in expected}
def qa_failure_receipt(private,owner,action,attempt):
    # Read a bounded regular file only; no child messages, tracebacks, SQL or logs.
    result={'action':action,'diagnostic':'missing'}
    fd=None
    try:
        fd=os.open(Path(private)/('qa-error-'+attempt+'.json'),os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>1024:raise ValueError()
        raw=os.read(fd,1025)
        if len(raw)>1024:raise ValueError()
        value=json.loads(raw)
        if set(value)!=set(('schema','owner','action','attempt','category')):raise ValueError()
        if type(value['schema']) is not int or value['schema']!=1 or value['owner']!=owner or value['action']!=action or value['attempt']!=attempt or value['category'] not in QA_CATEGORIES:raise ValueError()
        result.update(diagnostic='recorded',category=value['category'])
    except FileNotFoundError:pass
    except (OSError,ValueError,TypeError,KeyError):result['diagnostic']='invalid'
    finally:
        if fd is not None:os.close(fd)
    return result
READER_MESSAGES={
 'READER_EXEC_FAILURE':'Owned reader probe command failed; raw output withheld.',
 'READER_RECEIPT_INVALID':'Reader probe returned an invalid bounded receipt.',
 'READER_PROCESS_LAYOUT':'Reader count or port uniqueness did not match the fixture.',
 'READER_READINESS_STATUS':'Unsigned readiness must return HTTP 403 on the reader-specific path.',
 'READER_READINESS_TRANSPORT':'Unsigned readiness could not complete on the owned loopback reader.',
 'READER_KILL_FAILURE':'Owned Riwayat reader termination did not complete.',
 'READER_DIAGNOSTIC_INVALID':'Reader diagnostic did not match its fixed schema.'}
def reader_observations_public(value):
    if type(value) is not list or len(value)>16:return None
    out=[]
    for row in value:
        if type(row) is not dict or set(row)!={'reader','path','outcome','http_status'}:return None
        kind=row.get('reader');path=row.get('path');state=row.get('outcome');status=row.get('http_status')
        if type(kind) is not str or kind not in ('official','riwayat'):return None
        if path!=('/api/riwayat/readiness' if kind=='riwayat' else '/api/readiness'):return None
        if type(state) is not str or state not in ('HTTP','TIMEOUT','TRANSPORT','PROBE_ERROR'):return None
        if state=='HTTP':
            if type(status) is not int or not 100<=status<=599:return None
        elif status is not None:return None
        out.append({'reader':kind,'path':path,'outcome':state,'http_status':status})
    return out
def reader_failure_public(value):
    invalid={'code':'READER_DIAGNOSTIC_INVALID','message':READER_MESSAGES['READER_DIAGNOSTIC_INVALID'],'observations':[]}
    if type(value) is not dict or set(value)!={'code','message','observations'}:return invalid
    code=value.get('code')
    if type(code) is not str or code not in READER_MESSAGES or value.get('message')!=READER_MESSAGES[code]:return invalid
    rows=reader_observations_public(value.get('observations'))
    if rows is None:return invalid
    return {'code':code,'message':READER_MESSAGES[code],'observations':rows}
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
    def __init__(self,base,budget):self.base=base;self.budget=budget;self.config=base.config;self.progress=None
    def observe_progress(self,value):
        if self.progress is not None:
            try:self.progress.observe(value)
            except Exception:self.progress.unavailable=True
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
                try:
                    out,err=p.communicate(timeout=1)
                    self.observe_progress(err)
                    break
                except subprocess.TimeoutExpired as e:
                    self.observe_progress(e.stderr)
                    continue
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
        check(action in QA_ACTIONS,'QA_ACTION_ENUM')
        cfg=cfg or self.cfg;env=dict(self.qa_env);env['GS_CFG']='/proof/'+cfg.name
        attempt=secrets.token_hex(8);env['GS_QA_ATTEMPT']=attempt
        if origin:env['GS_ORIGIN']=origin
        env['GS_RUNTIME_KIND']=getattr(self,'qa_mode','candidate');env['GS_EXPECT_OFF']='1' if off else '0';env['GS_EXPECT_FALLBACK']='1' if fallback else '0';env['GS_RESULT']='/proof/result.json'
        if action=='seed':cmd=['-B','-m','pytest','-p','no:cacheprovider','-o','addopts=','-q','-x','tests/pg/test_gs_gate_fixture.py']
        # -c retains the verified /app working directory on sys.path. Avoid the
        # nested-script search path and namespace-package resolution ambiguity.
        else:cmd=['-B','-c','import runpy; runpy.run_path("/app/tools/gs_gate/qa_probe.py",run_name="__main__")',action]
        rec=self.run_container('qa-'+secrets.token_hex(3),self.images['qa'],env,cmd,'container:'+self.pg['name'])
        try:code=self.cli(['wait',rec['name']],timeout)
        except ProbeError:
            self.report.setdefault('qa_failure',qa_failure_receipt(self.private,self.owner,action,attempt));raise
        if code!='0':
            self.report.setdefault('qa_failure',qa_failure_receipt(self.private,self.owner,action,attempt))
            raise ProbeError('QA_FIXTURE_OR_PROBE_FAILED')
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
        # Never read response bodies, headers, /proc env or raw exception text.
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
checks=[]
for row in rows:
 kind='riwayat' if row['name']=='padiflow-riwayat-navigasi' else 'official'
 path='/api/riwayat/readiness' if kind=='riwayat' else '/api/readiness'
 observed={'reader':kind,'path':path,'outcome':'PROBE_ERROR','http_status':None}
 try:
  response=urllib.request.urlopen('http://127.0.0.1:'+str(row['port'])+path,timeout=2)
  status=response.status;response.close()
  if type(status) is int and 100<=status<=599:observed.update(outcome='HTTP',http_status=status)
 except urllib.error.HTTPError as error:
  status=error.code;error.close()
  if type(status) is int and 100<=status<=599:observed.update(outcome='HTTP',http_status=status)
 except TimeoutError:observed['outcome']='TIMEOUT'
 except urllib.error.URLError as error:observed['outcome']='TIMEOUT' if isinstance(error.reason,TimeoutError) else 'TRANSPORT'
 except Exception:pass
 checks.append(observed)
allowed=all(x['outcome']=='HTTP' and x['http_status']==403 for x in checks)
kill_failed=False
if KILL and allowed:
 for row in rows:
  if row['name']=='padiflow-riwayat-navigasi':
   try:os.kill(row['pid'],signal.SIGTERM)
   except OSError:kill_failed=True
print(json.dumps({'schema':1,'official':sum(r['name']=='padiflow-pelanggan-reader' for r in rows),'riwayat':sum(r['name']=='padiflow-riwayat-navigasi' for r in rows),'unique_ports':len({r['port'] for r in rows})==len(rows),'checks':checks,'kill_failed':kill_failed}))
'''.replace('if KILL and allowed:','if '+str(bool(kill))+' and allowed:')
        def failed(reason,observations):
            self.report.setdefault('reader_probe_failure',{'code':reason,'message':READER_MESSAGES[reason],'observations':observations})
        try:raw=self.cli(['exec',app['name'],'python','-c',code])
        except ProbeError:
            failed('READER_EXEC_FAILURE',[]);raise
        try:
            if type(raw) is not str or len(raw.encode())>8192:raise ValueError()
            value=json.loads(raw)
            if type(value) is not dict or set(value)!={'schema','official','riwayat','unique_ports','checks','kill_failed'}:raise ValueError()
            if type(value['schema']) is not int or value['schema']!=1:raise ValueError()
            if any(type(value[k]) is not int or not 0<=value[k]<=16 for k in ('official','riwayat')):raise ValueError()
            if type(value['unique_ports']) is not bool or type(value['kill_failed']) is not bool:raise ValueError()
            observations=reader_observations_public(value['checks'])
            if observations is None or any(sum(x['reader']==k for x in observations)!=value[k] for k in ('official','riwayat')):raise ValueError()
        except (ValueError,TypeError,KeyError,RecursionError):
            failed('READER_RECEIPT_INVALID',[]);raise ProbeError('READER_PROBE_RECEIPT_INVALID') from None
        if value['official']!=4 or value['riwayat']!=(4 if on else 0) or not value['unique_ports']:
            failed('READER_PROCESS_LAYOUT',observations);raise ProbeError('READER_COEXISTENCE_OR_READINESS')
        if any(x['outcome']!='HTTP' or x['http_status']!=403 for x in observations):
            failed('READER_READINESS_STATUS' if all(x['outcome']=='HTTP' for x in observations) else 'READER_READINESS_TRANSPORT',observations)
            raise ProbeError('READER_READINESS_FAILED')
        if value['kill_failed']:
            failed('READER_KILL_FAILURE',observations);raise ProbeError('READER_KILL_FAILED')
        return {'official':value['official'],'riwayat':value['riwayat'],'unique_ports':True,'unsigned_ready_denied':True}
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



# Numeric Buildx diagnostic only; never an image/source acceptance oracle.
class BuildProgress:
    STAGES={'rust-reader','riwayat-rust','riwayat-ui','pf_giling_sosoh','internal'}
    OPS={'RUN':'run','COPY':'copy','FROM':'resolve','WORKDIR':'workdir','ENV':'metadata','ARG':'metadata','ENTRYPOINT':'metadata','CMD':'metadata','LABEL':'metadata'}
    def __init__(self,clock=None):
        self.clock=clock or time.monotonic;self.started=self.clock();self.offset=0;self.pending=b'';self.rows={};self.truncated=False;self.unavailable=False
    def observe(self,value):
        if value is None:return
        raw=value.encode('utf-8','replace') if isinstance(value,str) else value
        if not isinstance(raw,bytes):self.unavailable=True;return
        if len(raw)<self.offset:self.truncated=True;self.offset=0;self.pending=b''
        delta=raw[self.offset:];self.offset=len(raw)
        if len(delta)>65536:delta=delta[-65536:];self.truncated=True;self.pending=b''
        chunks=(self.pending+delta).split(b'\n');self.pending=chunks.pop()[-1024:]
        for line in chunks:
            if len(line)>1024:self.truncated=True;continue
            self.line(line.decode('utf-8','replace'))
    def line(self,line):
        hit=re.fullmatch(r'#([0-9]{1,6}) (.*)',line)
        if not hit:return
        step=int(hit[1]);text=hit[2];now=max(0,(self.clock()-self.started)*1000)
        category=None
        head=re.match(r'\[([a-z-]+)(?: [0-9]+/[0-9]+)?\] ([A-Z]+)(?: |$)',text)
        if head and head[1] in self.STAGES and head[2] in self.OPS:category=head[1]+':'+self.OPS[head[2]]
        if text in ('exporting to docker image format','exporting to oci image format','exporting layers','exporting manifest','exporting config'):
            category={'exporting to docker image format':'export:docker','exporting to oci image format':'export:oci','exporting layers':'export:layers','exporting manifest':'export:manifest','exporting config':'export:config'}[text]
        if category is not None:
            if step not in self.rows:
                if len(self.rows)>=128:self.truncated=True;return
                self.rows[step]={'step':step,'category':category,'first_observed_ms':now,'last_observed_ms':now,'cache_hit':False,'complete':False}
            self.rows[step]['last_observed_ms']=now
        elif step in self.rows:
            row=self.rows[step]
            if text=='CACHED':row.update(cache_hit=True,complete=True,buildkit_elapsed_ms=0,last_observed_ms=now)
            elif re.fullmatch(r'DONE ([0-9]{1,5}(?:\.[0-9]{1,6})?)s',text):
                elapsed=float(text[5:-1])*1000
                if elapsed<=36000000:row.update(complete=True,buildkit_elapsed_ms=elapsed,last_observed_ms=now)
    def receipt(self):
        now=max(0,(self.clock()-self.started)*1000)
        rows=[dict(v,observed_elapsed_ms=max(0,(v['last_observed_ms'] if v['complete'] else now)-v['first_observed_ms'])) for v in self.rows.values()]
        unfinished=[v for v in rows if not v['complete']]
        return {'scope':'allowlisted observations; concurrent steps; last incomplete is not critical-path proof','steps':rows,'cache_hits':sum(v['cache_hit'] for v in rows),'last_incomplete':max(unfinished,key=lambda v:v['last_observed_ms']) if unfinished else None,'truncated':self.truncated,'unavailable':self.unavailable}

class CandidateImageBudget(FullImageBudget):
    ACTIVE_SECONDS=1500
    def receipt(self):
        value=super().receipt();value["active_limit_seconds"]=self.ACTIVE_SECONDS;return value

class CandidateImageOnly(Adapter):
    def content_receipt(self,evidence):
        check(set(evidence)=={'identity','binaries','default_flags_off'},'CONTENT_RECEIPT_FIELDS')
        assert_runtime(evidence['identity'],'candidate',self.report['source']['candidate'],self.manifest,self.provider)
        hashes=binary_receipt(evidence['binaries'],'candidate')
        check(evidence['default_flags_off'] is True,'CANDIDATE_DEFAULT_FLAGS_NOT_OFF')
        return {'binary_sha256':hashes,'default_flags_off':True,'source_and_komit_match':True,'application_started':False}
    def execute(self):
        self.report['release_status']='HOLD_RUNTIME_PG_PROFILE_AND_IMAGE_HANDOFF_UNPROVEN'
        self.report['scope']='CANDIDATE_IMAGE_INTEGRITY_ONLY_NO_PG_NO_APPLICATION'
        self.budget=CandidateImageBudget(self.out);self.cli=BudgetCLI(self.cli,self.budget)
        self.phase('engine_preconditions');self.preconditions();self.phase('prepare_builder')
        builder=self.owner+'-builder';rec=self.owned.reserve('builder',builder)
        try:self.cli(['buildx','inspect',builder]);raise ProbeError('BUILDER_ALREADY_EXISTS')
        except ProbeError as e:
            if str(e)!='DOCKER_COMMAND_FAILED':raise
        self.cli(['buildx','create','--name',builder,'--driver','docker-container','--driver-opt','image='+self.pins['materials']['buildkit']],90);rec['created']=True;self.owned.save()
        text=gate.recipe((self.base/'Dockerfile').read_text(),(self.candidate/'Dockerfile').read_text(),self.pins,self.manifest)
        recipe=self.private/'candidate.Dockerfile';recipe.write_text(text)
        check(recipe.read_bytes()==(self.candidate/'Dockerfile').read_bytes(),'CANDIDATE_ROOT_NOT_IDENTICAL')
        self.report['recipe_sha256']=gate.sha(recipe);self.report['recipe_hashes']={'candidate':gate.sha(recipe)}
        tag=self.owner+'-candidate:local';image=self.owned.reserve('image',self.owner+'-candidate');image['name']=tag
        archive=self.private/'candidate.docker.tar';oci=self.private/'candidate.oci.tar'
        self.budget.start_image('candidate');self.report['active_phase']='build_export_candidate'
        progress=BuildProgress(self.budget.clock);self.cli.progress=progress
        self.report['candidate_command_budget_seconds']=1200
        try:self.cli(['buildx','build','--progress=plain','--builder',builder,'--platform','linux/amd64','-f',str(recipe),'--target','pf_giling_sosoh','--tag',tag,'--label',LABEL+'='+self.owner,'--build-arg','RAILWAY_GIT_COMMIT_SHA='+self.report['source']['candidate'],'--provenance=false','--output','type=docker,compression=uncompressed,force-compression=true,dest='+str(archive),'--output','type=oci,dest='+str(oci),str(self.candidate)],1200)
        finally:
            self.cli.progress=None;self.report['build_progress']=progress.receipt()
        self.phase('verify_exports_candidate');self.budget.verify_archive(archive);self.budget.verify_archive(oci)
        ev=oci_verify(oci);check(ev['labels'].get(LABEL)==self.owner,'CANDIDATE_IMAGE_OWNER');config=docker_archive_verify(archive,ev['config'],ev['diff_ids'])
        self.phase('load_config_candidate');image['load_started']=True;self.owned.save()
        self.cli(['load','--input',str(archive)],120);image.update(id=config,created=True);self.owned.save()
        check(self.owned.inspect(image)['Id']==config,'LOADED_IMAGE_CONFIG_MISMATCH')
        ev['loaded_container_config_matches']=True;self.report['images']['candidate']=ev
        self.report['build_stages']=[{'kind':'candidate','config':config,'loaded_config_verified':True,'exports':[{'format':'docker' if f==archive else 'oci','sha256':gate.sha(f),'bytes':f.stat().st_size} for f in [archive,oci]]}]
        self.phase('release_exports_candidate')
        for f in [archive,oci]:
            check(f.parent==self.private and f.is_file() and not f.is_symlink(),'FULL_EXPORT_CLEANUP_SCOPE');f.unlink()
        self.budget.finish_image();self.phase('release_builder');self.cli(['buildx','rm',builder],90);rec['removed']=True;self.owned.save()
        self.report['builder_released_before_runtime']=True
        paths={n for n in self.provider if n.startswith('app/')}
        paths.update(n for n in self.manifest['code'] if n.startswith('app/') or n==gate.BUNDLE or n.endswith('/THIRD-PARTY-LICENSES.txt'))
        code='from pathlib import Path;import hashlib,json,os;root=Path("/app");paths='+repr(sorted(paths))+';names=["padiflow-pelanggan-reader","padiflow-riwayat-navigasi"];flags='+repr(self.profile['flags'])+';print(json.dumps({"identity":{"komit":(root/"KOMIT").read_text(),"hashes":{n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in paths}},"binaries":{n:{"sha256":hashlib.sha256((root/"bin"/n).read_bytes()).hexdigest(),"executable":os.access(root/"bin"/n,os.X_OK)} for n in names},"default_flags_off":all(os.environ.get(n,"0")=="0" for n in flags)}))'
        self.phase('verify_candidate_content')
        one=self.owned.create('container',self.owner+'-content',['run','-d','--name',self.owner+'-content','--label',LABEL+'='+self.owner,'--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--cpus','1','--memory','256m','--entrypoint','python',tag,'-B','-c',code])
        check(self.cli(['wait',one['name']],30)=='0','CANDIDATE_CONTENT_PROBE_FAILED')
        content=json.loads(self.cli(['logs',one['name']]))
        self.report['candidate_content']=self.content_receipt(content)
        check(self.report['build_progress']['steps'] and not self.report['build_progress']['unavailable'],'BUILD_PROGRESS_NOT_PROVEN')
        self.report['engineering_status']='PASS_CANDIDATE_IMAGE_INTEGRITY_ONLY'
        return self.report


# Same-engine custody and bounded first smoke. No production recipe/runtime changes.
class SmokeBudget(FullImageBudget):
    ACTIVE_SECONDS=2100
    LIMITS={'candidate':1200,'qa':240,'pg_seed':180,'smoke':480}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs);self.group=None;self.group_start=self.clock();self.spent={k:0 for k in self.LIMITS};self.windows=[]
    def used(self,key):
        return self.spent[key]+(self.clock()-self.group_start if self.group==key else 0)
    def check(self):
        super().check()
        if self.group:check(self.used(self.group)<=self.LIMITS[self.group],'SMOKE_PHASE_TIME_BUDGET:'+self.group.upper())
        for name,deadline in self.windows:check(self.clock()<=deadline,'SMOKE_WINDOW_TIME_BUDGET:'+name.upper())
    def enter(self,key):
        check(key in self.LIMITS,'SMOKE_GROUP_ENUM');self.check()
        if self.group:self.spent[self.group]=self.used(self.group)
        self.group=key;self.group_start=self.clock();self.check()
    def admit(self,seconds):
        self.check();check(self.ACTIVE_SECONDS-(self.clock()-self.started)>=seconds,'SMOKE_TOTAL_ADMISSION')
        if self.group:check(self.LIMITS[self.group]-self.used(self.group)>=seconds,'SMOKE_PHASE_ADMISSION')
    def window(self,name,seconds):
        from contextlib import contextmanager
        @contextmanager
        def scope():
            check(re.fullmatch('[a-z_]{1,40}',name) is not None,'SMOKE_WINDOW_ENUM');self.admit(seconds);self.windows.append((name,self.clock()+seconds))
            try:
                yield
                self.check()
            finally:self.windows.pop()
        return scope()
    def receipt(self):
        value=super().receipt();value.update(active_limit_seconds=self.ACTIVE_SECONDS,group_limit_seconds=dict(self.LIMITS),group_used_seconds={k:self.used(k) for k in self.LIMITS});return value

def smoke_public(adapter):
    report=adapter.report
    images={k:{a:v[a] for a in ('manifest','config','all_oci_blobs_verified','loaded_container_config_matches') if a in v} for k,v in report['images'].items()}
    keys=('source','scope','engineering_status','release_status','reason','first_failure','active_phase','server_version','build_progress','build_stages','recipe_hashes','candidate_content','qa_content_verified','qa_rootfs_prefix_verified','candidate_id','cycles','tenants_completed')
    value={k:report.get(k) for k in keys};value.update(images=images,deploy_authorized=False,cleanup_pending=True)
    if report.get('qa_failure') is not None:value['qa_failure']=qa_failure_public(report['qa_failure'])
    if report.get('reader_probe_failure') is not None:value['reader_probe_failure']=reader_failure_public(report['reader_probe_failure'])
    if hasattr(adapter,'budget'):value.update(budget=adapter.budget.receipt(),timeline=adapter.budget.timeline())
    return value

class SameJobSmoke(CandidateImageOnly):
    def persist(self):put(self.out/'smoke-work.public.json',smoke_public(self))
    def phase(self,name):
        super().phase(name)
        if hasattr(self,'budget'):self.persist()
    def bind(self,rec,expected):
        check(re.fullmatch('sha256:[0-9a-f]{64}',expected) is not None,'SMOKE_IMAGE_ID_REQUIRED')
        value=self.owned.inspect(rec);check(value.get('Image')==expected,'SMOKE_CONTAINER_IMAGE_ID_MISMATCH');return value
    def run_container(self,suffix,image,env,command=None,namespace=None):
        check(image in (self.candidate_id,self.images.get('qa')),'SMOKE_UNVERIFIED_IMAGE_REFERENCE')
        rec=super().run_container(suffix,image,env,command,namespace);self.bind(rec,image);return rec
    def builder(self):
        self.preconditions();builder=self.owner+'-builder';rec=self.owned.reserve('builder',builder)
        try:self.cli(['buildx','inspect',builder]);raise ProbeError('BUILDER_ALREADY_EXISTS')
        except ProbeError as e:
            if str(e)!='DOCKER_COMMAND_FAILED':raise
        self.cli(['buildx','create','--name',builder,'--driver','docker-container','--driver-opt','image='+self.pins['materials']['buildkit']],90);rec['created']=True;self.owned.save();return builder,rec
    def build_one(self,kind,text,target,timeout):
        recipe=self.private/(kind+'.Dockerfile');recipe.write_text(text)
        if kind=='candidate':check(recipe.read_bytes()==(self.candidate/'Dockerfile').read_bytes(),'CANDIDATE_ROOT_NOT_IDENTICAL')
        self.report.setdefault('recipe_hashes',{})[kind]=gate.sha(recipe)
        tag=self.owner+'-'+kind+':local';rec=self.owned.reserve('image',self.owner+'-'+kind);rec['name']=tag
        archive=self.private/(kind+'.docker.tar');oci=self.private/(kind+'.oci.tar')
        self.budget.start_image(kind);self.report['active_phase']='build_export_'+kind;self.persist()
        args=['buildx','build','--progress=plain','--builder',self.smoke_builder,'--platform','linux/amd64','-f',str(recipe),'--target',target,'--tag',tag,'--label',LABEL+'='+self.owner,'--build-arg','RAILWAY_GIT_COMMIT_SHA='+self.report['source']['candidate'],'--provenance=false','--output','type=docker,compression=uncompressed,force-compression=true,dest='+str(archive)]
        if kind=='candidate':args+=['--output','type=oci,dest='+str(oci)]
        else:args+=['--build-context','pf_baseline_source='+str(self.base)]
        progress=BuildProgress(self.budget.clock);self.cli.progress=progress
        try:self.cli([*args,str(self.candidate)],timeout)
        finally:
            self.cli.progress=None;self.report.setdefault('build_progress',{})[kind]=progress.receipt();self.persist()
        self.phase('verify_exports_'+kind);self.budget.verify_archive(archive)
        if kind=='candidate':self.budget.verify_archive(oci)
        ev=oci_verify(oci) if kind=='candidate' else None
        if ev:check(ev['labels'].get(LABEL)==self.owner,'CANDIDATE_IMAGE_OWNER')
        config=docker_archive_verify(archive,ev['config'] if ev else None,ev['diff_ids'] if ev else None)
        self.phase('load_config_'+kind);rec['load_started']=True;self.owned.save();self.cli(['load','--input',str(archive)],120);rec.update(id=config,created=True);self.owned.save()
        loaded=self.owned.inspect(rec);check(loaded['Id']==config,'LOADED_IMAGE_CONFIG_MISMATCH')
        if ev:ev['loaded_container_config_matches']=True
        else:ev={'config':config,'loaded_container_config_matches':True}
        self.report['images'][kind]=ev;self.images[kind]=config
        if kind=='candidate':self.candidate_id=config;self.report['candidate_id']=config
        else:
            diffs=loaded.get('RootFS',{}).get('Layers',[]);wanted=self.report['images']['candidate']['diff_ids']
            check(diffs[:len(wanted)]==wanted and len(diffs)>len(wanted),'QA_ROOTFS_PREFIX_MISMATCH');self.report['qa_rootfs_prefix_verified']=True
        files=[archive]+([oci] if kind=='candidate' else [])
        self.report.setdefault('build_stages',[]).append({'kind':kind,'config':config,'loaded_config_verified':True,'exports':[{'format':'docker' if f==archive else 'oci','sha256':gate.sha(f),'bytes':f.stat().st_size} for f in files]})
        self.phase('release_exports_'+kind)
        for f in files:check(f.parent==self.private and f.is_file() and not f.is_symlink(),'FULL_EXPORT_CLEANUP_SCOPE');f.unlink()
        self.budget.finish_image();self.persist()
        check(progress.receipt()['steps'] and not progress.receipt()['unavailable'],'BUILD_PROGRESS_NOT_PROVEN')
        return rec
    def image_probe(self,kind,code):
        image=self.images[kind];name=self.owner+'-content-'+kind
        rec=self.owned.create('container',name,['run','-d','--name',name,'--label',LABEL+'='+self.owner,'--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--cpus','1','--memory','256m','--entrypoint','python',image,'-B','-c',code])
        self.bind(rec,image);check(self.cli(['wait',name],20)=='0','SMOKE_CONTENT_PROBE_FAILED');value=json.loads(self.cli(['logs',name]));self.bind(rec,image);return value
    def verify_candidate_content(self):
        paths={n for n in self.provider if n.startswith('app/')}
        paths.update(n for n in self.manifest['code'] if n.startswith('app/') or n==gate.BUNDLE or n.endswith('/THIRD-PARTY-LICENSES.txt'))
        code='from pathlib import Path;import hashlib,json,os;root=Path("/app");paths='+repr(sorted(paths))+';names=["padiflow-pelanggan-reader","padiflow-riwayat-navigasi"];flags='+repr(self.profile['flags'])+';print(json.dumps({"identity":{"komit":(root/"KOMIT").read_text(),"hashes":{n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in paths}},"binaries":{n:{"sha256":hashlib.sha256((root/"bin"/n).read_bytes()).hexdigest(),"executable":os.access(root/"bin"/n,os.X_OK)} for n in names},"default_flags_off":all(os.environ.get(n,"0")=="0" for n in flags)}))'
        self.report['candidate_content']=self.content_receipt(self.image_probe('candidate',code))
    def content(self,kind,expected):
        code='from pathlib import Path;import hashlib,json;root=Path("/app");names='+repr(sorted(expected))+';print(json.dumps({n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in names}))'
        check(self.image_probe(kind,code)==expected,'SMOKE_QA_TOOL_HASH_MISMATCH')
    def prepare_images(self):
        self.budget.enter('candidate');self.phase('smoke_candidate_setup');self.smoke_builder,self.builder_rec=self.builder()
        root=gate.recipe((self.base/'Dockerfile').read_text(),(self.candidate/'Dockerfile').read_text(),self.pins,self.manifest)
        self.candidate_record=self.build_one('candidate',root,'pf_giling_sosoh',1080)
        self.phase("verify_candidate_content");self.verify_candidate_content();self.persist()
        self.budget.enter('qa');self.phase('smoke_qa_setup');self.build_one('qa',qa_recipe(root),'pf_gate_qa',180)
        expected={'tools/gs_gate/qa_probe.py':gate.sha(self.candidate/'tools/gs_gate/qa_probe.py'),'tests/pg/test_gs_gate_fixture.py':gate.sha(self.candidate/'tools/gs_gate/fixture_seed.py'),'app/services/riwayat_jeda.py':gate.sha(self.base/'app/services/riwayat_jeda.py')}
        self.content('qa',expected);self.report['qa_content_verified']=True
        self.phase('release_builder');self.cli(['buildx','rm',self.smoke_builder],60);self.builder_rec['removed']=True;self.owned.save()
    def prepare_pg(self):
        self.budget.enter('pg_seed');self.phase('smoke_pg_startup')
        net=self.owned.create('network',self.owner+'-net',['network','create','--internal','--label',LABEL+'='+self.owner,self.owner+'-net']);self.network=net['name']
        self.pw=secrets.token_hex(24);ep=self.envfile('postgres',{'POSTGRES_USER':'fixture','POSTGRES_PASSWORD':self.pw,'POSTGRES_DB':'postgres'})
        self.pg=self.owned.create('container',self.owner+'-pg',['run','-d','--name',self.owner+'-pg','--label',LABEL+'='+self.owner,'--network',self.network,'--cpus','1','--memory','768m','--env-file',str(ep),'--tmpfs','/var/lib/postgresql:rw,nosuid,nodev,size=512m',self.pins['materials']['postgres'],'-c','max_connections=48','-c','shared_buffers=64MB'])
        deadline=self.budget.clock()+45
        while True:
            try:self.cli(['exec',self.pg['name'],'pg_isready','-U','fixture'],3);break
            except ProbeError as e:
                if str(e)!='DOCKER_COMMAND_FAILED':raise
                check(self.budget.clock()<deadline,'PG_STARTUP_TIMEOUT');time.sleep(.2)
        version=self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-Atc','SHOW server_version']);require_pg_target(version);self.report['server_version']=version
    def seed(self,tenant):
        self.budget.enter('pg_seed');self.phase('smoke_seed_'+str(tenant))
        db='uji_gs_'+self.owner[3:]+'_'+str(tenant)+'_small';check(re.fullmatch('uji_gs_[0-9a-f]{16}_(141|142)_small',db),'FIXTURE_DB_ALLOWLIST')
        self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-v','ON_ERROR_STOP=1','-c','CREATE DATABASE "'+db+'"'])
        self.cfg=self.private/(str(tenant)+'-small.json');secret=secrets.token_hex(40)
        self.qa_env={'DATABASE_URL':'postgresql+asyncpg://fixture:'+self.pw+'@127.0.0.1:5432/'+db,'UJI_PG_URL':'postgresql+asyncpg://fixture:'+self.pw+'@127.0.0.1:5432/'+db,'SECRET_KEY':secret,'HMU_MONITORING_ENABLED':'0','GS_OWNER':self.owner,'GS_COMPANY':str(tenant),'GS_SHAPE':json.dumps({'name':'small','processes_per_kind':2,'jeda_per_process':22}),'GS_CFG':'/proof/'+self.cfg.name,'APP_TIMEZONE':'Asia/Jakarta' if tenant==141 else 'America/New_York','PYTHONDONTWRITEBYTECODE':'1'}
        self.qa('seed');cfg=gate.load(self.cfg);check(cfg['company']==tenant and cfg['owner']==self.owner,'FIXTURE_IDENTITY')
        appenv={**cfg['env'],'DATABASE_URL':'postgresql+asyncpg://fixture:'+self.pw+'@'+self.pg['name']+':5432/'+db,'SECRET_KEY':secret,'WEB_CONCURRENCY':'4','PORT':'8080','HMU_PEKERJA_PORT':'8090','DB_POOL_SIZE':'2','DB_MAX_OVERFLOW':'1','HMU_MONITORING_ENABLED':'0','APP_TIMEZONE':self.qa_env['APP_TIMEZONE'],'PADIFLOW_RUST_PELANGGAN':'1'}
        self.qa_mode='candidate'
        return db,appenv
    def cycle(self,tenant,mode,env):
        on=mode=='on';fallback=tenant==141 and on;duration=120 if fallback else 90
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
    def record_failure(self,error):
        code=str(error) if isinstance(error,ProbeError) and re.fullmatch('[A-Z0-9_:]+',str(error)) else type(error).__name__
        self.report.setdefault('first_failure',{'phase':self.report.get('active_phase'),'reason':code})
    def execute(self):
        self.report.update(scope='SAME_JOB_CANDIDATE_FIRST_SMOKE',engineering_status='WORK_IN_PROGRESS_CLEANUP_PENDING',release_status='HOLD_OLD_IMAGE_ROLLBACK_FULL_PROFILE_BROWSER_UNPROVEN',cycles=[],tenants_completed=[])
        self.budget=SmokeBudget(self.out);self.cli=BudgetCLI(self.cli,self.budget);self.persist()
        self.prepare_images();self.prepare_pg()
        for tenant in (141,142):
            db,env=self.seed(tenant);self.budget.enter('smoke')
            self.phase('smoke_fingerprint_before_'+str(tenant))
            with self.budget.window('fingerprint',15):before=self.qa('fingerprint',timeout=15)
            for mode in (('off','on','rollback') if tenant==141 else ('on',)):self.cycle(tenant,mode,env)
            with self.budget.window('fingerprint_drop',15):
                self.phase('smoke_fingerprint_after_'+str(tenant));after=self.qa('fingerprint',timeout=15);check(before==after,'BUSINESS_FINGERPRINT_CHANGED')
                self.phase('smoke_drop_'+str(tenant))
                count=self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-Atc',"SELECT count(*) FROM pg_stat_activity WHERE datname='"+db+"'"])
                check(count=='0','FIXTURE_CONNECTIONS_NOT_CLOSED');self.cli(['exec',self.pg['name'],'psql','-U','fixture','-d','postgres','-v','ON_ERROR_STOP=1','-c','DROP DATABASE "'+db+'"'])
                self.report['tenants_completed'].append({'tenant':tenant,'business_auth_fingerprint_match':True,'zero_sessions':True,'exact_db_dropped':True,'metadata_scope':'existing canonical oracle excludes native monitoring/usage telemetry'});self.persist()
        self.report['engineering_status']='WORK_COMPLETE_CLEANUP_PENDING';self.budget.check();self.budget.finish_active();self.persist();return self.report

def validate_smoke_seal(candidate):
    root=Path(candidate).resolve();spec=gate.load(root/'gate/adapter-contract.json')
    check(spec.get('implementation_status')=='IMPLEMENTED_UNIT_REVIEWED_RUNTIME_UNVERIFIED' and spec.get('driver')=='tools/gs_gate/oci_probe.py','SMOKE_ADAPTER_SPEC')
    driver=root/spec['driver'];check(driver.is_file() and not driver.is_symlink() and root in driver.resolve().parents,'SMOKE_ADAPTER_PATH')
    check(gate.sha(driver)==spec.get('driver_sha256'),'SMOKE_ADAPTER_SEAL')
    gate.validate_adapter_files(root,spec)

def run_smoke_work(base,candidate,out):
    validate_context(base,candidate,out)
    setup=Path(out)/'setup-start.monotonic';check(setup.is_file() and not setup.is_symlink() and setup.stat().st_size<=64,'SMOKE_SETUP_CLOCK_REQUIRED')
    started=float(setup.read_text());check(math.isfinite(started) and 0<=time.monotonic()-started<=180,'SMOKE_SETUP_TIME_BUDGET')
    validate_smoke_seal(candidate)
    adapter=SameJobSmoke(base,candidate,out)
    # Initialization is persistent before the first engine resource is created.
    put(Path(out)/'smoke-owner.private.json',{'owner':adapter.owner,'source':adapter.report['source']})
    try:adapter.execute()
    except BaseException as e:
        adapter.record_failure(e);adapter.report['engineering_status']='STOP';adapter.report['reason']=adapter.report['first_failure']['reason']
        if hasattr(adapter,'budget'):adapter.budget.finish_active()
        adapter.persist();raise ProbeError(adapter.report['reason']) from None
    # No automatic resource cleanup here: the same-job workflow always step owns it.
    return adapter.report

def smoke_cleanup(out,cli=None,clock=None):
    out=Path(out);validate_output(out);private=out/'private';clean=out/'cleanup.json'
    if not private.exists():
        if clean.exists():
            check(clean.is_file() and not clean.is_symlink(),'SMOKE_CLEANUP_RECEIPT_PATH');prior=gate.load(clean)
            check(not prior.get('errors') and prior.get('private_inputs_removed') is True and prior.get('remaining_owned_resources')==0,'SMOKE_PREVIOUS_CLEANUP_FAILED');return prior
        check(not (out/'smoke-owner.private.json').exists(),'SMOKE_LEDGER_OR_CLEANUP_MISSING')
        result={'errors':[],'remaining_owned_resources':0,'private_inputs_removed':True,'no_work_initialized':True};put(clean,result);return result
    check(private.is_dir() and not private.is_symlink() and (private/'OWNER').is_file() and not (private/'OWNER').is_symlink(),'SMOKE_PRIVATE_OWNER_PATH')
    owner=(private/'OWNER').read_text();check(re.fullmatch('gs-[0-9a-f]{16}',owner) is not None,'SMOKE_OWNER_FORMAT')
    if (out/'smoke-owner.private.json').exists():
        state=out/'smoke-owner.private.json';check(state.is_file() and not state.is_symlink() and state.stat().st_size<=4096,'SMOKE_OWNER_STATE_PATH');check(gate.load(state)['owner']==owner,'SMOKE_OWNER_MISMATCH')
    now=clock or time.monotonic;deadline=now()+270;base_cli=cli or CLI(private/'docker-config')
    def limited(args,timeout=30):
        remaining=deadline-now();check(remaining>0,'SMOKE_CLEANUP_TIME_BUDGET');return base_cli(args,timeout=min(timeout,remaining))
    # Missing ledger after OWNER initialization is uncertain, never invent an empty one.
    ledger=private/'owned-resources.private.json';check(ledger.is_file() and not ledger.is_symlink(),'SMOKE_RESOURCE_LEDGER_MISSING')
    result=Owned(private,owner,limited).cleanup();result['private_inputs_removed']=False
    if not result['errors']:
        check(private.parent==out and (private/'OWNER').read_text()==owner,'PRIVATE_PATH_OWNER');shutil.rmtree(private);result['private_inputs_removed']=True
    put(clean,result);check(not result['errors'],'SMOKE_CLEANUP_FAILED');return result

def smoke_complete(value,clean):
    check(value.get('engineering_status')=='WORK_COMPLETE_CLEANUP_PENDING','SMOKE_WORK_INCOMPLETE')
    check(not clean.get('errors') and clean.get('remaining_owned_resources')==0 and clean.get('private_inputs_removed') is True,'SMOKE_CLEANUP_NOT_PROVEN')
    require_pg_target(value.get('server_version'))
    b=value.get('budget',{});check(b.get('active_limit_seconds')==2100 and type(b.get('active_elapsed_ms')) in (int,float) and math.isfinite(b['active_elapsed_ms']) and 0<=b['active_elapsed_ms']<=2100000,'SMOKE_BUDGET_PROOF')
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
        public={'source':adapter.report['source'],'engineering_status':adapter.report.get('engineering_status','STOP'),'release_status':adapter.report['release_status'],'reason':adapter.report.get('reason'),'first_failure':adapter.report.get('first_failure'),'active_phase':adapter.report.get('active_phase'),'scope':adapter.report.get('scope'),'candidate_command_budget_seconds':adapter.report.get('candidate_command_budget_seconds'),'build_progress':adapter.report.get('build_progress'),'candidate_content':adapter.report.get('candidate_content'),'server_version':adapter.report.get('server_version'),'budget':adapter.report.get('budget'),'timeline':adapter.report.get('timeline',[]),'build_stages':adapter.report.get('build_stages',[]),'builder_released_before_runtime':adapter.report.get('builder_released_before_runtime'),'images':{k:{**{a:v[a] for a in ('manifest','config','all_oci_blobs_verified','loaded_container_config_matches') if a in v},**({'layer_count':len(v['diff_ids'])} if 'diff_ids' in v else {})} for k,v in adapter.report['images'].items()},'runs':adapter.report['runs'],'cleanup':clean,'deploy_authorized':False}
        put(adapter.out/'summary.json',public);put(adapter.out/'public-metrics.json',{'runs':adapter.report['runs'],'release_status':adapter.report['release_status']});put(adapter.out/'public-materials.json',{'source':adapter.report['source'],'images':public['images'],'server_version':adapter.report.get('server_version'),'build_stages':adapter.report.get('build_stages',[]),'recipe_sha256':adapter.report.get('recipe_sha256'),'recipe_hashes':adapter.report.get('recipe_hashes',{}),'runtime_binary_sha256':adapter.report.get('runtime_binary_sha256',{}),'controlled_flag_status':adapter.report.get('controlled_flag_status',{})})
    check(not error and not clean['errors'] and clean['private_inputs_removed'],'IMAGE_GATE_STOP_OR_CLEANUP_FAILED');return adapter.report
def run(base,candidate,out):
    validate_context(base,candidate,out)
    return supervise(Adapter(base,candidate,out))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--base',required=True);p.add_argument('--candidate',required=True);p.add_argument('--out',required=True);p.add_argument('--format-probe-only',action='store_true');p.add_argument('--candidate-image-only',action='store_true');p.add_argument('--same-job-smoke',action='store_true');p.add_argument('--smoke-cleanup',action='store_true');p.add_argument('--smoke-finalize',action='store_true');a=p.parse_args()
    try:
        check(sum([a.format_probe_only,a.candidate_image_only,a.same_job_smoke,a.smoke_cleanup,a.smoke_finalize])<=1,'CONFLICTING_PROBE_MODES')
        if a.smoke_cleanup:smoke_cleanup(a.out)
        elif a.smoke_finalize:finalize_smoke(a.out)
        elif a.same_job_smoke:run_smoke_work(a.base,a.candidate,a.out)
        elif a.candidate_image_only:
            validate_context(a.base,a.candidate,a.out);supervise(CandidateImageOnly(a.base,a.candidate,a.out))
        elif a.format_probe_only:run_format_probe(a.base,a.candidate,a.out)
        else:run(a.base,a.candidate,a.out)
    except (ProbeError,gate.Stop,OSError,ValueError,KeyError) as e:
        code=str(e) if isinstance(e,(ProbeError,gate.Stop)) and re.fullmatch('[A-Z0-9_:]+',str(e)) else type(e).__name__;print('STOP:'+code);raise SystemExit(2)
