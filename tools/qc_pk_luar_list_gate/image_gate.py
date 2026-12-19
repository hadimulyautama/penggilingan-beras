"""One bounded Docker image gate; no deploy, exports, artifact/cache upload, or real data."""
import hashlib,json,os,pathlib,re,shutil,subprocess,sys,tarfile,tempfile,time,urllib.request,urllib.error,xml.etree.ElementTree as ET
BASE='a7f91314362f88f056e1544077e11256b415fc8b'
PRODUCT='90c541eb59804e0926ae21afc07e59d7de5970c8'
TREE='2db0ce030fce475e36ae6144c8c5c42614274948'
REPO='hadimulyautama/penggilingan-beras'
PG='postgres:18.6@sha256:e3d24f6906d0760bf4da0dae872415391ededefad23fd471c47dc53b0ddf3c42'
REF='refs/heads/codex/padiflow-qc-pk-luar-list-image-20261220'
ALLOWED={'.github/workflows/uji-rust-pelanggan.yml','tools/qc_pk_luar_list_gate/image_gate.py'}

def preflight(env,product,tree,parent,changed,main):
    if not all(re.fullmatch('[a-f0-9]{40}',v) for v in (PRODUCT,TREE,BASE)):raise ValueError('UNSEALED_SOURCE')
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

def safe_build_failure(raw):
    stages={};failed=[]
    allowed={'rust-reader','riwayat-rust','riwayat-ui','pf_giling_sosoh'}
    for line in raw.splitlines():
        m=re.match(r'^#(\d+) \[([a-z0-9_-]+) (\d+)/(\d+)\]',line)
        if m:stages[m[1]]={'stage':m[2] if m[2] in allowed else 'other','step':int(m[3]),'of':int(m[4])}
        m=re.match(r'^#(\d+) ERROR:',line)
        if m and m[1] in stages:failed.append(stages[m[1]])
    categories=[]
    for needle,label in (('toomanyrequests','REGISTRY_RATE_LIMIT'),('pull rate limit','REGISTRY_RATE_LIMIT'),('unauthorized','REGISTRY_AUTH_DENIED'),('failed to resolve source metadata','REGISTRY_METADATA_FAILED'),('failed to compute cache key','CONTEXT_OR_CHECKSUM_FAILED'),('could not compile','RUST_COMPILATION_FAILED'),('error: test failed','RUST_TEST_FAILED'),('npm error','NODE_BUILD_FAILED'),('network is unreachable','NETWORK_UNAVAILABLE'),('no space left on device','DISK_EXHAUSTED'),('process.exit(2)','ASSET_PIN_STEP_PRESENT')):
        if needle in raw.lower() and label not in categories:categories.append(label)
    return {'failed_stages':failed[-4:],'categories':categories or ['UNCLASSIFIED_BUILD_FAILURE'],'raw_logs_exported':False}

def main_reference(observations,open_url=urllib.request.urlopen,sleep=time.sleep):
    request=urllib.request.Request(f'https://api.github.com/repos/{REPO}/git/ref/heads/main',headers={'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28','User-Agent':'PadiFlow-QC-image-source-guard'})
    for attempt in (1,2):
        try:
            with open_url(request,timeout=15) as response:data=json.loads(response.read(8193))
            sha=data['object']['sha']
            if not re.fullmatch('[a-f0-9]{40}',sha):raise ValueError('MAIN_REFERENCE_SHAPE')
            observations.append({'attempt':attempt,'http_status':200});return sha
        except urllib.error.HTTPError as error:
            observation={'attempt':attempt,'http_status':error.code}
            for header,key in (('X-RateLimit-Remaining','rate_limit_remaining'),('Retry-After','retry_after_seconds')):
                value=error.headers.get(header,'') if error.headers else ''
                if value.isdecimal():observation[key]=int(value)
            observations.append(observation)
            if error.code in (500,502,503,504) and attempt==1:sleep(1);continue
            raise RuntimeError('MAIN_REFERENCE_HTTP_'+str(error.code)) from None

