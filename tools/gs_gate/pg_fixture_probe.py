"""Fixture-only PG dependency probe. Never builds/runs the application."""
from pathlib import Path
import argparse,hashlib,json,os,re,secrets,shlex,shutil,subprocess,sys,time
ROOT=Path(__file__).resolve().parent
DEPENDENCIES={'base_public_commit': 'cab15dff28ae4a59b4d9d755cd43bd26315c3d5a', 'base_tree': '7f2ab2134a766be506f276b9c80bcba03d6a504b', 'reference_sha256': {'tools/gs_gate/oci_probe.py': 'cf71d847c4e1d166c1c69535b4d2cbcc7441a45818c645b951dc2626e9ef60a4', 'tools/gs_gate/gate.py': '6a6d1fe718d84da18ba4ab1cc47840c5aca8332792b775b0562766e883ead328'}, 'PG_image': 'docker.io/library/postgres:18.6@sha256:e3d24f6906d0760bf4da0dae872415391ededefad23fd471c47dc53b0ddf3c42'}
for rel,want in DEPENDENCIES['reference_sha256'].items():
    if hashlib.sha256((ROOT.parents[1]/rel).read_bytes()).hexdigest()!=want:raise RuntimeError('REFERENCE_HASH_MISMATCH')
sys.path.insert(0,str(ROOT))
import oci_probe as legacy
PG_IMAGE=DEPENDENCIES['PG_image']
QUERY="SELECT current_setting('server_version'),current_setting('transaction_read_only')"
READY_SHELL="pg_isready -q -t 2 -h 127.0.0.1 -p 5432 -U fixture -d postgres >/dev/null 2>&1; r=$?; printf 'PG_RC=%s\\n' \"$r\""
QUERY_SHELL="v=$(PGPASSWORD=\"$POSTGRES_PASSWORD\" PGCONNECT_TIMEOUT=2 PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=2000' psql -X -w -h 127.0.0.1 -p 5432 -U fixture -d postgres -Atq -F '|' -v ON_ERROR_STOP=1 -c "+shlex.quote(QUERY)+" 2>/dev/null); r=$?; printf 'PG_RC=%s\\n' \"$r\"; if [ \"$r\" -eq 0 ]; then printf 'PG_VALUE=%s\\n' \"$v\"; fi"
MESSAGES={
 'TCP_REJECTING':'TCP endpoint is rejecting connections during startup.',
 'TCP_NO_RESPONSE':'No response from the owned loopback TCP endpoint.',
 'TCP_BAD_PARAMETERS':'Readiness client rejected its fixed parameters.',
 'SQL_CONNECTION_FAILED':'TCP readiness passed but the authenticated SQL connection failed.',
 'SQL_CLIENT_FAILED':'The fixed SQL client command failed.',
 'SQL_STATEMENT_FAILED':'The fixed read-only SQL statement failed.',
 'ENGINE_EXEC_FAILED':'Owned Docker exec failed; raw output withheld.',
 'ENGINE_TIMEOUT':'Owned Docker exec exceeded its remaining deadline.',
 'PG_RESPONSE_INVALID':'The fixed probe returned an invalid bounded response.',
 'WRONG_TARGET_PG_BEFORE_SEED':'Observed numeric PostgreSQL version does not match18.6.',
 'READONLY_REQUIRED':'The SQL connection did not report read-only mode.',
 'PG_STARTUP_TIMEOUT':'The existing45 second startup window was exhausted.',
 'UNEXPECTED_EXCEPTION':'Fixture probe failed outside a known classification.',
 'RESOURCE_SETUP_FAILED':'Owned fixture network or container setup failed.',
 'CLEANUP_NOT_PROVEN':'Owned resource or private-input cleanup was not proven.'}
