"""One admitted image/UI gate; owned resources only, never a deployment tool."""
from __future__ import annotations
import hashlib,json,os,re,secrets,shutil,signal,subprocess,sys,time
from pathlib import Path

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[1]
BRANCH='refs/heads/codex/padiflow-integration-thresholds-image-v1'
REPOSITORY='hadimulyautama/penggilingan-beras'
BASE='5be8b8f32caf401da7bbdbc060a56577b1aba240'
LABEL='hmu.threshold-gate.owner'
GIB=1024**3
class GateFailure(Exception):pass

def fixture_argv(operation):
    if operation not in ('inspect','prepare','check','smoke','replay'):raise GateFailure('HELPER_OPERATION')
    # Command launch keeps the verified /app working directory on sys.path.
    # An absolute script launch instead places /qa there, outside the app tree.
    return ['python','-c',"import runpy; runpy.run_path('/qa/fixture.py',run_name='__main__')",operation]

def safe_bootstrap_clue(raw):
    if not isinstance(raw,str):return {'error_type':'unclassified','error_code':'NO_SAFE_BOOTSTRAP_CLUE'}
    lines=raw.splitlines()
    for line in reversed(lines):
        if line == "ModuleNotFoundError: No module named 'app'":
            return {'error_type':'ModuleNotFoundError','error_code':'HELPER_APP_IMPORT_PATH'}
        if re.fullmatch(r'playwright\._impl\._errors\.(Error|TimeoutError):.*',line):return {'error_type':'PlaywrightError','error_code':'BROWSER_BOOTSTRAP_FAILED'}
        match=re.fullmatch(r'(ModuleNotFoundError|ImportError|SyntaxError|IndentationError|PermissionError):.*',line)
        if match:return {'error_type':match.group(1),'error_code':'HELPER_BOOTSTRAP_FAILED'}
    return {'error_type':'unclassified','error_code':'NO_SAFE_BOOTSTRAP_CLUE'}

def safe_http_facts(value):
    if not isinstance(value,list):return []
    result=[]
    for row in value[-12:]:
        if not isinstance(row,dict) or set(row)!={'path','status','method','at'}:continue
        if row['path'] not in ('root','login','settings','integration','return_form') or row['method'] not in ('GET','POST'):continue
        if type(row['status']) is not int or not 100<=row['status']<=599 or not isinstance(row['at'],str) or not re.fullmatch(r'[A-Za-z_]{1,64}',row['at']):continue
        result.append({k:row[k] for k in ('path','status','method','at')})
    return result

def safe_font_assets(value):
    bad={'available':False,'passed':False,'checked':0,'contexts':[]}
    if not isinstance(value,list) or not 1<=len(value)<=8:return bad
    result=[]
    for row in value:
        if not isinstance(row,dict) or set(row)!={'label','local_stylesheet','remote_links_absent','family_expected','loaded_weights'} or row.get('label') not in ('signed_in','return_form'):return bad
        if any(type(row.get(k)) is not bool for k in ('local_stylesheet','remote_links_absent','family_expected')):return bad
        weights=row.get('loaded_weights')
        if not isinstance(weights,list) or len(weights)>4 or any(type(w) is not int or w not in (400,500,600,700) for w in weights) or len(set(weights))!=len(weights):return bad
        result.append({'label':row['label'],'local_stylesheet':row['local_stylesheet'],'remote_links_absent':row['remote_links_absent'],'family_expected':row['family_expected'],'loaded_weights':list(weights)})
    passed=all(all(row[k] for k in ('local_stylesheet','remote_links_absent','family_expected')) and row['loaded_weights']==[400,500,600,700] for row in result)
    return {'available':True,'passed':passed,'checked':len(result),'contexts':result}

def safe_react_validation(value):
    unavailable={'available':False,'passed':False,'checked':0}
    fields={'viewport','commit_observed','response_status','response_kind','alert_visible','value_retained','passed'}
    if not isinstance(value,list) or len(value)>3:return unavailable
    rows=[];seen=set()
    for row in value:
        if not isinstance(row,dict) or set(row)!=fields:return unavailable
        width=row['viewport'];status=row['response_status']
        if type(width) is not int or width not in (1280,390,375) or width in seen:return unavailable
        if status is not None and (type(status) is not int or not 100<=status<=599):return unavailable
        if row['response_kind'] not in ('unobserved','json','html','other'):return unavailable
        if any(type(row[k]) is not bool for k in ('commit_observed','alert_visible','value_retained','passed')):return unavailable
        valid=row['commit_observed'] and status==422 and row['response_kind']=='json' and row['alert_visible'] and row['value_retained']
        if row['passed'] and not valid:return unavailable
        seen.add(width);rows.append(dict(row))
    return {'available':True,'passed':seen=={1280,390,375} and all(r['passed'] for r in rows),'checked':len(rows),'contexts':rows}