def run():
    root=pathlib.Path.cwd();started=time.monotonic();end=started+2460
    runid=os.environ.get('GITHUB_RUN_ID','');attempt=os.environ.get('GITHUB_RUN_ATTEMPT','')
    if not runid.isdecimal() or attempt!='1':raise ValueError('ONE_ATTEMPT_ONLY')
    owner=f'{runid}-{attempt}';label='padiflow.qc.pk.luar.list.gate='+owner
    work=pathlib.Path(tempfile.mkdtemp(prefix='qc-pk-luar-list-image-'+owner+'-',dir=os.environ['RUNNER_TEMP']))
    (work/'OWNER.json').write_text(json.dumps({'owner':owner}))
    receipt={'contract':'qc-pk-luar-list-image-v1','source':PRODUCT,'tree':TREE,'base':BASE,'synthetic_only':True,'phases':[],'promotable':False,'scope':'QC PK Luar complete list scoring and immutable React rows, canonical Catat picker; existing writer/detail reused; synthetic only'}
    containers=[];tags=[];success=False;free0=shutil.disk_usage(root).free
    def command(phase,args,limit=60,capture=False):
        free=shutil.disk_usage(root).free
        if free<12*1024**3 or free0-free>24*1024**3:raise RuntimeError('DISK_GUARD')
        left=end-time.monotonic()-60
        if left<2:raise RuntimeError('BUDGET_GUARD')
        out=work/(phase+'.log');t=time.monotonic()
        receipt['current_phase']=phase
        print('QC_PK_LUAR_LIST_PHASE='+json.dumps({'phase':phase,'state':'started'}),flush=True)
        try:
            with out.open('wb') as log:
                p=subprocess.run(args,stdout=log,stderr=subprocess.STDOUT,timeout=min(limit,left))
        except subprocess.TimeoutExpired:
            receipt['phases'].append({'phase':phase,'exit':'timeout','seconds':round(time.monotonic()-t,2)})
            raise RuntimeError('COMMAND_TIMEOUT:'+phase)
        receipt['phases'].append({'phase':phase,'exit':p.returncode,'seconds':round(time.monotonic()-t,2)})
        print('QC_PK_LUAR_LIST_PHASE='+json.dumps(receipt['phases'][-1]),flush=True)
        if p.returncode:
            if phase in ('build_candidate','build_qa'):receipt['build_failure']=safe_build_failure(out.read_text(errors='replace'))
            if phase.startswith('smoke_'):
                diagnostic=work/(phase+'-failure.xml')
                # Recover structured test diagnostics before owned-container cleanup.
                try:
                    cp=subprocess.run(['docker','cp',args[args.index('--name')+1]+':/tmp/jeda-result.xml',str(diagnostic)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=8)
                    receipt['test_failures']=safe_test_failure(diagnostic) if cp.returncode==0 else [{'category':'JUNIT_UNAVAILABLE'}]
                except (OSError,subprocess.TimeoutExpired):receipt['test_failures']=[{'category':'JUNIT_UNAVAILABLE'}]
                raw=out.read_text(errors='replace')
                receipt['failed_case_names']=sorted(set(re.findall(r'(?m)^FAILED tests/pg/test_qc_pk_luar_list_rust[.]py::(test_[a-z_]+)',raw)))
                receipt['error_categories']=[c for c in ['AssertionError','TimeoutError','ModuleNotFoundError','ConnectionRefusedError'] if c in raw]
            raise RuntimeError('COMMAND_FAILED:'+phase)
        return out.read_text() if capture else None
    try:
        if free0<36*1024**3:raise RuntimeError('START_DISK_GUARD')
        receipt['current_phase']='source_reference';receipt['source_reference_http']=[]
        remote=main_reference(receipt['source_reference_http'])
        parents=subprocess.check_output(['git','show','-s','--format=%P','HEAD'],text=True).split()
        if parents!=[PRODUCT]:raise ValueError('QA_FAST_FORWARD_PROVENANCE')
        product=subprocess.check_output(['git','rev-parse','HEAD^'],text=True).strip()
        tree=subprocess.check_output(['git','rev-parse',product+'^{tree}'],text=True).strip()
        changed=subprocess.check_output(['git','diff','--name-only','HEAD^','HEAD'],text=True).splitlines()
        preflight(os.environ,product,tree,product,changed,remote)
        if subprocess.check_output(['git','rev-parse',PRODUCT+'^'],text=True).strip()!=BASE:raise ValueError('PRODUCT_PARENT')
        # Build only the exact product commit, without QA-only workflow/helper files.
        archive=work/'product.tar';command('source_archive',['git','archive','--format=tar','--output',str(archive),PRODUCT])
        source=work/'source';source.mkdir()
        with tarfile.open(archive) as tar:tar.extractall(source,filter='data')
        receipt['build_context']='exact product archive; QA overlay excluded'
        command('engine',['docker','version','--format','{{.Server.Version}}'],capture=True)
        command('pull_pg',['docker','pull',PG],90)
        pgname='jeda-pg-'+owner;containers.append(pgname)
        command('pg_start',['docker','run','-d','--name',pgname,'--label',label,'--memory','1g','--cpus','1','-e','POSTGRES_USER=fixture','-e','POSTGRES_PASSWORD=uji','-e','POSTGRES_DB=postgres','-p','127.0.0.1::5432',PG],30)
        receipt['postgres_readiness']=[]
        receipt['current_phase']='pg_authenticated_tcp'
        t=time.monotonic()
        receipt['postgres']=await_pg_tcp(pgname,receipt['postgres_readiness'],seconds=min(45,max(0,end-time.monotonic()-60)))
        receipt['phases'].append({'phase':'pg_authenticated_tcp','exit':0,'seconds':round(time.monotonic()-t,2)})
        print('QC_PK_LUAR_LIST_PHASE='+json.dumps(receipt['phases'][-1]),flush=True)
        port=command('pg_port',['docker','port',pgname,'5432/tcp'],capture=True).strip();assert port.startswith('127.0.0.1:');port=int(port.rsplit(':',1)[1])
        image='padiflow-qc-pk-luar-list-candidate:'+owner;qa='padiflow-qc-pk-luar-list-qa:'+owner;tags.extend([qa,image])
        iid=work/'candidate.iid'
        command('build_candidate',['docker','build','--progress=plain','--iidfile',str(iid),'--build-arg','RAILWAY_GIT_COMMIT_SHA='+PRODUCT,'-t',image,str(source)],1080)
        image_id=iid.read_text().strip()
        actual=command('inspect_candidate',['docker','image','inspect','--format','{{.Id}}',image],capture=True).strip();identity(image_id,actual)
        receipt['image_id']=image_id
        platform=command('image_platform',['docker','image','inspect','--format','{{.Os}}/{{.Architecture}}',image],capture=True).strip();assert platform=='linux/amd64';receipt['platform']=platform
        cfg=json.loads(command('image_config',['docker','image','inspect','--format','{{json .Config}}',image],capture=True));assert all(v in cfg['Env'] for v in ('PADIFLOW_JEDA_KONDISI_RUST=1','PADIFLOW_JEDA_KONDISI_SOSOH_RUST=1','PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST=1','PADIFLOW_JEDA_HENTIKAN_GILING_RUST=1','PADIFLOW_JEDA_LANJUTKAN_GILING_RUST=1','PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST=1','PADIFLOW_JEDA_LANJUTKAN_SOSOH_RUST=1','PADIFLOW_JEDA_HENTIKAN_PENGERINGAN_RUST=1','PADIFLOW_JEDA_LANJUTKAN_PENGERINGAN_RUST=1','PADIFLOW_QC_SOSOH_HASIL_RUST=1','PADIFLOW_QC_SOSOH_SAMPEL_RUST=1','PADIFLOW_QC_SOSOH_BATAL_RUST=1','PADIFLOW_QC_SOSOH_REACT=1','PADIFLOW_QC_GABAH_KERING_DETAIL_RUST=1','PADIFLOW_QC_GABAH_KERING_REACT=1'));assert cfg['Cmd']==['python','-m','app.server'] and cfg['Entrypoint']==['/entrypoint.sh'];assert not any(v.startswith(('PADIFLOW_QC_PK_LUAR_LIST_RUST=','PADIFLOW_QC_PK_LUAR_LIST_REACT=')) and v.rsplit('=',1)[-1]!='1' for v in cfg['Env']);receipt['active_default']=True
        if end-time.monotonic()<900:raise RuntimeError('SMOKE_RESERVE_GUARD')
        command('image_provenance',['docker','run','--name','jeda-source-'+owner,'--label',label,'--read-only','--entrypoint','python',image,'-c',"import hashlib,json,pathlib,platform,os; from app.web.qc_pk_luar_list_contract import SOURCE; print(json.dumps({'python':platform.python_version(),'commit':pathlib.Path('/app/KOMIT').read_text(),'reader_sha256':hashlib.sha256(pathlib.Path('/app/bin/padiflow-pelanggan-reader').read_bytes()).hexdigest(),'writer_sha256':hashlib.sha256(pathlib.Path('/app/bin/padiflow-jeda-kondisi').read_bytes()).hexdigest(),'source_token':SOURCE,'writer_default':os.environ.get('PADIFLOW_QC_PK_LUAR_WRITE_RUST','1')=='1','reader_default':os.environ.get('PADIFLOW_QC_PK_LUAR_LIST_RUST','1')=='1','react_default':os.environ.get('PADIFLOW_QC_PK_LUAR_LIST_REACT','1')=='1','ui_sha256':hashlib.sha256(pathlib.Path('/app/frontend/riwayat-navigasi/dist/riwayat-nav.js').read_bytes()).hexdigest(),'action_sha256':hashlib.sha256(pathlib.Path('/app/hmu_tampilan/static/aksi.js').read_bytes()).hexdigest(),'controller_sha256':hashlib.sha256(pathlib.Path('/app/app/web/static/qc-detail-kerangka.js').read_bytes()).hexdigest()}))"],capture=True)
        provenance=json.loads((work/'image_provenance.log').read_text());assert provenance['python']=='3.11.18' and provenance['commit']==PRODUCT and provenance['writer_default'] is True and provenance['reader_default'] is True and provenance['react_default'] is True and provenance['source_token']=='b4b42151a2f48ebb5ee1fe9d54f7a8e31e04547bcf29d1cb41607e5af0ee415b' and provenance['ui_sha256']=='e95a8c8d330d194ba41b9a6aee4b772d0101b4d8634de9c36225473c35dc4189' and provenance['action_sha256']=='2fb1c774cf6e081425d82b36d10dcb81f16e96b8d3e85400c0489116942c577f' and provenance['controller_sha256']=='10f7552a41df312ba3de1ae3b0b2eb234ff000f9429ff152ba4e0857b9c19a4f';receipt['runtime']=provenance
        dockerfile=work/'QA.Dockerfile'
        dockerfile.write_text('FROM '+image+'\nUSER root\nCOPY requirements-dev.txt /app/requirements-dev.txt\nCOPY tests /app/tests\nCOPY pytest.ini /app/pytest.ini\nRUN python -m pip install --no-cache-dir --index-url https://pypi.org/simple -r /app/requirements-dev.txt pytest==9.2.0 pytest-asyncio==1.5.0 psutil==7.2.2\nENV PLAYWRIGHT_BROWSERS_PATH=/opt/pw\nRUN python -m playwright install --with-deps webkit\n')
        command('build_qa',['docker','build','--progress=plain','--iidfile',str(work/'qa.iid'),'-f',str(dockerfile),'-t',qa,str(source)],420)
        qa_provenance=command('qa_provenance',['docker','run','--name','jeda-qa-source-'+owner,'--label',label,'--read-only','--entrypoint','python',qa,'-c',"import hashlib,json,pathlib,platform,os; from app.web.qc_pk_luar_list_contract import SOURCE; print(json.dumps({'python':platform.python_version(),'commit':pathlib.Path('/app/KOMIT').read_text(),'reader_sha256':hashlib.sha256(pathlib.Path('/app/bin/padiflow-pelanggan-reader').read_bytes()).hexdigest(),'writer_sha256':hashlib.sha256(pathlib.Path('/app/bin/padiflow-jeda-kondisi').read_bytes()).hexdigest(),'source_token':SOURCE,'writer_default':os.environ.get('PADIFLOW_QC_PK_LUAR_WRITE_RUST','1')=='1','reader_default':os.environ.get('PADIFLOW_QC_PK_LUAR_LIST_RUST','1')=='1','react_default':os.environ.get('PADIFLOW_QC_PK_LUAR_LIST_REACT','1')=='1','ui_sha256':hashlib.sha256(pathlib.Path('/app/frontend/riwayat-navigasi/dist/riwayat-nav.js').read_bytes()).hexdigest(),'action_sha256':hashlib.sha256(pathlib.Path('/app/hmu_tampilan/static/aksi.js').read_bytes()).hexdigest(),'controller_sha256':hashlib.sha256(pathlib.Path('/app/app/web/static/qc-detail-kerangka.js').read_bytes()).hexdigest()}))"],capture=True)
        assert json.loads(qa_provenance)==provenance
        config_hash=hashlib.sha256((source/'pytest.ini').read_bytes()).hexdigest()
        check_config="import hashlib,pathlib; assert hashlib.sha256(pathlib.Path('/app/pytest.ini').read_bytes()).hexdigest()=="+repr(config_hash)
        command('qa_config',['docker','run','--name','jeda-qa-config-'+owner,'--label',label,'--read-only','--entrypoint','python',qa,'-c',check_config],15)
        receipt['qa_pytest_config_sha256']=config_hash
        receipt['tenants']=[]
        for company in (141,142):
            name='uji_qc_pk_luar_list_image_'+str(company)
            command('create_'+str(company),['docker','exec',pgname,'psql','-U','fixture','-d','postgres','-c','CREATE DATABASE '+name],15)
            nameqa='jeda-qa-'+owner+'-'+str(company);containers.append(nameqa)
            url=f'postgresql+asyncpg://fixture:uji@127.0.0.1:{port}/{name}'
            env={'UJI_PG_URL':url,'DATABASE_URL':url,'HMU_COMPANY_ID':str(company),'HMU_RUANG_DATA':'b78522d0-4ff1-442f-9515-e5feb4a0000'+str(company-140),'HMU_SESI_LAMA_SAMPAI':'0','SECRET_KEY':'uji-jeda-writer-synthetic-only','PADIFLOW_RUST_BIN':'/app/bin/padiflow-pelanggan-reader','PADIFLOW_RUST_PELANGGAN':'1','PADIFLOW_RUST_QC_DETAIL':'1','PADIFLOW_RUST_QC_ESTIMATE':'1','PADIFLOW_JEDA_KONDISI_BIN':'/app/bin/padiflow-jeda-kondisi','PADIFLOW_JEDA_KONDISI_RUST':'1','PADIFLOW_JEDA_KONDISI_SOSOH_RUST':'1','PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST':'1','PADIFLOW_JEDA_HENTIKAN_GILING_RUST':'1','PADIFLOW_JEDA_LANJUTKAN_GILING_RUST':'1','PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST':'1','PADIFLOW_JEDA_LANJUTKAN_SOSOH_RUST':'1','PADIFLOW_JEDA_HENTIKAN_PENGERINGAN_RUST':'1','PADIFLOW_JEDA_LANJUTKAN_PENGERINGAN_RUST':'1','PADIFLOW_QC_SOSOH_HASIL_RUST':'1','PADIFLOW_QC_SOSOH_SAMPEL_RUST':'1','PADIFLOW_QC_SOSOH_BATAL_RUST':'1','HMU_CACHE_EPOCH':'/tmp/jeda-epoch','PADIFLOW_PELANGGAN_RUST':'0','PADIFLOW_RIWAYAT_RUST':'0','BUKTI_QC_DETAIL':'/tmp/evidence/ui','BUKTI_QC_REACT':'/tmp/evidence/qc-react','PLAYWRIGHT_BROWSERS_PATH':'/opt/pw','UJI_BROWSER':'webkit','UJI_IPHONE':'1','UJI_JEDA_BROWSER':'1'}
            args=['docker','run','--name',nameqa,'--label',label,'--network','host','--cap-drop','ALL','--security-opt','no-new-privileges','--memory','4g','--cpus','4','--pids-limit','192']
            for k,v in env.items():args.extend(['-e',k+'='+v])
            selectors=['tests/pg/test_qc_pk_luar_list_rust.py']
            if company==141:selectors.extend(['tests/pg/test_qc_giling_detail_rust.py::test_browser_existing_entrypoint_four_parts_dom_and_layout[admin-390]','tests/pg/test_qc_gabah_kering_detail.py::test_real_webkit_complete_native_dom_typography_and_navigation[operator-390]','tests/pg/test_qc_pk_luar_detail_rust.py::test_browser_existing_entrypoint_four_parts_dom_and_layout[admin-390]'])
            args.extend(['--entrypoint','python',qa,'-m','pytest',*selectors,'-q','--junitxml=/tmp/jeda-result.xml'])
            command('smoke_'+str(company),args,420)
            container_image=command('identity_'+str(company),['docker','inspect','--format','{{.Image}}',nameqa],capture=True).strip()
            identity((work/'qa.iid').read_text().strip(),container_image)
            report=work/('result-'+str(company)+'.xml')
            command('receipt_'+str(company),['docker','cp',nameqa+':/tmp/jeda-result.xml',str(report)])
            suites=ET.parse(report).getroot();cases=list(suites.iter('testcase'));assert len(cases)==(76 if company==141 else 73) and not list(suites.iter('failure')) and not list(suites.iter('error')) and not list(suites.iter('skipped'))
            receipt['tenants'].append({'company':company,'tests':len(cases),'failures':0,'image_id':container_image})
            command('drop_'+str(company),['docker','exec',pgname,'psql','-U','fixture','-d','postgres','-c','DROP DATABASE '+name],15)
        count=command('owned_databases',['docker','exec',pgname,'psql','-U','fixture','-d','postgres','-Atc',"SELECT count(*) FROM pg_database WHERE datname LIKE 'uji_qc_pk_luar_list_image_%'"],capture=True).strip();assert count=='0';receipt['owned_databases']=0
        success=True
    except Exception as e:
        receipt['failure']=str(e) if isinstance(e,(ValueError,RuntimeError)) else type(e).__name__
    finally:
        receipt.update(cleanup(label,tags))
        shutil.rmtree(work);receipt['private_work_removed']=not work.exists()
        receipt['seconds']=round(time.monotonic()-started,2)
        receipt['image_gate_pass']=success and receipt['owned_containers']==0 and receipt['owned_volumes']==0 and receipt['cleanup_failures']==0
        # Never promote unrelated performance/browser claims or strict acceptance from this gate.
        print('QC_PK_LUAR_LIST_IMAGE_RECEIPTS='+json.dumps(receipt,separators=(',',':')))
    return 0 if receipt['image_gate_pass'] else 1

def cleanup_only():
    runid=os.environ.get('GITHUB_RUN_ID','');attempt=os.environ.get('GITHUB_RUN_ATTEMPT','')
    if not runid.isdecimal() or not attempt.isdecimal():raise ValueError('CLEANUP_OWNER')
    owner=f'{runid}-{attempt}';label='padiflow.qc.pk.luar.list.gate='+owner
    r=cleanup(label,['padiflow-qc-pk-luar-list-qa:'+owner,'padiflow-qc-pk-luar-list-candidate:'+owner])
    unknown=0
    for p in pathlib.Path(os.environ['RUNNER_TEMP']).glob('qc-pk-luar-list-image-'+owner+'-*'):
        try:
            if p.is_symlink() or json.loads((p/'OWNER.json').read_text())!={'owner':owner}:unknown+=1;continue
            shutil.rmtree(p)
        except (OSError,ValueError):unknown+=1
    r['unknown_work_directories']=unknown
    print('QC_PK_LUAR_LIST_CLEANUP_RECEIPTS='+json.dumps(r),flush=True)
    return 0 if r['owned_containers']==0 and r['owned_volumes']==0 and r['cleanup_failures']==0 and unknown==0 else 1

if __name__=='__main__':raise SystemExit(cleanup_only() if sys.argv[1:]==['--cleanup-only'] else run())