class Stop(RuntimeError):pass
class Engine:
    def __init__(self,config=None):self.config=config
    def status(self,args,timeout=3):
        env={k:v for k,v in os.environ.items() if k in ('PATH','HOME','LANG','LC_ALL')}
        if self.config:
            self.config.mkdir(mode=0o700,exist_ok=True);env['DOCKER_CONFIG']=str(self.config)
        try:
            result=subprocess.run(['docker',*args],capture_output=True,text=True,timeout=min(timeout,10),env=env)
            # stderr is discarded, never returned, persisted or printed.
            return {'docker_rc':result.returncode,'stdout':result.stdout.strip(),'timeout':False}
        except subprocess.TimeoutExpired:return {'docker_rc':None,'stdout':'','timeout':True}
        except OSError:return {'docker_rc':None,'stdout':'','timeout':False}
    def __call__(self,args,timeout=3):
        r=self.status(args,timeout)
        if r['timeout']:raise legacy.ProbeError('DOCKER_COMMAND_TIMEOUT')
        if r['docker_rc']!=0:raise legacy.ProbeError('DOCKER_COMMAND_FAILED')
        return r['stdout']
def preflight():
    p={'docker_cli_available':shutil.which('docker') is not None,'engine_checked':False,'image_cached':False,'image':PG_IMAGE,'resource_creation':False,'automatic_pull':False}
    if not p['docker_cli_available']:return {**p,'status':'BLOCKED','reason':'DOCKER_CLI_UNAVAILABLE'}
    if os.environ.get('DOCKER_HOST') or os.environ.get('DOCKER_CONTEXT'):return {**p,'status':'BLOCKED','reason':'NONDEFAULT_ENGINE_ENV'}
    e=Engine()
    try:
        if e(['context','show'])!='default':raise Stop()
        if e(['info','--format','{{.OSType}}/{{.Architecture}}']) not in ('linux/x86_64','linux/amd64'):raise Stop()
        p['engine_checked']=True
        values=json.loads(e(['image','inspect',PG_IMAGE,'--format','{{json .RepoDigests}}']))
        digest=PG_IMAGE.rsplit('@',1)[1]
        if type(values) is not list or not any(type(x) is str and x.endswith('@'+digest) and x.rsplit('@',1)[0].endswith('postgres') for x in values):raise Stop()
        p['image_cached']=True
    except Exception:return {**p,'status':'BLOCKED','reason':'DEFAULT_LINUX_ENGINE_OR_EXACT_CACHED_IMAGE_UNAVAILABLE'}
    return {**p,'status':'AVAILABLE'}