def safe_return_operator(value):
    # The emitted shape is also used on nonzero browser exit before cleanup.
    unavailable={'available':False,'failure':'RECEIPT_SHAPE'}
    if not isinstance(value,dict) or type(value.get('version')) is not int or value.get('version')!=1 or value.get('mode')!='desktop_viewport_nojs' or value.get('stock_proof')!='requires_canonical_check':return unavailable
    out={'available':True,'version':1,'mode':'desktop_viewport_nojs','stock_proof':'requires_canonical_check'}
    for k in ('passed','url_contract','response_html','visible_message'):
        if type(value.get(k)) is not bool:return unavailable
        out[k]=value[k]
    for k,cap in [('wheel_count',10),('post_request_count',10),('post_response_count',10)]:
        v=value.get(k)
        if type(v) is not int or not 0<=v<=cap:return unavailable
        out[k]=v
    v=value.get('response_status')
    if v is not None and (type(v) is not int or not 100<=v<=599):return unavailable
    out['response_status']=v;failure=value.get('failure')
    allowed=('ROUTE','AMOUNT','WHEEL_LIMIT','WHEEL_NO_PROGRESS','HIDDEN_TARGET','OBSCURED_TARGET','LAYOUT_MOVING','FORM_INVALID','FOCUS','VALUE','RESPONSE','POST_COUNT','TIMEOUT','WHEEL_UNSUPPORTED','STATE_UNAVAILABLE','OTHER')
    if failure is not None and failure not in allowed:return unavailable
    out['failure']=failure;rows=value.get('snapshots')
    if not isinstance(rows,list) or len(rows)>48:return unavailable
    out['snapshots']=[]
    stages=('anchor_ready','anchor_clicked','quantity_ready','quantity_clicked','quantity_typed','submit_ready','submit_clicked','response','message','after_submit','wheel_anchor','wheel_quantity','wheel_submit')
    bools=('isi_present','isi_auto','wheel_inside','target_inside','target_hit','enabled','form_valid','owner_ok','value_ok','input_focused')
    scalars=('scroll','scroll_height','client_height','window_x','window_y','visual_x','visual_y')
    def number(v):return v is None or type(v) in (int,float) and -100000<=v<=100000
    for index,row in enumerate(rows,1):
        if not isinstance(row,dict) or type(row.get('ordinal')) is not int or row['ordinal']!=index or row.get('stage') not in stages:return unavailable
        state=row.get('state')
        if not isinstance(state,dict) or state.get('kind') not in ('anchor','quantity','submit') or state.get('focus') not in ('quantity','submit','textarea','body','other'):return unavailable
        if not set(('kind','focus','count')+bools+scalars+('clip','target','panel','wheel_point'))<=set(state):return unavailable
        if type(state.get('count')) is not int or not 0<=state['count']<=10 or any(type(state.get(k)) is not bool for k in bools) or any(not number(state.get(k)) for k in scalars):return unavailable
        clean={k:state[k] for k in ('kind','focus','count')+bools+scalars}
        for key,keys in [('clip',('x','y','w','h')),('target',('x','y','w','h')),('panel',('x','y','w','h')),('wheel_point',('x','y'))]:
            rect=state.get(key)
            if rect is not None and (not isinstance(rect,dict) or set(rect)!=set(keys) or any(v is None or not number(v) for v in rect.values())):return unavailable
            clean[key]=dict(rect) if rect else None
        out['snapshots'].append({'ordinal':index,'stage':row['stage'],'state':clean})
    if out['passed']:
        steps=[r['stage'] for r in out['snapshots'] if not r['stage'].startswith('wheel_')]
        if steps!=['anchor_ready','anchor_clicked','quantity_ready','quantity_clicked','quantity_typed','submit_ready','submit_clicked','after_submit']:return unavailable
        before=next(r['state'] for r in out['snapshots'] if r['stage']=='submit_ready')
        if not all(before[k] for k in ('target_inside','target_hit','enabled','form_valid','owner_ok','value_ok')):return unavailable
    if out['passed'] and (out['failure'] is not None or not all(out[k] for k in ('url_contract','response_html','visible_message')) or out['response_status']!=200 or out['post_request_count']!=1 or out['post_response_count']!=1):return unavailable
    return out

def safe_login_boundaries(value):
    if not isinstance(value,list):return []
    result=[]
    booleans=('state_available','at_login','signed_in_context','username_present','password_present','csrf_field_present','nonce_markup_present','nonce_cookie_present','nonce_matches_markup','form_valid','submit_disabled','session_alert_present')
    for row in value[-12:]:
        if not isinstance(row,dict) or row.get('at') not in ('before_submit','after_click','after_wait'):continue
        if set(row)=={'at','state_available'} and row['state_available'] is False:result.append(dict(row));continue
        if set(row)!=set(booleans)|{'at','form_count'} or any(type(row[k]) is not bool for k in booleans):continue
        if type(row['form_count']) is not int or not 0<=row['form_count']<=2:continue
        result.append({k:row[k] for k in ('at','form_count')+booleans})
    return result

def safe_login_events(value):
    if not isinstance(value,list):return []
    return [dict(row) for row in value[-12:] if isinstance(row,dict) and set(row)=={'event','at'} and row['event'] in ('started','failed') and isinstance(row['at'],str) and re.fullmatch(r'[A-Za-z_]{1,64}',row['at'])]

def safe_blocked_categories(value):
    labels=('origin_navigation_blocked','origin_asset_blocked','origin_other_blocked')
    if not isinstance(value,list):return {k:0 for k in labels}
    return {k:sum(x==k for x in value[-64:] if isinstance(x,str)) for k in labels}

def valid_id(value):
    return isinstance(value,str) and re.fullmatch(r'sha256:[0-9a-f]{64}',value) is not None

def check_loaded_id(image,expected):
    if not image or not valid_id(expected) or image.get('Id')!=expected:raise GateFailure('LOADED_IMAGE_ID')

def canonical_repository(value):
    if not isinstance(value,str) or value in ('','<none>') or '@' in value:return None
    parts=value.split('/')
    if parts[0] in ('index.docker.io','registry-1.docker.io'):parts[0]='docker.io'
    if len(parts)==1:parts=['docker.io','library',parts[0]]
    elif '.' not in parts[0] and ':' not in parts[0] and parts[0]!='localhost':parts=['docker.io',*parts]
    if parts[0]=='docker.io' and len(parts)==2:parts.insert(1,'library')
    return '/'.join(parts)

