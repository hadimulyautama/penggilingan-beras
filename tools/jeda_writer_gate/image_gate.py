"""One bounded Docker image gate; no deploy, exports, artifact/cache upload, or real data."""
import hashlib,json,os,pathlib,re,shutil,subprocess,tempfile,time,urllib.request,xml.etree.ElementTree as ET
BASE='515c38a197a3d3caaf01fd96870b909758d32947'
PRODUCT='843318c1e1ac757b18e3f0d0589fb3eaeb6b3f13'
TREE='a423a0f9a07df977ed6d2d5919a8dcea5014a369'
REPO='hadimulyautama/penggilingan-beras'
PG='postgres:18.6@sha256:e3d24f6906d0760bf4da0dae872415391ededefad23fd471c47dc53b0ddf3c42'
REF='refs/heads/codex/padiflow-jeda-kondisi-image-20261219'
ALLOWED={'.github/workflows/uji-rust-pelanggan.yml','tools/jeda_writer_gate/image_gate.py'}
SELECT='native_oracle_actual_unicode or flag_rollback_cross_writer_replay or full_web_lifecycle_four_workers'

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

def run():
    root=pathlib.Path.cwd();started=time.monotonic();end=started+2460
    runid=os.environ.get('GITHUB_RUN_ID','');attempt=os.environ.get('GITHUB_RUN_ATTEMPT','')
    if not runid.isdecimal() or attempt!='1':raise ValueError('ONE_ATTEMPT_ONLY')
    owner=f'{runid}-{attempt}';label='padiflow.jeda.gate='+owner
    work=pathlib.Path(tempfile.mkdtemp(prefix='jeda-image-'+owner+'-',dir=os.environ['RUNNER_TEMP']))
    receipt={'contract':'jeda-condition-image-v1','source':PRODUCT,'tree':TREE,'base':BASE,'synthetic_only':True,'phases':[],'promotable':False}
    containers=[];tags=[];success=False;free0=shutil.disk_usage(root).free
    def command(phase,args,limit=60,capture=False):
        free=shutil.disk_usage(root).free
        if free<12*1024**3 or free0-free>24*1024**3:raise RuntimeError('DISK_GUARD')
        left=end-time.monotonic()-60
        if left<2:raise RuntimeError('BUDGET_GUARD')
        out=work/(phase+'.log');t=time.monotonic()
        receipt['current_phase']=phase
        try:
            with out.open('wb') as log:
                p=subprocess.run(args,stdout=log,stderr=subprocess.STDOUT,timeout=min(limit,left))
        except subprocess.TimeoutExpired:
            receipt['phases'].append({'phase':phase,'exit':'timeout','seconds':round(time.monotonic()-t,2)})
            raise RuntimeError('COMMAND_TIMEOUT:'+phase)
        receipt['phases'].append({'phase':phase,'exit':p.returncode,'seconds':round(time.monotonic()-t,2)})
        if p.returncode:raise RuntimeError('COMMAND_FAILED:'+phase)
        return out.read_text() if capture else None
    try:
        if free0<36*1024**3:raise RuntimeError('START_DISK_GUARD')
        remote=json.load(urllib.request.urlopen(f'https://api.github.com/repos/{REPO}/git/ref/heads/main',timeout=15))['object']['sha']
        product=subprocess.check_output(['git','rev-parse','HEAD^'],text=True).strip()
        tree=subprocess.check_output(['git','rev-parse',product+'^{tree}'],text=True).strip()
        changed=subprocess.check_output(['git','diff','--name-only','HEAD^','HEAD'],text=True).splitlines()
        preflight(os.environ,product,tree,product,changed,remote)
        command('engine',['docker','version','--format','{{.Server.Version}}'],capture=True)
        image='padiflow-jeda-candidate:'+owner;qa='padiflow-jeda-qa:'+owner;tags.extend([qa,image])
        iid=work/'candidate.iid'
        command('build_candidate',['docker','build','--iidfile',str(iid),'--build-arg','RAILWAY_GIT_COMMIT_SHA='+PRODUCT,'-t',image,'.'],1800)
        image_id=iid.read_text().strip()
        actual=command('inspect_candidate',['docker','image','inspect','--format','{{.Id}}',image],capture=True).strip();identity(image_id,actual)
        receipt['image_id']=image_id
        platform=command('image_platform',['docker','image','inspect','--format','{{.Os}}/{{.Architecture}}',image],capture=True).strip();assert platform=='linux/amd64';receipt['platform']=platform
        cfg=json.loads(command('image_config',['docker','image','inspect','--format','{{json .Config}}',image],capture=True));assert 'PADIFLOW_JEDA_KONDISI_RUST=1' in cfg['Env'];assert cfg['Cmd']==['python','-m','app.server'] and cfg['Entrypoint']==['/entrypoint.sh'];receipt['active_default']=True
        if end-time.monotonic()<480:raise RuntimeError('SMOKE_RESERVE_GUARD')
        command('image_provenance',['docker','run','--name','jeda-source-'+owner,'--label',label,'--read-only','--entrypoint','python',image,'-c',"import hashlib,json,pathlib,platform; p=pathlib.Path('/app/bin/padiflow-jeda-kondisi'); assert p.is_file(); print(json.dumps({'python':platform.python_version(),'commit':pathlib.Path('/app/KOMIT').read_text(),'writer_sha256':hashlib.sha256(p.read_bytes()).hexdigest()}))"],capture=True)
        provenance=json.loads((work/'image_provenance.log').read_text());assert provenance['commit']==PRODUCT;receipt['runtime']=provenance
        dockerfile=work/'QA.Dockerfile'
        dockerfile.write_text('FROM '+image+'\nUSER root\nCOPY requirements-dev.txt /app/requirements-dev.txt\nCOPY tests /app/tests\nRUN python -m pip install --no-cache-dir --index-url https://pypi.org/simple -r /app/requirements-dev.txt pytest==9.2.0 pytest-asyncio==1.5.0 psutil==7.2.2\n')
        command('build_qa',['docker','build','--iidfile',str(work/'qa.iid'),'-f',str(dockerfile),'-t',qa,'.'],180)
        qa_provenance=command('qa_provenance',['docker','run','--name','jeda-qa-source-'+owner,'--label',label,'--read-only','--entrypoint','python',qa,'-c',"import hashlib,json,pathlib,platform; p=pathlib.Path('/app/bin/padiflow-jeda-kondisi'); print(json.dumps({'python':platform.python_version(),'commit':pathlib.Path('/app/KOMIT').read_text(),'writer_sha256':hashlib.sha256(p.read_bytes()).hexdigest()}))"],capture=True)
        assert json.loads(qa_provenance)==provenance
        command('pull_pg',['docker','pull',PG],90)
        pgname='jeda-pg-'+owner;containers.append(pgname)
        command('pg_start',['docker','run','-d','--name',pgname,'--label',label,'--memory','1g','--cpus','1','-e','POSTGRES_USER=fixture','-e','POSTGRES_PASSWORD=uji','-e','POSTGRES_DB=postgres','-p','127.0.0.1::5432',PG],30)
        for n in range(60):
            p=subprocess.run(['docker','exec',pgname,'pg_isready','-U','fixture','-d','postgres'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=2)
            if p.returncode==0:break
            time.sleep(.5)
        else:raise RuntimeError('PG_READINESS')
        version=command('pg_version',['docker','exec',pgname,'psql','-U','fixture','-d','postgres','-Atc','SHOW server_version'],capture=True).strip();assert version.startswith('18.6');receipt['postgres']=version
        port=command('pg_port',['docker','port',pgname,'5432/tcp'],capture=True).strip();assert port.startswith('127.0.0.1:');port=int(port.rsplit(':',1)[1])
        receipt['tenants']=[]
        for company in (141,142):
            name='uji_jeda_image_'+str(company)
            command('create_'+str(company),['docker','exec',pgname,'psql','-U','fixture','-d','postgres','-c','CREATE DATABASE '+name],15)
            nameqa='jeda-qa-'+owner+'-'+str(company);containers.append(nameqa)
            url=f'postgresql+asyncpg://fixture:uji@127.0.0.1:{port}/{name}'
            env={'UJI_PG_URL':url,'DATABASE_URL':url,'HMU_COMPANY_ID':str(company),'HMU_RUANG_DATA':'b78522d0-4ff1-442f-9515-e5feb4a0000'+str(company-140),'HMU_SESI_LAMA_SAMPAI':'0','SECRET_KEY':'uji-jeda-writer-synthetic-only','PADIFLOW_JEDA_KONDISI_BIN':'/app/bin/padiflow-jeda-kondisi','PADIFLOW_JEDA_KONDISI_RUST':'1','PADIFLOW_PELANGGAN_RUST':'0','PADIFLOW_RIWAYAT_RUST':'0','BUKTI_JEDA_WRITER':'/tmp/evidence/ui'}
            args=['docker','run','--name',nameqa,'--label',label,'--network','host','--cap-drop','ALL','--security-opt','no-new-privileges','--memory','4g','--cpus','4','--pids-limit','192']
            for k,v in env.items():args.extend(['-e',k+'='+v])
            args.extend(['--entrypoint','python',qa,'-m','pytest','tests/pg/test_jeda_kondisi_rust.py','-k',SELECT,'-q','--junitxml=/tmp/jeda-result.xml'])
            command('smoke_'+str(company),args,120)
            container_image=command('identity_'+str(company),['docker','inspect','--format','{{.Image}}',nameqa],capture=True).strip()
            identity((work/'qa.iid').read_text().strip(),container_image)
            report=work/('result-'+str(company)+'.xml')
            command('receipt_'+str(company),['docker','cp',nameqa+':/tmp/jeda-result.xml',str(report)])
            suites=ET.parse(report).getroot();cases=list(suites.iter('testcase'));assert len(cases)==3 and not list(suites.iter('failure')) and not list(suites.iter('error')) and not list(suites.iter('skipped'))
            receipt['tenants'].append({'company':company,'tests':3,'failures':0,'image_id':container_image})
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

if __name__=='__main__':raise SystemExit(run())