class Fixture:
    def __init__(self,out,engine=None,clock=time.monotonic,sleep=time.sleep):
        self.out=Path(out).resolve();self.out.mkdir(mode=0o700,exist_ok=False)
        self.private=self.out/'private';self.private.mkdir(mode=0o700)
        self.owner='gs-'+secrets.token_hex(8);(self.private/'OWNER').write_text(self.owner)
        self.engine=engine or Engine(self.private/'docker-config');self.owned=legacy.Owned(self.private,self.owner,self.engine)
        self.clock=clock;self.sleep=sleep;self.started=clock();self.pg=None
        self.report={'schema':1,'scope':'PG_FIXTURE_ONLY_NO_APPLICATION','status':'RUNNING','image':PG_IMAGE,'events':[],'events_dropped':0,'first_transient':None,'first_failure':None,'version_number':None,'version_response_sha256':None,'readonly':False,'container_state':{'available':False},'cleanup':{'remaining_owned_resources':None,'private_inputs_removed':False},'release_authorized':False}
        self.operation='setup';self.persist()
    def persist(self):legacy.put(self.out/'pg-fixture.public.json',self.report)
    def record(self,value):
        self.report['events'].append(value)
        if len(self.report['events'])>64:self.report['events'].pop(0);self.report['events_dropped']+=1
        self.persist()
    def fail(self,code,event=None):
        if self.report['first_failure'] is None:self.report['first_failure']={'operation':self.operation,'code':code,'message':MESSAGES[code],'event':event}
        self.report['status']='STOP';self.persist();raise Stop(code)
    def transient(self,code,event):
        if self.report['first_transient'] is None:self.report['first_transient']={'code':code,'message':MESSAGES[code],'event':event}
        self.persist()
    def client(self,operation,script,remaining):
        self.operation=operation
        raw=self.engine.status(['exec',self.pg['name'],'sh','-c',script],timeout=min(5 if operation=='version_readonly' else 3,remaining))
        rc=raw.get('docker_rc');event={'operation':operation,'docker_rc':rc if type(rc) is int and -127<=rc<=255 else None,'client_rc':None,'timeout':raw.get('timeout') is True,'elapsed_ms':round((self.clock()-self.started)*1000,3)}
        if event['timeout']:
            self.record(event);self.fail('ENGINE_TIMEOUT',event)
        if type(rc) is not int or rc!=0:
            self.record(event);self.fail('ENGINE_EXEC_FAILED',event)
        text=raw.get('stdout')
        try:
            if type(text) is not str or len(text.encode())>512:raise ValueError()
            lines=text.splitlines()
            if not lines or re.fullmatch(r'PG_RC=[0-3]',lines[0]) is None:raise ValueError()
            event['client_rc']=int(lines[0][-1]);value=None
            if event['client_rc']==0 and operation=='version_readonly':
                if len(lines)!=2 or not lines[1].startswith('PG_VALUE='):raise ValueError()
                value=lines[1][len('PG_VALUE='):]
            elif len(lines)!=1:raise ValueError()
        except (ValueError,TypeError):
            event['response_sha256']=hashlib.sha256(text.encode('utf-8','replace')).hexdigest() if type(text) is str else None
            self.record(event);self.fail('PG_RESPONSE_INVALID',event)
        self.record(event);return event,value
    def probe(self):
        deadline=self.clock()+45
        while True:
            remaining=deadline-self.clock()
            if remaining<=0:self.fail('PG_STARTUP_TIMEOUT')
            ready,_=self.client('tcp_readiness',READY_SHELL,remaining)
            if ready['client_rc'] in (1,2):self.transient('TCP_REJECTING' if ready['client_rc']==1 else 'TCP_NO_RESPONSE',ready)
            elif ready['client_rc']==3:self.fail('TCP_BAD_PARAMETERS',ready)
            else:
                remaining=deadline-self.clock()
                if remaining<=0:self.fail('PG_STARTUP_TIMEOUT')
                result,value=self.client('version_readonly',QUERY_SHELL,remaining)
                if result['client_rc']==2:self.transient('SQL_CONNECTION_FAILED',result)
                elif result['client_rc']!=0:self.fail('SQL_CLIENT_FAILED' if result['client_rc']==1 else 'SQL_STATEMENT_FAILED',result)
                else:
                    self.report['version_response_sha256']=hashlib.sha256(value.encode()).hexdigest()
                    fields=value.split('|')
                    number=re.match(r'^(\d{1,2}\.\d{1,2})(?:\s|$)',fields[0]) if len(fields)==2 else None
                    if number is None or fields[1] not in ('on','off'):self.fail('PG_RESPONSE_INVALID',result)
                    self.report['version_number']=number.group(1);self.report['readonly']=fields[1]=='on';self.persist()
                    try:legacy.require_pg_target(fields[0])
                    except legacy.ProbeError:self.fail('WRONG_TARGET_PG_BEFORE_SEED',result)
                    if not self.report['readonly']:self.fail('READONLY_REQUIRED',result)
                    self.report['status']='SQL_PROBE_PASS_CLEANUP_PENDING';self.persist();return
            remaining=deadline-self.clock()
            if remaining<=0:self.fail('PG_STARTUP_TIMEOUT')
            self.sleep(min(.25,remaining))
    def snapshot(self):
        try:
            if self.pg is None:return
            value=self.owned.inspect(self.pg);state=value['State'];code=state.get('ExitCode')
            if type(state.get('Running')) is not bool or type(state.get('OOMKilled')) is not bool or type(code) is not int or not 0<=code<=255:return
            self.report['container_state']={'available':True,'running':state['Running'],'exit_code':code,'oom_killed':state['OOMKilled']}
        except Exception:pass
        self.persist()
    def run(self):
        try:
            self.operation='network_create';net=self.owned.create('network',self.owner+'-net',['network','create','--internal','--label',legacy.LABEL+'='+self.owner,self.owner+'-net'])
            env=self.private/'postgres.env';env.write_text('POSTGRES_USER=fixture\nPOSTGRES_DB=postgres\nPOSTGRES_PASSWORD='+secrets.token_hex(24)+'\n');env.chmod(0o600)
            self.operation='container_create';self.pg=self.owned.create('container',self.owner+'-pg',['run','-d','--pull=never','--platform','linux/amd64','--name',self.owner+'-pg','--label',legacy.LABEL+'='+self.owner,'--network',net['name'],'--cpus','1','--memory','768m','--env-file',str(env),'--tmpfs','/var/lib/postgresql:rw,nosuid,nodev,size=512m',PG_IMAGE,'-c','max_connections=48','-c','shared_buffers=64MB'])
            self.probe()
        except Stop:pass
        except Exception:self.fail_no_raise('RESOURCE_SETUP_FAILED' if self.operation in ('network_create','container_create') else 'UNEXPECTED_EXCEPTION')
        finally:
            self.snapshot();self.persist()  # Evidence is durable before cleanup can remove PG.
            try:clean=self.owned.cleanup()
            except Exception:clean={'errors':['OWNED_CLEANUP_EXCEPTION'],'remaining_owned_resources':None,'removed':[]}
            private_removed=False
            if not clean['errors'] and clean['remaining_owned_resources']==0:
                try:
                    marker=self.private/'OWNER'
                    if self.private.is_symlink() or self.private.parent!=self.out or marker.is_symlink() or marker.read_text()!=self.owner:raise ValueError()
                    shutil.rmtree(self.private);private_removed=True
                except Exception:clean['errors'].append('PRIVATE_OWNER_CLEANUP_FAILED')
            self.report['cleanup']={'errors':clean['errors'],'remaining_owned_resources':clean['remaining_owned_resources'],'removed_count':len(clean.get('removed',[])),'private_inputs_removed':private_removed}
            if clean['errors'] or not private_removed:self.fail_no_raise('CLEANUP_NOT_PROVEN')
            elif self.report['first_failure'] is None:self.report['status']='PASS_SINGLE_PG_FIXTURE_ONLY'
            self.persist()
        return self.report
    def fail_no_raise(self,code):
        if self.report['first_failure'] is None:self.report['first_failure']={'operation':self.operation,'code':code,'message':MESSAGES[code],'event':None}
        self.report['status']='STOP';self.persist()