def pinned_reference(value):
    if not isinstance(value,str) or value.count('@')!=1:raise GateFailure('IMAGE_PIN_SHAPE')
    repo,digest=value.split('@')
    if not valid_id(digest):raise GateFailure('IMAGE_PIN_SHAPE')
    if repo.rfind(':')>repo.rfind('/'):repo=repo.rsplit(':',1)[0]
    repo=canonical_repository(repo)
    if repo is None:raise GateFailure('IMAGE_PIN_SHAPE')
    return repo,digest

def same_pinned_reference(value,expected):
    try:return pinned_reference(value)==pinned_reference(expected)
    except GateFailure:return False

def pinned_inventory_id(raw,reference):
    repo,digest=pinned_reference(reference);ids=set()
    for line in raw.splitlines():
        try:row=json.loads(line)
        except (ValueError,TypeError):raise GateFailure('IMAGE_INVENTORY_SHAPE') from None
        if not isinstance(row,dict) or any(not isinstance(row.get(k),str) for k in ('Repository','Digest','ID')):raise GateFailure('IMAGE_INVENTORY_SHAPE')
        if canonical_repository(row['Repository'])==repo and row['Digest']==digest:
            if not valid_id(row['ID']):raise GateFailure('IMAGE_INVENTORY_ID')
            ids.add(row['ID'])
    if len(ids)>1:raise GateFailure('IMAGE_INVENTORY_AMBIGUOUS')
    return next(iter(ids)) if ids else None

def validate_inputs(env):
    for key,value in [('GITHUB_EVENT_NAME','workflow_dispatch'),('GITHUB_REF',BRANCH),('GITHUB_REPOSITORY',REPOSITORY),('RUNNER_OS','Linux'),('RUNNER_ARCH','X64'),('RUNNER_ENVIRONMENT','github-hosted'),('GITHUB_RUN_ATTEMPT','1')]:
        if env.get(key)!=value:raise GateFailure('INPUT_CONTEXT')
    if not re.fullmatch(r'[0-9a-f]{40}',env.get('PF_GATE_EXPECTED_HEAD','')) or env.get('GITHUB_SHA')!=env['PF_GATE_EXPECTED_HEAD']:raise GateFailure('INPUT_HEAD')
    if not env.get('GITHUB_RUN_ID','').isdigit():raise GateFailure('INPUT_RUN')

def validate_event(event):
    repo=event.get('repository',{})
    if repo.get('private') is not False or repo.get('full_name')!=REPOSITORY or event.get('inputs',{}).get('cakupan')!='rilis':raise GateFailure('EVENT_SCOPE_OR_COST')

def relative_file(root,name):
    p=Path(name)
    if p.is_absolute() or not p.parts or str(p)!=name or '\\' in name or any(v in ('.','..','') for v in p.parts):raise GateFailure('SOURCE_PATH')
    target=root/p
    if any((root/Path(*p.parts[:i])).is_symlink() for i in range(1,len(p.parts)+1)) or not target.is_file() or not target.resolve().is_relative_to(root.resolve()):raise GateFailure('SOURCE_PATH')
    return target

def verify_sources(root,manifest):
    seen=set()
    for row in manifest['files']:
        if row['path'] in seen:raise GateFailure('SOURCE_DUPLICATE')
        seen.add(row['path']);p=relative_file(root,row['path'])
        if hashlib.sha256(p.read_bytes()).hexdigest()!=row['sha256'] or (p.stat().st_mode&0o777)!=int(row['mode'],8):raise GateFailure('SOURCE_HASH_MODE')
    if len(seen)!=2226:raise GateFailure('SOURCE_COUNT')
    return seen

def timeout_for(deadline,cap,minimum=1,reserve=120):
    available=deadline-time.time()-reserve
    if available<minimum:raise GateFailure('BUDGET_EXHAUSTED')
    return min(cap,available)

def check_resources(row):
    keys={'memory_limit','memory_peak','cpu_usage','cpu_user','cpu_system','oom','oom_kill'}
    if not isinstance(row,dict) or set(row)!=keys or any(type(v) is not int or v<0 for v in row.values()):raise GateFailure('RESOURCE_SHAPE')
    if row['memory_limit']!=2*GIB or row['memory_peak']>row['memory_limit'] or row['oom'] or row['oom_kill']:raise GateFailure('RESOURCE_SCOPE_OR_OOM')

