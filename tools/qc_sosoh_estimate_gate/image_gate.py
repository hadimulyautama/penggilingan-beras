"""One bounded Docker image gate; no deploy, exports, artifact/cache upload, or real data."""
import hashlib,json,os,pathlib,re,shutil,subprocess,sys,tempfile,time,urllib.request,xml.etree.ElementTree as ET
BASE='204ea4d5ef3a93ffdcbb6cff49c142541c2a8c85'
PRODUCT='52a39bfb27bc399626f98ae45ac4a76fa94b488f'
TREE='d1418652d2cb23817e698e1bbf0f91b9195e7197'
REPO='hadimulyautama/penggilingan-beras'
PG='postgres:18.6@sha256:e3d24f6906d0760bf4da0dae872415391ededefad23fd471c47dc53b0ddf3c42'
REF='refs/heads/codex/padiflow-qc-sosoh-estimate-image-20261219'
ALLOWED={'.github/workflows/uji-rust-pelanggan.yml','tools/qc_sosoh_estimate_gate/image_gate.py'}
SELECT='real_estimate_matches_native_complete_and_never_calls_native_math and mixed or all_or_native_fallback_same_cutoff_and_no_write or new_endpoint_auth_and_input_denials_without_effects or new_math_real_four_worker_lifecycle_resources or live_cutoff_keeps_native_timezone_and_allocation_boundaries'

def preflight(env,product,tree,parent,changed,main):
    if env.get('GITHUB_EVENT_NAME')!='workflow_dispatch' or env.get('GITHUB_REPOSITORY')!=REPO or env.get('GITHUB_REF')!=REF:raise ValueError('DISPATCH_SCOPE')
    if product!=PRODUCT or tree!=TREE or parent!=PRODUCT or set(changed)!=ALLOWED or main!=BASE:raise ValueError('SOURCE_PROVENANCE')

def identity(expected,actual):
    if not re.fullmatch(r'sha256:[a-f0-9]{64}',expected) or actual!=expected:raise ValueError('IMAGE_IDENTITY')