def main():
    p=argparse.ArgumentParser();p.add_argument('--out',required=True);p.add_argument('--execute',action='store_true');p.add_argument('--cycles',type=int,choices=(1,3),default=3);a=p.parse_args()
    out=Path(a.out).resolve();out.mkdir(mode=0o700,exist_ok=False)
    check=preflight();batch={'scope':'PG_FIXTURE_DEPENDENCY_ONLY','preflight':check,'cycles':[],'status':'PREFLIGHT_ONLY','full_image_or_application_test':False,'release_authorized':False}
    if a.execute and check['status']=='AVAILABLE':
        for i in range(a.cycles):
            result=Fixture(out/('boot-'+str(i+1))).run();batch['cycles'].append(result)
            if result['status']!='PASS_SINGLE_PG_FIXTURE_ONLY':break
        ok=len(batch['cycles'])==a.cycles and all(x['status']=='PASS_SINGLE_PG_FIXTURE_ONLY' for x in batch['cycles'])
        batch['status']='PASS_THREE_PG_FIXTURES_ONLY' if ok and a.cycles==3 else 'PASS_SINGLE_PG_FIXTURE_ONLY' if ok else 'STOP'
    elif check['status']!='AVAILABLE':batch['status']='BLOCKED_NO_RESOURCES_CREATED'
    legacy.put(out/'pg-fixture-batch.public.json',batch);print(json.dumps(batch,sort_keys=True));return 0 if batch['status'].startswith('PASS_') else 2
if __name__=='__main__':raise SystemExit(main())