class Gate:
    def __init__(self):
        self.out=Path(os.environ['PF_GATE_OUT']).resolve();temp=Path(os.environ['RUNNER_TEMP']).resolve()
        if not self.out.is_relative_to(temp) or self.out==temp or not self.out.name.startswith('pf-thresholds-'):raise GateFailure('OUTPUT_SCOPE')
        self.out.mkdir(mode=0o700,parents=True,exist_ok=True);self.state_path=self.out/'state.json';self.manifest=json.loads((HERE/'source-manifest.json').read_text())
        self.state=json.loads(self.state_path.read_text()) if self.state_path.exists() else None
        self.cleaning=False;self.phase='initial';self.sample_memory=0;self.sample_cpu=0.0
    def save(self):
        f=self.state_path.with_suffix('.new');f.write_text(json.dumps(self.state));f.chmod(0o600);f.replace(self.state_path)
    def disk(self):
        free=shutil.disk_usage(self.out).free
        if free<4*GIB or self.state and self.state['initial_free']-free>20*GIB:raise GateFailure('DISK_RESERVE')
    def cmd(self,args,cap=30,*,allow=False,log=None):
        timeout=timeout_for(self.state['deadline'],cap,reserve=0 if self.cleaning else 120) if self.state else cap
        if log:
            path=self.out/(log+'.log')
            with path.open('wb') as stream:
                p=subprocess.Popen(args,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
                end=time.monotonic()+timeout
                try:
                    while p.poll() is None:
                        self.disk()
                        if path.stat().st_size>16*1024*1024:raise GateFailure('LOG_BOUND')
                        if time.monotonic()>end:raise GateFailure('COMMAND_TIMEOUT')
                        time.sleep(.3)
                except BaseException:
                    os.killpg(p.pid,signal.SIGTERM)
                    try:p.wait(timeout=5)
                    except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()
                    raise
                value=''
        else:
            try:p=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=timeout)
            except subprocess.TimeoutExpired:raise GateFailure('COMMAND_TIMEOUT') from None
            if len(p.stdout)+len(p.stderr)>2*1024*1024:raise GateFailure('OUTPUT_BOUND')
            value=p.stdout.strip()
        if p.returncode and not allow:
            safe={'operation_phase':self.phase,'exit_code':p.returncode}
            if log:
                with path.open('rb') as stream:
                    stream.seek(max(0,path.stat().st_size-16384));tail=stream.read(16384).decode('utf-8',errors='replace')
                safe.update(safe_bootstrap_clue(tail))
            else:safe.update(safe_bootstrap_clue(p.stderr))
            self.emit('command_failure',safe)
            raise GateFailure('COMMAND_FAILED')
        return p.returncode,value
    def docker(self,*args,**kwargs):return self.cmd(['docker',*args],**kwargs)
    def metadata(self,kind,name):
        # Digest identity comes from a complete successful inventory, never a
        # tag-oriented positional filter. Keep inspect/daemon failures distinct.
        if kind=='image' and '@' in name:
            if name not in (self.manifest['buildkit_image'],self.manifest['postgres_image']):raise GateFailure('IMAGE_REFERENCE_SCOPE')
            _,raw=self.docker('image','ls','--all','--digests','--no-trunc','--format','{{json .}}')
            identity=pinned_inventory_id(raw,name)
            repo,digest=pinned_reference(name);rows=[json.loads(line) for line in raw.splitlines()]
            rows=[row for row in rows if canonical_repository(row['Repository'])==repo]
            observed=sorted(set(row['Digest'] for row in rows if valid_id(row['Digest'])))[:8]
            self.emit('pinned_catalog_probe',dict(reference_family='postgres' if name==self.manifest['postgres_image'] else 'buildkit',expected_digest=digest,repository_rows=len(rows),observed_repository_digests=observed,selected_image_id=identity))
            if identity is None:return None
            _,raw=self.docker('image','inspect',identity);data=json.loads(raw)
            if len(data)!=1 or data[0].get('Id')!=identity:raise GateFailure('IMAGE_INVENTORY_INSPECT_ID')
            return data[0]
        if kind=='image':args=['image','ls','--quiet','--no-trunc',name]
        elif kind=='container':args=['container','ls','--all','--quiet','--no-trunc','--filter','name=^/'+re.escape(name)+'$']
        elif kind=='network':args=['network','ls','--quiet','--no-trunc','--filter','name=^'+re.escape(name)+'$']
        else:raise GateFailure('INSPECT_KIND')
        _,found=self.docker(*args)
        if not found:return None
        _,value=self.docker(kind,'inspect',name)
        data=json.loads(value)
        if len(data)!=1:raise GateFailure('INSPECT_SHAPE')
        return data[0]
    def preflight(self):
        if self.state is not None:raise GateFailure('PREFLIGHT_ALREADY_EXISTS')
        validate_inputs(os.environ);validate_event(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()));verify_sources(REPO,self.manifest)
        if self.cmd(['git','rev-parse','HEAD'])[1]!=os.environ['PF_GATE_EXPECTED_HEAD']:raise GateFailure('CHECKOUT_HEAD')
        remote=self.cmd(['git','ls-remote','--heads','origin','main'],cap=30)[1].split()
        if remote!=[BASE,'refs/heads/main']:raise GateFailure('MAIN_MOVED')
        self.docker('info','--format','{{.ServerVersion}}');self.docker('buildx','version')
        free=shutil.disk_usage(self.out).free
        if free<24*GIB:raise GateFailure('DISK_INITIAL_MINIMUM')
        owner='pf-thr-'+os.environ['GITHUB_RUN_ID']+'-'+os.environ['GITHUB_RUN_ATTEMPT']+'-'+secrets.token_hex(8)
        self.state=dict(owner=owner,deadline=time.time()+3600,initial_free=free,head=os.environ['GITHUB_SHA'],tree=self.cmd(['git','rev-parse','HEAD^{tree}'])[1],containers=[],networks=[],images=[],builder=None,results=[],passed=False)
        self.save();self.emit('preflight',dict(source_files=len(self.manifest['files']),initial_free_bytes=free,head=self.state['head'],tree=self.state['tree']))
    def emit(self,phase,data):
        # Never emit subprocess output, environment, URLs with credentials, or exceptions.
        safe={'phase':phase,**data};print(json.dumps(safe,separators=(',',':')),flush=True)
        if self.state:self.state['results'].append(safe);self.save()
    def reserve(self,kind,name):
        if not name.startswith(self.state['owner']+'-'):raise GateFailure('OWNER_NAME')
        self.state[kind].append(name);self.save()
    def build(self):
        context=self.out/'context';context.mkdir()
        for row in self.manifest['files']:
            target=context/row['path'];target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(relative_file(REPO,row['path']),target)
        self.track_pinned_pull(self.manifest['buildkit_image'])
        builder=self.state['owner']+'-builder';self.state['builder']=builder;self.save()
        self.docker('buildx','create','--name',builder,'--driver','docker-container','--driver-opt','image='+self.manifest['buildkit_image'],'--driver-opt','memory=8g','--driver-opt','memory-swap=8g')
        self.phase='build_candidate';tag=self.state['owner']+'-candidate'
        if self.metadata('image',tag):raise GateFailure('IMAGE_TAG_EXISTS')
        iid=self.out/'candidate.iid'
        app_record={'ref':tag,'id':None,'iid':'candidate.iid'};self.state['images'].append(app_record);self.save()
        self.docker('buildx','build','--builder',builder,'--platform','linux/amd64','--target','pf_giling_sosoh','--load','--iidfile',str(iid),'--build-arg','RAILWAY_GIT_COMMIT_SHA='+self.state['head'],'-t',tag,str(context),cap=2400,log='candidate-build')
        image=self.metadata('image',tag);expected=iid.read_text().strip()
        check_loaded_id(image,expected)
        config=image['Config'];flags=dict(v.split('=',1) for v in config.get('Env',[]) if '=' in v)
        if config['Entrypoint']!=['/entrypoint.sh'] or config['Cmd']!=['python','-m','app.server'] or any(flags.get(k)!='0' for k in ['PADIFLOW_TICKET_THRESHOLDS','PADIFLOW_RETUR_SUPPLIER_LOCAL']):raise GateFailure('IMAGE_RECIPE')
        self.state['app_image']=expected;app_record['id']=expected;self.save()
        timeout_for(self.state['deadline'],1,minimum=800)
        self.phase='build_browser';tag=self.state['owner']+'-browser';iid=self.out/'browser.iid'
        if self.metadata('image',tag):raise GateFailure('IMAGE_TAG_EXISTS')
        browser_record={'ref':tag,'id':None,'iid':'browser.iid'};self.state['images'].append(browser_record);self.save()
        self.docker('buildx','build','--builder',builder,'--platform','linux/amd64','--load','--iidfile',str(iid),'-f',str(HERE/'qa.Dockerfile'),'-t',tag,str(HERE),cap=300,log='browser-build')
        image=self.metadata('image',tag);expected=iid.read_text().strip()
        check_loaded_id(image,expected)
        if image['Config'].get('User')!='pwuser':raise GateFailure('BROWSER_IMAGE_ID_USER')
        self.state['browser_image']=expected;browser_record['id']=expected;self.save()
        self.docker('buildx','rm','--force',builder);self.state['builder']=None;self.save()
        self.emit('images_loaded',dict(candidate=self.state['app_image'],browser=self.state['browser_image'],historical_rollback_image=False))
    def container(self,name,image,args=(),env=None,alias=None,mounts=(),daemon=False,memory='2g',tmpfs=()):
        if self.metadata('container',name):raise GateFailure('CONTAINER_EXISTS')
        self.reserve('containers',name)
        cmd=['run','--name',name,'--label',LABEL+'='+self.state['owner'],'--network',self.state['network'],'--memory',memory,'--memory-swap',memory,'--cpus','2','--init']
        if daemon:cmd+=['--detach']
        if alias:cmd+=['--network-alias',alias]
        if env:cmd+=['--env-file',str(env)]
        for target in tmpfs:cmd+=['--tmpfs',target]
        for source,target,readonly in mounts:cmd+=['--mount',f'type=bind,src={source},dst={target}'+(',readonly' if readonly else '')]
        cmd+=[image,*args]
        self.docker(*cmd,cap=90 if daemon else 240,log=None if daemon else name)
        value=self.metadata('container',name)
        if not value or value['Image']!=image or value['Config']['Labels'].get(LABEL)!=self.state['owner']:raise GateFailure('CONTAINER_IMAGE_OWNER')
        return name
    def env_file(self,name,values):
        p=self.out/(name+'.env');p.write_text(''.join(k+'='+str(v)+'\n' for k,v in values.items()));p.chmod(0o600);return p
    def track_pinned_pull(self,ref):
        if ref not in (self.manifest['buildkit_image'],self.manifest['postgres_image']) or '@sha256:' not in ref:raise GateFailure('PULL_SCOPE')
        if self.metadata('image',ref) is None:
            self.state['images'].append({'ref':ref,'id':None,'source_digest':ref.split('@',1)[1]});self.save()
    def pull_pg(self):
        ref=self.manifest['postgres_image'];self.track_pinned_pull(ref)
        self.docker('pull','--platform','linux/amd64',ref,cap=180,log='postgres-pull')
        image=self.metadata('image',ref)
        digest_ok=bool(image and any(same_pinned_reference(v,ref) for v in image.get('RepoDigests',[])))
        self.emit('postgres_identity_probe',dict(present=bool(image),image_id=image['Id'] if image and valid_id(image.get('Id')) else None,architecture=image.get('Architecture') if image and image.get('Architecture') in ('amd64','arm64') else 'unknown',os=image.get('Os') if image and image.get('Os') in ('linux','windows') else 'unknown',pinned_repository_digest_match=digest_ok))
        if not image:raise GateFailure('POSTGRES_IMAGE_ABSENT')
        if image.get('Architecture')!='amd64' or image.get('Os')!='linux':raise GateFailure('POSTGRES_PLATFORM')
        if not digest_ok:raise GateFailure('POSTGRES_DIGEST')
        for record in self.state['images']:
            if record['ref']==ref:record['id']=image['Id'];self.save()
        return image['Id']
    def health(self,container):
        end=time.monotonic()+90
        code="import http.client; c=http.client.HTTPConnection('127.0.0.1',9000,timeout=2);c.request('GET','/health');r=c.getresponse();assert r.status==200;print('ready')"
        while time.monotonic()<end:
            meta=self.metadata('container',container)
            if not meta or not meta['State']['Running']:raise GateFailure('APP_EXITED')
            status,value=self.docker('exec',container,'python','-c',code,allow=True,cap=5)
            if status==0 and value=='ready':return
            time.sleep(.5)
        raise GateFailure('APP_READINESS')
    def sample(self,container):
        code="import json;from pathlib import Path;p=Path('/sys/fs/cgroup');assert Path('/proc/self/cgroup').read_text().strip()=='0::/';d=lambda n:dict(x.split() for x in (p/n).read_text().splitlines());c=d('cpu.stat');e=d('memory.events');print(json.dumps(dict(memory_limit=int((p/'memory.max').read_text()),memory_peak=int((p/'memory.peak').read_text()),cpu_usage=int(c['usage_usec']),cpu_user=int(c['user_usec']),cpu_system=int(c['system_usec']),oom=int(e['oom']),oom_kill=int(e['oom_kill']))))"
        _,value=self.docker('exec',container,'python','-c',code,cap=10)
        row=json.loads(value);check_resources(row)
        self.sample_memory=max(self.sample_memory,row['memory_peak']);self.sample_cpu=max(self.sample_cpu,row['cpu_usage'])
        self.emit('container_resources',dict(owned_container=container,**row))
    def application(self,co,env,outdir,floor=False):
        name=self.state['owner']+'-app-'+str(co)+('-floor' if floor else '-active')
        self.container(name,self.state['app_image'],env=env,alias='app.test',mounts=[(HERE,'/qa',True),(outdir,'/out',False)],daemon=True)
        self.health(name);self.sample(name);return name
    def helper(self,container,op):
        self.docker('exec',container,*fixture_argv(op),cap=60,log=op+'-'+container)
    def browser(self,co,outdir,floor=False):
        name=self.state['owner']+'-ui-'+str(co)+('-floor' if floor else '-active')
        env=self.env_file('browser-'+str(co),dict(QA_COMPANY=co,PF_QA_BROWSER='webkit',PF_GATE_FLOOR='1' if floor else '0'))
        self.container(name,self.state['browser_image'],args=['python','/qa/browser.py'],env=env,mounts=[(HERE,'/qa',True),(outdir,'/out',False)])
        p=outdir/'evidence'/('BROWSER-'+str(co)+('-floor' if floor else '')+'.json');receipt=json.loads(p.read_text())
        if not receipt['passed']:raise GateFailure('BROWSER_ASSERTION')
        fonts=safe_font_assets(receipt.get('font_assets'))
        if not fonts['passed'] or fonts['checked']!=(1 if floor else 5):raise GateFailure('LOCAL_FONT_RECEIPT')
        if not floor:
            react=safe_react_validation(receipt.get('react_validation'))
            if not react['passed'] or react['checked']!=3:raise GateFailure('REACT_VALIDATION_RECEIPT')
            operator=safe_return_operator(receipt.get('return_operator'))
            if not operator.get('available') or not operator.get('passed'):raise GateFailure('RETURN_OPERATOR_RECEIPT')
        return len(receipt['cases'])
    def remove_container(self,name):
        meta=self.metadata('container',name)
        if meta:
            if meta['Config']['Labels'].get(LABEL)!=self.state['owner']:raise GateFailure('CLEANUP_OWNER')
            if meta['State']['Running']:self.docker('stop','--time','25',name,cap=35)
            self.docker('rm','-v',name)
    def run(self):
        if not self.state:raise GateFailure('PREFLIGHT_MISSING')
        if self.state.get('started'):raise GateFailure('DUPLICATE_RUN')
        self.state['started']=True;self.save()
        validate_inputs(os.environ);validate_event(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text()));verify_sources(REPO,self.manifest)
        self.phase='postgres_identity_prebuild';postgres_image=self.pull_pg()
        self.build()
        network=self.state['owner']+'-net'
        if self.metadata('network',network):raise GateFailure('NETWORK_EXISTS')
        self.reserve('networks',network);self.docker('network','create','--internal','--label',LABEL+'='+self.state['owner'],network);self.state['network']=network;self.save()
        self.phase='postgres';password=secrets.token_hex(24);pg_env=self.env_file('postgres',{'POSTGRES_USER':'fixture','POSTGRES_PASSWORD':password,'POSTGRES_DB':'postgres','PGDATA':'/var/lib/postgresql/18/docker'})
        pg=self.state['owner']+'-pg';self.container(pg,postgres_image,env=pg_env,alias='db',daemon=True,memory='1g',tmpfs=['/var/lib/postgresql:rw,size=1073741824'])
        self.phase='postgres_readiness'
        ready=False
        for readiness_attempt in range(90):
            # The official entrypoint's temporary init server is socket-only.
            # Require the final TCP listener before the version query.
            code,_=self.docker('exec',pg,'pg_isready','-h','127.0.0.1','-U','fixture','-d','postgres',allow=True,cap=3)
            if code==0:ready=True;break
            time.sleep(.5)
        if not ready:raise GateFailure('POSTGRES_READINESS')
        self.phase='postgres_version'
        _,version=self.docker('exec',pg,'psql','-X','-At','-U','fixture','-d','postgres','-c',"SELECT current_setting('server_version_num')")
        if version!='180006':raise GateFailure('POSTGRES_VERSION')
        self.emit('postgres_ready',dict(transport='tcp_loopback',attempts=readiness_attempt+1,server_version_num=180006))
        self.phase='image_identity'
        identity=self.out/'identity';identity.mkdir();identity.chmod(0o777)
        name=self.state['owner']+'-identity';self.container(name,self.state['app_image'],args=fixture_argv('inspect'),env=self.env_file('identity',{'PF_GATE_HEAD':self.state['head'],'LAYANAN':'timbangan'}),mounts=[(HERE,'/qa',True),(identity,'/out',False)])
        inspect=json.loads((identity/'inspect.json').read_text())
        if not inspect['passed']:raise GateFailure('IMAGE_CONTENTS')
        self.emit('image_identity',dict(python=inspect['python'],binaries=inspect['binaries'],commit=inspect['commit']))
        for co in (141,142):
            self.phase='company_'+str(co);timeout_for(self.state['deadline'],1,minimum=400)
            dbname='uji_pf_'+self.state['owner'].replace('-','_')+'_'+str(co)
            self.docker('exec',pg,'psql','-X','-v','ON_ERROR_STOP=1','-U','fixture','-d','postgres','-c','CREATE DATABASE "'+dbname+'"')
            room=secrets.token_hex(16);room=room[:8]+'-'+room[8:12]+'-'+room[12:16]+'-'+room[16:20]+'-'+room[20:]
            folder=self.out/str(co);folder.mkdir();folder.chmod(0o777);(folder/'evidence').mkdir();(folder/'evidence').chmod(0o777)
            values=dict(DATABASE_URL=f'postgresql+asyncpg://fixture:{password}@db:5432/{dbname}',SECRET_KEY=secrets.token_urlsafe(48),QA_COMPANY=co,QA_ROOM_HINT=room,APP_TIMEZONE='Asia/Jakarta',PORT='9000',WEB_CONCURRENCY='1',HMU_SESI_LAMA_SAMPAI='0',PRODUKSI_API_URL='',CONSOLE_WEBSITE_URL='',INTERNAL_API_TOKEN='',PADIFLOW_TICKET_THRESHOLDS='1',PADIFLOW_RETUR_SUPPLIER_LOCAL='1')
            self.phase='prepare_'+str(co)
            prep=self.state['owner']+'-prepare-'+str(co);schema_env=self.env_file('schema-'+str(co),values)
            self.container(prep,self.state['app_image'],args=fixture_argv('prepare'),env=schema_env,mounts=[(HERE,'/qa',True),(folder,'/out',False)])
            context=json.loads((folder/'context.json').read_text())
            if context['company']!=co or context['ruang_id']!=room:raise GateFailure('FIXTURE_SCOPE')
            values.update(HMU_COMPANY_ID=str(co),HMU_RUANG_DATA=room)
            (folder/'READY.json').write_text(json.dumps(dict(url='http://app.test:9000',oid=context['oid'],iid=context['iid'])))
            self.phase='startup_active_'+str(co)
            active=self.application(co,self.env_file('active-'+str(co),values),folder)
            self.phase='browser_active_'+str(co);cases=self.browser(co,folder)
            self.phase='canonical_smoke_'+str(co);self.helper(active,'check');self.emit('return_operator_canonical_check',dict(company=co,passed=True,method='existing_before_ui_fingerprint',stock_writer_unchanged=True));self.helper(active,'smoke');self.sample(active);self.remove_container(active)
            values.update(PADIFLOW_TICKET_THRESHOLDS='0',PADIFLOW_RETUR_SUPPLIER_LOCAL='0')
            self.phase='startup_floor_'+str(co)
            floor=self.application(co,self.env_file('floor-'+str(co),values),folder,True)
            self.phase='restart_replay_'+str(co);self.helper(floor,'replay')
            self.phase='browser_floor_'+str(co);floor_cases=self.browser(co,folder,True);self.sample(floor);self.remove_container(floor)
            self.emit('company_complete',dict(company=co,browser_assertion_groups=cases+floor_cases,canonical_smoke=True,restart_replay_unchanged=True,rollback='same-compatible-image-flags-off-schema-retained'))
        self.emit('resources',dict(kernel_memory_peak_max_bytes=self.sample_memory,cpu_usage_max_usec=self.sample_cpu,method='owned cgroup-v2 memory.peak plus cumulative cpu.stat and zero OOM; not production capacity'))
        self.state['run_complete']=True;self.save()
    def cleanup(self):
        if not self.state:return True
        # Cleanup reserve remains usable after active deadline, without widening ownership.
        self.cleaning=True
        self.state['deadline']=max(self.state['deadline'],time.time()+180);self.save();errors=[]
        for name in reversed(self.state['containers']):
            try:self.remove_container(name)
            except Exception:errors.append('container')
        for name in reversed(self.state['networks']):
            try:
                meta=self.metadata('network',name)
                if meta:
                    if meta.get('Labels',{}).get(LABEL)!=self.state['owner']:raise GateFailure('CLEANUP_OWNER')
                    self.docker('network','rm',name)
            except Exception:errors.append('network')
        if self.state.get('builder'):
            try:self.docker('buildx','rm','--force',self.state['builder']);self.state['builder']=None
            except Exception:errors.append('builder')
        for image in reversed(self.state['images']):
            try:
                meta=self.metadata('image',image['ref'])
                if meta:
                    expected=image['id']
                    if expected is None and image.get('iid'):
                        iid=self.out/image['iid'];expected=iid.read_text().strip() if iid.is_file() else None
                    if expected is None and image.get('source_digest'):
                        pinned=image['source_digest']
                        if image['ref'] not in (self.manifest['buildkit_image'],self.manifest['postgres_image']) or not any(v.endswith('@'+pinned) for v in meta.get('RepoDigests',[])):raise GateFailure('CLEANUP_IMAGE_DIGEST')
                        expected=meta['Id']
                    if not valid_id(expected) or meta['Id']!=expected:raise GateFailure('CLEANUP_IMAGE_ID')
                    remove_ref=image['ref']
                    if '@' in remove_ref:
                        refs=sorted(v for v in meta.get('RepoDigests',[]) if same_pinned_reference(v,remove_ref))
                        if not refs:raise GateFailure('CLEANUP_IMAGE_DIGEST')
                        remove_ref=refs[0]
                    self.docker('image','rm',remove_ref)
                    if self.metadata('image',image['ref']) is not None:raise GateFailure('CLEANUP_IMAGE_REMAINS')
            except Exception:errors.append('image')
        # Private logs/screenshots/env/context are not uploaded; remove only our directory's children.
        for child in self.out.iterdir():
            if child.name in ('state.json','result.json'):continue
            try:
                if child.is_symlink() or not child.resolve().is_relative_to(self.out):raise GateFailure('CLEANUP_PATH')
                if child.is_dir():shutil.rmtree(child)
                else:child.unlink()
            except Exception:errors.append('file')
        self.state['cleanup_ok']=not errors;self.save();self.emit('cleanup',dict(ok=not errors,error_categories=sorted(set(errors))))
        return not errors
    def diagnostics(self):
        # Persist only fixed-schema safe failure clues before private files vanish.
        for co in (141,142):
            folder=self.out/str(co)
            prepared=self.state['owner']+'-prepare-'+str(co)
            if prepared in self.state.get('containers',[]) and not (folder/'prepare-result.json').is_file():
                p=self.out/(prepared+'.log')
                present=p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(self.out.resolve())
                safe={'company':co,'operation':'prepare','result_missing':True,'owned_log_present':present}
                if present:
                    with p.open('rb') as stream:
                        stream.seek(max(0,p.stat().st_size-16384));raw=stream.read(16384).decode('utf-8',errors='replace')
                    safe.update(safe_bootstrap_clue(raw))
                self.emit('bootstrap_diagnostic',safe)
            for op in ('prepare','check','smoke','replay'):
                p=folder/(op+'-result.json')
                if p.is_file():
                    value=json.loads(p.read_text());safe={'company':co,'operation':op}
                    if type(value.get('passed')) is bool:safe['passed']=value['passed']
                    for key in ('error_type','error_code'):
                        text=value.get(key)
                        if isinstance(text,str) and re.fullmatch(r'[A-Za-z_]{1,64}',text):safe[key]=text
                    self.emit('helper_diagnostic',safe)
            for suffix in ('','-floor'):
                p=folder/'evidence'/('BROWSER-'+str(co)+suffix+'.json')
                if p.is_file():
                    value=json.loads(p.read_text());safe={'company':co,'floor':bool(suffix)}
                    if type(value.get('passed')) is bool:safe['passed']=value['passed']
                    for key in ('failure_type','failed_step'):
                        text=value.get(key)
                        if isinstance(text,str) and re.fullmatch(r'[A-Za-z_]{1,64}',text):safe[key]=text
                    safe['completed_assertion_groups']=len(value.get('cases',[]));safe['http_facts']=safe_http_facts(value.get('http_facts'));safe['login_boundaries']=safe_login_boundaries(value.get('login_boundaries'));safe['login_request_events']=safe_login_events(value.get('login_request_events'));safe['blocked_categories']=safe_blocked_categories(value.get('external_requests_blocked'));safe['return_operator']=safe_return_operator(value.get('return_operator'));safe['font_assets']=safe_font_assets(value.get('font_assets'));safe['react_validation']=safe_react_validation(value.get('react_validation'));self.emit('browser_diagnostic',safe)
    def finish(self,success):
        result=dict(passed=bool(success and self.state and self.state.get('run_complete') and self.state.get('cleanup_ok')),phase=self.phase,head=self.state['head'] if self.state else None,results=self.state['results'] if self.state else [],new_protocol_activated=False,production=False)
        (self.out/'result.json').write_text(json.dumps(result,indent=2));print('THRESHOLDS_IMAGE_RECEIPT '+json.dumps(result,separators=(',',':')))
        summary=os.environ.get('GITHUB_STEP_SUMMARY')
        if summary:
            with open(summary,'a') as f:f.write('### Integration thresholds image gate\n\n```json\n'+json.dumps(result,indent=2)+'\n```\n')
        return result['passed']

def main():
    gate=None;ok=False
    try:
        gate=Gate();op=sys.argv[1]
        if op=='preflight':gate.preflight();return 0
        if op=='cleanup':return 0 if gate.cleanup() else 1
        if op!='run':raise GateFailure('OPERATION')
        gate.run();ok=True
    except BaseException as error:
        # Only fixed categories, never command/stdout/stderr/secret-bearing exception text.
        code=str(error) if isinstance(error,GateFailure) and re.fullmatch(r'[A-Z_]+',str(error)) else 'INTERNAL_GATE_FAILURE'
        print(json.dumps({'failed_phase':gate.phase if gate else 'initial','failure_code':code}),flush=True)
    finally:
        if gate and len(sys.argv)>1 and sys.argv[1]=='run':
            try:gate.diagnostics()
            except Exception:ok=False;print(json.dumps({'failure_code':'DIAGNOSTIC_STORAGE_FAILED'}))
            try:clean=gate.cleanup()
            except Exception:clean=False
            try:return 0 if gate.finish(ok and clean) else 1
            except Exception:
                print(json.dumps({'failure_code':'RECEIPT_STORAGE_FAILED'}));return 1
    return 1
if __name__=='__main__':raise SystemExit(main())