def cleanup(label,tags,execute=subprocess.run):
    result={}
    try:
        failures=[];volumes=set()
        owned=execute(['docker','ps','-aq','--filter','label='+label],capture_output=True,text=True,timeout=15)
        if owned.returncode:failures.append('ownership-list-unavailable')
        else:
            for cid in owned.stdout.split():
                if not re.fullmatch(r'[a-f0-9]{12,64}',cid):failures.append('invalid-container-id');continue
                mounts=execute(['docker','inspect','--format','{{json .Mounts}}',cid],capture_output=True,text=True,timeout=15)
                if mounts.returncode==0:
                    for m in json.loads(mounts.stdout):
                        if m.get('Type')=='volume':volumes.add(m['Name'])
                else:failures.append('mount-inspection-unavailable')
                p=execute(['docker','rm','-fv',cid],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
                if p.returncode:failures.append('container-remove-failed')
        left=execute(['docker','ps','-aq','--filter','label='+label],capture_output=True,text=True,timeout=15)
        result['owned_containers']=len(left.stdout.split()) if left.returncode==0 else None
        volume_list=execute(['docker','volume','ls','-q'],capture_output=True,text=True,timeout=15)
        result['owned_volumes']=len(volumes & set(volume_list.stdout.split())) if volume_list.returncode==0 else None
        if result['owned_volumes']!=0:failures.append('owned-volume-cleanup-unverified')
        for tag in tags:execute(['docker','image','rm',tag],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
        result['cleanup_failures']=len(failures)
        return result
    except (OSError,subprocess.TimeoutExpired,ValueError,KeyError):
        return {'owned_containers':None,'owned_volumes':None,'cleanup_failures':1}

def pg_failure_category(raw):
    text=raw.lower()
    for needle,category in (('password authentication failed','AUTH_FAILED'),('no pg_hba.conf entry','AUTH_POLICY'),('connection refused','TCP_NOT_READY'),('starting up','STARTING_UP'),('shutting down','SHUTTING_DOWN'),('timeout','CONNECT_TIMEOUT'),('does not exist','IDENTITY_MISSING')):
        if needle in text:return category
    return 'SQL_CONNECT_FAILED'

def await_pg_tcp(pgname,observations,execute=subprocess.run,clock=time.monotonic,sleep=time.sleep,seconds=45):
    # The image entrypoint starts a temporary socket-only server. Do not use it.
    query="SELECT current_setting('server_version_num'),current_user,current_database(),pg_is_in_recovery(),inet_server_addr() IS NOT NULL"
    args=['docker','exec','-e','PGPASSWORD=uji','-e','PGCONNECT_TIMEOUT=2',pgname,'psql','-X','-w','-h','127.0.0.1','-U','fixture','-d','postgres','-v','ON_ERROR_STOP=1','-Atc',query]
    deadline=clock()+seconds
    for attempt in range(1,91):
        if clock()>=deadline:raise RuntimeError('PG_TCP_SQL_TIMEOUT')
        try:
            p=execute(args,capture_output=True,text=True,timeout=min(4,max(.1,deadline-clock())))
            if p.returncode==0:
                if p.stdout.strip()!='180006|fixture|postgres|f|t':
                    observations.append({'attempt':attempt,'category':'SQL_IDENTITY_MISMATCH'})
                    raise RuntimeError('PG_SQL_IDENTITY')
                observations.append({'attempt':attempt,'category':'AUTHENTICATED_TCP_READY','server_version_num':180006})
                return '18.6'
            category=pg_failure_category(p.stderr)
        except subprocess.TimeoutExpired:category='CONNECT_TIMEOUT'
        observations.append({'attempt':attempt,'category':category})
        if category not in ('TCP_NOT_READY','STARTING_UP','SHUTTING_DOWN','CONNECT_TIMEOUT'):
            raise RuntimeError('PG_TCP_SQL_'+category)
        sleep(min(.5,max(0,deadline-clock())))
    raise RuntimeError('PG_TCP_SQL_TIMEOUT')

def safe_test_failure(path):
    result=[]
    try:
        root=ET.parse(path).getroot()
        for case in root.iter('testcase'):
            name=case.attrib.get('name','')
            if not re.fullmatch(r'test_[a-z_]+(?:\[[a-zA-Z0-9_-]+\])?',name):name='unclassified_case'
            for node in list(case):
                if node.tag not in ('failure','error'):continue
                raw=(node.attrib.get('message','')+' '+(node.text or ''))
                category='OTHER_TEST_FAILURE'
                for needle,label in (("requested an async fixture",'ASYNC_FIXTURE_UNHANDLED'),('Writer Rust harus benar-benar siap','WRITER_NOT_READY'),('Pengeringan halt Rust must be ready','WRITER_NOT_READY'),('ConnectionRefusedError','CONNECTION_REFUSED'),('TimeoutError','TIMEOUT'),('ModuleNotFoundError','MISSING_MODULE'),('AssertionError','ASSERTION')):
                    if needle in raw:category=label;break
                result.append({'case':name,'phase':node.tag,'category':category})
        return result[:12]
    except (OSError,ET.ParseError):return [{'category':'JUNIT_UNAVAILABLE'}]

def safe_read_phase(path):
    """Only bounded synthetic timing/status fields may leave the owned fixture."""
    try:
        with pathlib.Path(path).open('rb') as f:raw=f.read(8193)
        if len(raw)>8192:raise ValueError('size')
        value=json.loads(raw)
        phases={'spawn','reader_pool_barrier','health_start','health_failed','health_done','parallel_reads_start','parallel_reads_done','shutdown_start','shutdown_done','flag_rollback_start','flag_rollback_done','complete'}
        categories={'ReadTimeout','ConnectTimeout','WriteTimeout','PoolTimeout','ReadError','ConnectError','WriteError','RemoteProtocolError','LocalProtocolError','ProxyError','UnsupportedProtocol','TooManyRedirects','DecodingError'}
        def integer(x,lo,hi):return type(x) is int and lo<=x<=hi
        def fields(d,response=False):
            allowed={'status','mode','category'} if response else {'phase','ready','connections','status','seconds','responses','category','exit','mode'}
            if type(d) is not dict or not set(d)<=allowed:raise ValueError('keys')
            for k,v in d.items():
                ok=(k=='phase' and v in phases) or (k=='ready' and type(v) is bool) or (k=='connections' and integer(v,0,1000)) or (k=='status' and integer(v,100,599)) or (k=='seconds' and type(v) in (int,float) and 0<=v<=2460) or (k=='exit' and integer(v,-128,255)) or (k=='mode' and v in ('native','laravel-rust',None)) or (k=='category' and v in categories)
                if k=='responses':
                    if type(v) is not list or len(v)>8:raise ValueError('responses')
                    for item in v:fields(item,True)
                elif not ok:raise ValueError('value')
        if type(value) is not dict or set(value)!={'synthetic_only','phase','events'} or value['synthetic_only'] is not True or value['phase'] not in phases or type(value['events']) is not list or len(value['events'])>16:raise ValueError('envelope')
        for item in value['events']:fields(item)
        return value
    except OSError:return {'category':'READ_PHASE_UNAVAILABLE'}
    except (ValueError,TypeError,KeyError):return {'category':'READ_PHASE_REJECTED'}


def safe_estimate_resources(path):
    import math
    try:
        with pathlib.Path(path).open('rb') as f:raw=f.read(4097)
        if len(raw)>4096:raise ValueError('size')
        v=json.loads(raw)
        if type(v) is not dict or set(v)!={'workers','readers','requests','request_seconds','reader_cpu_seconds','reader_rss_bytes','synthetic_only','representative_performance_claim','shutdown_exit','remaining_reader_connections'}:raise ValueError('keys')
        for k,n in [('workers',4),('readers',4),('requests',4),('shutdown_exit',0),('remaining_reader_connections',0)]:
            if type(v[k]) is not int or v[k]!=n:raise ValueError('count')
        if v['synthetic_only'] is not True or v['representative_performance_claim'] is not False:raise ValueError('scope')
        for k in ('request_seconds','reader_cpu_seconds'):
            if type(v[k]) is not list or len(v[k])!=4 or any(type(x) not in (int,float) or not math.isfinite(x) or not 0<=x<=60 for x in v[k]):raise ValueError('timing')
        if type(v['reader_rss_bytes']) is not list or len(v['reader_rss_bytes'])!=4 or any(type(x) is not int or not 0<x<=4*1024**3 for x in v['reader_rss_bytes']):raise ValueError('rss')
        return v
    except (OSError,ValueError,TypeError,KeyError):return None

def run():
    root=pathlib.Path.cwd();started=time.monotonic();end=started+2460
    runid=os.environ.get('GITHUB_RUN_ID','');attempt=os.environ.get('GITHUB_RUN_ATTEMPT','')
    if not runid.isdecimal() or attempt!='1':raise ValueError('ONE_ATTEMPT_ONLY')
    owner=f'{runid}-{attempt}';label='padiflow.jeda.gate='+owner
    work=pathlib.Path(tempfile.mkdtemp(prefix='jeda-image-'+owner+'-',dir=os.environ['RUNNER_TEMP']))
    (work/'OWNER.json').write_text(json.dumps({'owner':owner}))
    receipt={'contract':'qc-sosoh-estimate-image-v1','source':PRODUCT,'tree':TREE,'base':BASE,'synthetic_only':True,'phases':[],'promotable':False,'scope':'Read-only QC estimation; full same-snapshot Native fallback'}
    containers=[];tags=[];success=False;free0=shutil.disk_usage(root).free
    def command(phase,args,limit=60,capture=False):
        free=shutil.disk_usage(root).free
        if free<12*1024**3 or free0-free>24*1024**3:raise RuntimeError('DISK_GUARD')
        left=end-time.monotonic()-60
        if left<2:raise RuntimeError('BUDGET_GUARD')
        out=work/(phase+'.log');t=time.monotonic()
        receipt['current_phase']=phase
        print('JEDA_PHASE='+json.dumps({'phase':phase,'state':'started'}),flush=True)
        try:
            with out.open('wb') as log:
                p=subprocess.run(args,stdout=log,stderr=subprocess.STDOUT,timeout=min(limit,left))
        except subprocess.TimeoutExpired:
            receipt['phases'].append({'phase':phase,'exit':'timeout','seconds':round(time.monotonic()-t,2)})
            raise RuntimeError('COMMAND_TIMEOUT:'+phase)
        receipt['phases'].append({'phase':phase,'exit':p.returncode,'seconds':round(time.monotonic()-t,2)})
        print('JEDA_PHASE='+json.dumps(receipt['phases'][-1]),flush=True)
        if p.returncode:
            if phase.startswith('smoke_'):
                diagnostic=work/(phase+'-failure.xml')
                # Recover structured test diagnostics before owned-container cleanup.
                try:
                    cp=subprocess.run(['docker','cp',args[args.index('--name')+1]+':/tmp/jeda-result.xml',str(diagnostic)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=8)
                    receipt['test_failures']=safe_test_failure(diagnostic) if cp.returncode==0 else [{'category':'JUNIT_UNAVAILABLE'}]
                except (OSError,subprocess.TimeoutExpired):receipt['test_failures']=[{'category':'JUNIT_UNAVAILABLE'}]
                phase_file=work/(phase+'-read-phase.json')
                try:
                    copied=subprocess.run(['docker','cp',args[args.index('--name')+1]+':/tmp/evidence/four-worker-phase.json',str(phase_file)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=8)
                    receipt['read_phase']=safe_read_phase(phase_file) if copied.returncode==0 else {'category':'READ_PHASE_UNAVAILABLE'}
                except (OSError,subprocess.TimeoutExpired):receipt['read_phase']={'category':'READ_PHASE_UNAVAILABLE'}
                raw=out.read_text(errors='replace')
                receipt['failed_case_names']=sorted(set(re.findall(r'(?m)^FAILED tests/pg/test_qc_sosoh_estimasi_rust[.]py::(test_[a-z_]+)',raw)))
                receipt['error_categories']=[c for c in ['AssertionError','TimeoutError','ModuleNotFoundError','ConnectionRefusedError'] if c in raw]
            raise RuntimeError('COMMAND_FAILED:'+phase)
        return out.read_text() if capture else None
    try:
        if free0<36*1024**3:raise RuntimeError('START_DISK_GUARD')
        remote=json.load(urllib.request.urlopen(f'https://api.github.com/repos/{REPO}/git/ref/heads/main',timeout=15))['object']['sha']
        product=subprocess.check_output(['git','rev-parse','HEAD^'],text=True).strip()
        tree=subprocess.check_output(['git','rev-parse',product+'^{tree}'],text=True).strip()
        changed=subprocess.check_output(['git','diff','--name-only','HEAD^','HEAD'],text=True).splitlines()
        preflight(os.environ,product,tree,product,changed,remote)
        command('engine',['docker','version','--format','{{.Server.Version}}'],capture=True)
        command('pull_pg',['docker','pull',PG],90)
        pgname='jeda-pg-'+owner;containers.append(pgname)
        command('pg_start',['docker','run','-d','--name',pgname,'--label',label,'--memory','1g','--cpus','1','-e','POSTGRES_USER=fixture','-e','POSTGRES_PASSWORD=uji','-e','POSTGRES_DB=postgres','-p','127.0.0.1::5432',PG],30)
        receipt['postgres_readiness']=[]
        receipt['current_phase']='pg_authenticated_tcp'
        t=time.monotonic()
        receipt['postgres']=await_pg_tcp(pgname,receipt['postgres_readiness'],seconds=min(45,max(0,end-time.monotonic()-60)))
        receipt['phases'].append({'phase':'pg_authenticated_tcp','exit':0,'seconds':round(time.monotonic()-t,2)})
        print('JEDA_PHASE='+json.dumps(receipt['phases'][-1]),flush=True)
        port=command('pg_port',['docker','port',pgname,'5432/tcp'],capture=True).strip();assert port.startswith('127.0.0.1:');port=int(port.rsplit(':',1)[1])
        image='padiflow-jeda-candidate:'+owner;qa='padiflow-jeda-qa:'+owner;tags.extend([qa,image])
        iid=work/'candidate.iid'
        command('build_candidate',['docker','build','--iidfile',str(iid),'--build-arg','RAILWAY_GIT_COMMIT_SHA='+PRODUCT,'-t',image,'.'],1800)
        image_id=iid.read_text().strip()
        actual=command('inspect_candidate',['docker','image','inspect','--format','{{.Id}}',image],capture=True).strip();identity(image_id,actual)
        receipt['image_id']=image_id
        platform=command('image_platform',['docker','image','inspect','--format','{{.Os}}/{{.Architecture}}',image],capture=True).strip();assert platform=='linux/amd64';receipt['platform']=platform
        cfg=json.loads(command('image_config',['docker','image','inspect','--format','{{json .Config}}',image],capture=True));assert all(v in cfg['Env'] for v in ('PADIFLOW_JEDA_KONDISI_RUST=1','PADIFLOW_JEDA_KONDISI_SOSOH_RUST=1','PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST=1','PADIFLOW_JEDA_HENTIKAN_GILING_RUST=1','PADIFLOW_JEDA_LANJUTKAN_GILING_RUST=1','PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST=1','PADIFLOW_JEDA_LANJUTKAN_SOSOH_RUST=1','PADIFLOW_JEDA_HENTIKAN_PENGERINGAN_RUST=1','PADIFLOW_JEDA_LANJUTKAN_PENGERINGAN_RUST=1','PADIFLOW_QC_SOSOH_HASIL_RUST=1','PADIFLOW_QC_SOSOH_SAMPEL_RUST=1','PADIFLOW_QC_SOSOH_BATAL_RUST=1'));assert cfg['Cmd']==['python','-m','app.server'] and cfg['Entrypoint']==['/entrypoint.sh'];receipt['active_default']=True
        if end-time.monotonic()<480:raise RuntimeError('SMOKE_RESERVE_GUARD')
        command('image_provenance',['docker','run','--name','jeda-source-'+owner,'--label',label,'--read-only','--entrypoint','python',image,'-c',"import hashlib,json,pathlib,platform,os; p=pathlib.Path('/app/bin/padiflow-pelanggan-reader'); assert p.is_file(); print(json.dumps({'python':platform.python_version(),'commit':pathlib.Path('/app/KOMIT').read_text(),'reader_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'estimate_default':os.environ.get('PADIFLOW_RUST_QC_ESTIMATE','1')=='1'}))"],capture=True)
        provenance=json.loads((work/'image_provenance.log').read_text());assert provenance['commit']==PRODUCT and provenance['estimate_default'] is True;receipt['runtime']=provenance
        dockerfile=work/'QA.Dockerfile'
        dockerfile.write_text('FROM '+image+'\nUSER root\nCOPY requirements-dev.txt /app/requirements-dev.txt\nCOPY tests /app/tests\nCOPY pytest.ini /app/pytest.ini\nRUN python -m pip install --no-cache-dir --index-url https://pypi.org/simple -r /app/requirements-dev.txt pytest==9.2.0 pytest-asyncio==1.5.0 psutil==7.2.2\n')
        command('build_qa',['docker','build','--iidfile',str(work/'qa.iid'),'-f',str(dockerfile),'-t',qa,'.'],180)
        qa_provenance=command('qa_provenance',['docker','run','--name','jeda-qa-source-'+owner,'--label',label,'--read-only','--entrypoint','python',qa,'-c',"import hashlib,json,pathlib,platform,os; p=pathlib.Path('/app/bin/padiflow-pelanggan-reader'); print(json.dumps({'python':platform.python_version(),'commit':pathlib.Path('/app/KOMIT').read_text(),'reader_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'estimate_default':os.environ.get('PADIFLOW_RUST_QC_ESTIMATE','1')=='1'}))"],capture=True)
        assert json.loads(qa_provenance)==provenance
        config_hash=hashlib.sha256((root/'pytest.ini').read_bytes()).hexdigest()
        check_config="import hashlib,pathlib; assert hashlib.sha256(pathlib.Path('/app/pytest.ini').read_bytes()).hexdigest()=="+repr(config_hash)
        command('qa_config',['docker','run','--name','jeda-qa-config-'+owner,'--label',label,'--read-only','--entrypoint','python',qa,'-c',check_config],15)
        receipt['qa_pytest_config_sha256']=config_hash
        receipt['tenants']=[]
        for company in (141,142):
            name='uji_jeda_image_'+str(company)
            command('create_'+str(company),['docker','exec',pgname,'psql','-U','fixture','-d','postgres','-c','CREATE DATABASE '+name],15)
            nameqa='jeda-qa-'+owner+'-'+str(company);containers.append(nameqa)
            url=f'postgresql+asyncpg://fixture:uji@127.0.0.1:{port}/{name}'
            env={'UJI_PG_URL':url,'DATABASE_URL':url,'HMU_COMPANY_ID':str(company),'HMU_RUANG_DATA':'b78522d0-4ff1-442f-9515-e5feb4a0000'+str(company-140),'HMU_SESI_LAMA_SAMPAI':'0','SECRET_KEY':'uji-jeda-writer-synthetic-only','PADIFLOW_RUST_BIN':'/app/bin/padiflow-pelanggan-reader','PADIFLOW_RUST_PELANGGAN':'1','PADIFLOW_RUST_QC_DETAIL':'1','PADIFLOW_RUST_QC_ESTIMATE':'1','PADIFLOW_JEDA_KONDISI_BIN':'/app/bin/padiflow-jeda-kondisi','PADIFLOW_JEDA_KONDISI_RUST':'1','PADIFLOW_JEDA_KONDISI_SOSOH_RUST':'1','PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST':'1','PADIFLOW_JEDA_HENTIKAN_GILING_RUST':'1','PADIFLOW_JEDA_LANJUTKAN_GILING_RUST':'1','PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST':'1','PADIFLOW_JEDA_LANJUTKAN_SOSOH_RUST':'1','PADIFLOW_JEDA_HENTIKAN_PENGERINGAN_RUST':'1','PADIFLOW_JEDA_LANJUTKAN_PENGERINGAN_RUST':'1','PADIFLOW_QC_SOSOH_HASIL_RUST':'1','PADIFLOW_QC_SOSOH_SAMPEL_RUST':'1','PADIFLOW_QC_SOSOH_BATAL_RUST':'1','HMU_CACHE_EPOCH':'/tmp/jeda-epoch','PADIFLOW_PELANGGAN_RUST':'0','PADIFLOW_RIWAYAT_RUST':'0','BUKTI_QC_DETAIL':'/tmp/evidence/ui'}
            args=['docker','run','--name',nameqa,'--label',label,'--network','host','--cap-drop','ALL','--security-opt','no-new-privileges','--memory','4g','--cpus','4','--pids-limit','192']
            for k,v in env.items():args.extend(['-e',k+'='+v])
            args.extend(['--entrypoint','python',qa,'-m','pytest','tests/pg/test_qc_sosoh_estimasi_rust.py','-k',SELECT,'-q','--junitxml=/tmp/jeda-result.xml'])
            command('smoke_'+str(company),args,120)
            container_image=command('identity_'+str(company),['docker','inspect','--format','{{.Image}}',nameqa],capture=True).strip()
            identity((work/'qa.iid').read_text().strip(),container_image)
            report=work/('result-'+str(company)+'.xml')
            command('receipt_'+str(company),['docker','cp',nameqa+':/tmp/jeda-result.xml',str(report)])
            suites=ET.parse(report).getroot();cases=list(suites.iter('testcase'));assert len(cases)==5 and not list(suites.iter('failure')) and not list(suites.iter('error')) and not list(suites.iter('skipped'))
            resource_file=work/('resources-'+str(company)+'.json')
            command('resources_'+str(company),['docker','cp',nameqa+':/tmp/evidence/estimate-resources.json',str(resource_file)])
            resources=safe_estimate_resources(resource_file)
            if resources is None:raise RuntimeError('ESTIMATE_RESOURCE_RECEIPT_INVALID')
            receipt['tenants'].append({'company':company,'tests':5,'failures':0,'image_id':container_image,'read_resources':resources})
            command('drop_'+str(company),['docker','exec',pgname,'psql','-U','fixture','-d','postgres','-c','DROP DATABASE '+name],15)
        count=command('owned_databases',['docker','exec',pgname,'psql','-U','fixture','-d','postgres','-Atc',"SELECT count(*) FROM pg_database WHERE datname LIKE 'uji_jeda_image_%'"],capture=True).strip();assert count=='0';receipt['owned_databases']=0
        success=True
    except Exception as e:
        receipt['failure']=str(e) if isinstance(e,(ValueError,RuntimeError)) else type(e).__name__
    finally:
        receipt.update(cleanup(label,tags))
        shutil.rmtree(work);receipt['private_work_removed']=not work.exists()
        receipt['seconds']=round(time.monotonic()-started,2)
        receipt['image_gate_pass']=success and receipt['owned_containers']==0 and receipt['owned_volumes']==0 and receipt['cleanup_failures']==0
        # Never promote unrelated performance/browser claims or strict acceptance from this gate.
        print('JEDA_IMAGE_RECEIPTS='+json.dumps(receipt,separators=(',',':')))
    return 0 if receipt['image_gate_pass'] else 1

def cleanup_only():
    runid=os.environ.get('GITHUB_RUN_ID','');attempt=os.environ.get('GITHUB_RUN_ATTEMPT','')
    if not runid.isdecimal() or not attempt.isdecimal():raise ValueError('CLEANUP_OWNER')
    owner=f'{runid}-{attempt}';label='padiflow.jeda.gate='+owner
    r=cleanup(label,['padiflow-jeda-qa:'+owner,'padiflow-jeda-candidate:'+owner])
    unknown=0
    for p in pathlib.Path(os.environ['RUNNER_TEMP']).glob('jeda-image-'+owner+'-*'):
        try:
            if p.is_symlink() or json.loads((p/'OWNER.json').read_text())!={'owner':owner}:unknown+=1;continue
            shutil.rmtree(p)
        except (OSError,ValueError):unknown+=1
    r['unknown_work_directories']=unknown
    print('JEDA_CLEANUP_RECEIPTS='+json.dumps(r),flush=True)
    return 0 if r['owned_containers']==0 and r['owned_volumes']==0 and r['cleanup_failures']==0 and unknown==0 else 1

if __name__=='__main__':raise SystemExit(cleanup_only() if sys.argv[1:]==['--cleanup-only'] else run())
