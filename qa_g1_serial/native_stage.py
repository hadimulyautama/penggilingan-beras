"""Owned GitHub Ubuntu rehearsal. No service, production env or registry upload.

The old simulation harness remains closed. This explicit native adapter uses
the same schedule/limits and tested payload parser with an external observer.
"""
from __future__ import annotations
import argparse
from datetime import datetime
import hashlib
import json
import math
import os
import platform
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid

from serial_runner import BASELINE,CANDIDATE,SCHEDULE

ROOT=Path(__file__).resolve().parent
COMMITS={'A':BASELINE,'B':CANDIDATE}
PYTHON='python@sha256:07d4824036af339fa1b6ef769cc99d9c10a141769538b52b3b597c84f7a7b535'
POSTGRES='postgres@sha256:e3d24f6906d0760bf4da0dae872415391ededefad23fd471c47dc53b0ddf3c42'
MIB=1024**2

def require(value,reason):
    if not value:raise RuntimeError(reason)

def percentile(values,p):
    a=sorted(values);pos=(len(a)-1)*p;i=int(pos)
    return a[i]+(a[min(i+1,len(a)-1)]-a[i])*(pos-i)

def helper_script(name):
    script=(ROOT/name).read_text()
    if name in ('plan_native.py','distribution_native.py'):
        dependency=(ROOT/'helper_native.py').read_text()
        script=("import types,sys\n_qa_helper=types.ModuleType('helper_native')\n"
                "sys.modules['helper_native']=_qa_helper\nexec(compile("+
                repr(dependency)+",'/qa-helper-native','exec'),_qa_helper.__dict__)\n"+script)
    return script

def benchmark_distribution(mode, marker):
    if mode == 'benchmark':
        require(marker == 'LEGACY_NULL_50', 'BENCHMARK_DISTRIBUTION_REQUIRED')
        return 50
    require(marker is None, 'DISTRIBUTION_MARKER_OUTSIDE_BENCHMARK')
    return None

def memory():
    values={x.split(':')[0]:int(x.split()[1])*1024 for x in Path('/proc/meminfo').read_text().splitlines() if x.split()[1].isdigit()}
    pressure=Path('/proc/pressure/memory').read_text()
    full=float(re.search(r'full avg10=([0-9.]+)',pressure)[1])
    swap=dict(x.split() for x in Path('/proc/vmstat').read_text().splitlines())
    return dict(available=values['MemAvailable'],total=values['MemTotal'],full_avg10=full,
        swap_in=int(swap['pswpin']),swap_out=int(swap['pswpout']))

def calibration(rows):
    """Observe post-transition cost for feasibility, not a steady-state claim.

    Twenty diagnostics include the observed prepared-plan transition. The
    original fresh-app4initial+25measured scenario stays equal for A/B.
    Insufficient late stability means no benchmark.
    """
    require(len(rows)==20,'CALIBRATION_COUNT')
    require(all(math.isfinite(r['http_ms']) and r['http_ms']>0 for r in rows),'CALIBRATION_NONFINITE_OR_ZERO')
    late=[r['http_ms'] for r in rows[16:20]]
    middle=[r['http_ms'] for r in rows[12:16]]
    ratio=max(late)/min(late)
    earlier=percentile(middle,.5);later=percentile(late,.5)
    return dict(stable=ratio<=1.25 and .8<=earlier/later<=1.25,
        late_max_min=ratio,middle_median_ms=earlier,late_median_ms=later,
        rule='requests17..20 max/min <=1.25; requests13..16/17..20 median within0.8..1.25',
        initial_reads_per_leg=4,steady_state_assumed_for_paired=False,
        scenario='Each fresh application receives4initial reads then25measured; automatic prepared-plan transition is retained')

class Run:
    def __init__(self,out,mode):
        self.benchmark_pct=benchmark_distribution(mode,os.environ.get('G1_BENCHMARK_DISTRIBUTION'))
        self.out=out;self.mode=mode;self.owner='g1-serial-'+secrets.token_hex(6)
        self.net=self.owner+'-net';self.pg=self.owner+'-pg';self.driver=self.owner+'-driver'
        self.db='uji_g1_serial_'+self.owner.removeprefix('g1-serial-')
        self.label='hmu.rehearsal.owner='+self.owner
        self.password=secrets.token_urlsafe(24);self.secret=secrets.token_urlsafe(32)
        self.envs={};self.images={};self.names=[];self.active=None;self.cancel=None
        self.app_cpus=1.5;self.pg_cpus=1 if mode=='diagnostic' else 2
        self.observations=[];self.stop_observer=threading.Event();self.thread=None
        self.state=dict(status='PREPARING',owner=self.owner,commits=COMMITS,mode=mode,
            production_access=False,production_image=False,alternative_rebuild=True,
            full_ci=False,aggregation_allowed=False,samples=[],calibration={},legs=[])
        self.state['executor']=dict(os=platform.platform(),architecture=platform.machine(),
            python=platform.python_version(),cpus=os.cpu_count(),workflow_sha=os.environ.get('GITHUB_SHA'),
            run_id=os.environ.get('GITHUB_RUN_ID'),postgres_image=POSTGRES,python_image=PYTHON)
        self.state['resource_profile']=dict(name='official_ubuntu_db_resource_trace',app_cpus=self.app_cpus,
            postgres_cpus=self.pg_cpus,driver_cpus=.25,minimum_host_cpus=4,
            app_mib=1024,postgres_mib=768,driver_mib=192,reserve_mib=256,
            comparable_to_mac_profile=False)
        self.state['protocol']=dict(paired_deadline_seconds=2400,calibration_deadline_seconds=1800,
            cleanup_seconds=35,measured_each=100,legs=8,initial_reads_per_leg=4,
            measured_per_leg=25,calibration_reads_each=20,minimum_gap_seconds=2.2,
            scenario='Fresh application29reads; prepared-plan transition included; no steady-state claim',
            old_mac_30minute_plan_unchanged=True)
        (self.out/'OWNERSHIP.json').write_text(json.dumps(dict(owner=self.owner,commits=COMMITS,synthetic_only=True)))
        self.private=self.out/'private';self.private.mkdir(mode=0o700)
        self.before_mem=memory();self.timed_start=None;self.deadline=None;self.last_body=0
        self.reference=None;self.interrupt=False
        self.cleaning=False;self.cleanup_deadline=None

    def redact(self,value):
        return str(value).replace(self.password,'[synthetic-password]').replace(self.secret,'[synthetic-secret]')

    def save(self):
        self.state['resource_observations']=self.observations
        (self.out/'RESULT.json').write_text(self.redact(json.dumps(self.state,indent=2)))

    def command(self,args,*,input=None,timeout=30,check=True):
        boundary=self.cleanup_deadline if self.cleaning else self.deadline
        if boundary is not None:
            remaining=boundary-time.monotonic()
            require(remaining>0,'CLEANUP_DEADLINE' if self.cleaning else 'RUN_DEADLINE')
            timeout=min(timeout,remaining)
        p=subprocess.run(args,input=input,capture_output=True,text=True,timeout=timeout)
        if check and p.returncode:raise RuntimeError(self.redact(args[0]+' '+args[1]+': '+p.stderr[-1600:]+p.stdout[-500:]))
        return p

    def docker(self,*args,**kw):return self.command(['docker',*args],**kw)

    def fileenv(self,name,values):
        path=self.private/name
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,'w') as f:
            for k,v in values.items():
                require('\n' not in str(v),'ENV_NEWLINE');f.write(k+'='+str(v)+'\n')
        return path

    def owned(self):
        return self.docker('ps','-aq','--filter','label='+self.label).stdout.split()

    def check(self):
        require(not self.interrupt,'CANCELLED')
        require(self.cancel is None,'RESOURCE_OBSERVER:'+str(self.cancel))
        if self.deadline:require(time.monotonic()<self.deadline,'RUN_DEADLINE')
        if self.thread:
            require(self.thread.is_alive() and self.observations and time.time()-self.observations[-1]['at']<=5,'STALE_OBSERVER')

    def cg(self,name):
        data=json.loads(self.docker('inspect',name).stdout)[0]
        pid=data['State']['Pid'];require(pid>0 and not data['State']['OOMKilled'],'APP_NOT_RUNNING_OR_OOM')
        path=Path('/sys/fs/cgroup')/Path('/proc/'+str(pid)+'/cgroup').read_text().split('0::',1)[1].strip().lstrip('/')
        require(path.is_relative_to('/sys/fs/cgroup'),'CGROUP_SCOPE')
        def value(key):return int((path/key).read_text())
        events={k:int(v) for k,v in (x.split() for x in (path/'memory.events').read_text().splitlines())}
        cpu={k:int(v) for k,v in (x.split() for x in (path/'cpu.stat').read_text().splitlines())}
        io=(path/'io.stat').read_text()
        return dict(current=value('memory.current'),peak=value('memory.peak'),limit=value('memory.max'),
            events=events,cpu=cpu,io=io,processes=len((path/'cgroup.procs').read_text().splitlines()))

    def dbstats(self):
        sql="SELECT json_build_object('connections',(SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()),'waiting_locks',(SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock'),'temp_bytes',temp_bytes,'temp_files',temp_files,'blks_read',blks_read,'blks_hit',blks_hit) FROM pg_stat_database WHERE datname=current_database()"
        return json.loads(self.docker('exec',self.pg,'psql','-U','fixture','-d',self.db,'-Atc',sql,timeout=3).stdout)

    def observe(self):
        while not self.stop_observer.is_set():
            try:
                m=memory();require(m['available']>=256*MIB and m['full_avg10']==0,'HOST_MEMORY_PRESSURE')
                require((m['swap_in'],m['swap_out'])==(self.before_mem['swap_in'],self.before_mem['swap_out']),'HOST_SWAP_ACTIVITY')
                allnames=self.docker('ps','--format','{{.Names}}',timeout=2).stdout.splitlines()
                require(all(n.startswith(self.owner+'-') for n in allnames),'FOREIGN_DOCKER_WORKLOAD')
                obs=dict(at=time.time(),host=m,app=None,app_name=self.active,
                    database=self.dbstats(),postgres=self.cg(self.pg))
                require(obs['postgres']['limit']==768*MIB and obs['postgres']['events'].get('oom',0)==0 and obs['postgres']['events'].get('oom_kill',0)==0,'POSTGRES_MEMORY_OR_OOM')
                require(obs['database']['waiting_locks']==0,'DATABASE_LOCK_WAIT')
                require(obs['database']['connections']<=10,'DATABASE_CONNECTION_LIMIT')
                name=self.active
                if name:
                    try:obs['app']=self.cg(name)
                    except Exception:
                        if self.active==name:raise
                    if obs['app']:
                        a=obs['app'];require(a['limit']==1024*MIB and a['peak']<=a['limit'],'APP_MEMORY_LIMIT')
                        require(a['events'].get('oom',0)==0 and a['events'].get('oom_kill',0)==0,'APP_OOM')
                self.observations.append(obs)
            except BaseException as e:
                self.cancel=self.redact(type(e).__name__+': '+str(e));return
            self.stop_observer.wait(1)

    def build(self,repo):
        inventories={};contexts=self.private/'contexts';contexts.mkdir()
        for label,sha in COMMITS.items():
            print('NATIVE_STAGE=build-start',label,sha,flush=True)
            require(self.command(['git','rev-parse',sha],timeout=5).stdout.strip()==sha,'SOURCE_ABSENT')
            context=contexts/label;context.mkdir()
            archive=self.private/(label+'.tar')
            with archive.open('wb') as f:subprocess.run(['git','archive',sha],cwd=repo,stdout=f,check=True)
            self.command(['tar','-xf',str(archive),'-C',str(context)])
            recipe=(context/'Dockerfile').read_text();require(recipe.count('FROM python:3.11-slim')==1,'BUILD_RECIPE_CHANGED')
            pinned=self.private/(label+'.Dockerfile');pinned.write_text(recipe.replace('FROM python:3.11-slim','FROM '+PYTHON))
            log=self.out/('build-'+label+'.log')
            p=self.command(['docker','build','--progress=plain','--build-arg','RAILWAY_GIT_COMMIT_SHA='+sha,'-f',str(pinned),'-t',self.owner+':'+label,str(context)],timeout=900,check=False)
            log.write_text(self.redact(p.stdout+p.stderr));require(p.returncode==0,'BUILD_FAILED:'+label)
            meta=json.loads(self.docker('image','inspect',self.owner+':'+label).stdout)[0]
            self.images[label]=meta['Id']
            require(meta['Config']['Entrypoint']==['/entrypoint.sh'] and meta['Config']['Cmd']==['python','-m','app.server'],'NATIVE_ENTRYPOINT_CHANGED')
            inventories[label]=self.docker('run','--rm','--network','none','--memory','128m','--entrypoint','python',meta['Id'],'-c',
                'import importlib.metadata as m,json;print(json.dumps(sorted((d.metadata["Name"],d.version) for d in m.distributions())))').stdout.strip()
            self.state.setdefault('builds',{})[label]=dict(image=meta['Id'],source=sha,layers=meta['RootFS']['Layers'],base=PYTHON)
            self.save()
            print('NATIVE_STAGE=build-complete',label,meta['Id'],flush=True)
        require(inventories['A']==inventories['B'],'DEPENDENCY_INVENTORIES_DIFFER')
        self.state['package_inventory']=json.loads(inventories['A'])
        shutil.rmtree(contexts)

    def helper(self,label,name,mode,prefix,*,extra=None):
        self.check();require(self.active is None,'HELPER_APP_OVERLAP')
        cname=self.owner+'-helper-'+secrets.token_hex(3);self.names.append(cname)
        args=['run','--rm','--name',cname,'--label',self.label,'--network',self.net,
            '--cpus','.5','--memory','512m','--memory-swap','512m','--pids-limit','128',
            '--env-file',str(self.envs[label]),'-e','FIXTURE_OWNER='+self.owner,'-e','BENCH_OP='+mode,
            '-e','FIXTURE_OP='+mode,'--entrypoint','python','-i',self.images[label],'-B','-']
        script=helper_script(name)
        p=self.docker(*args,input=script,timeout=240)
        rows=[x.split(prefix,1)[1] for x in p.stdout.splitlines() if x.startswith(prefix)]
        require(len(rows)==1,'HELPER_RESULT_MISSING:'+name)
        return json.loads(rows[0])

    def prepare(self):
        require(memory()['available']>=2240*MIB,'CAPACITY_BELOW_2240_MIB')
        require(not self.docker('ps','-q').stdout.strip(),'HOST_HAS_OTHER_CONTAINERS')
        self.docker('network','create','--internal','--label',self.label,self.net)
        net=json.loads(self.docker('network','inspect',self.net).stdout)[0]
        require(net['Internal'] and net['Labels'].get('hmu.rehearsal.owner')==self.owner,'NETWORK_ATTESTATION')
        volume=self.owner+'-data';self.docker('volume','create','--label',self.label,volume)
        pgfile=self.fileenv('pg.env',dict(POSTGRES_USER='fixture',POSTGRES_PASSWORD=self.password,
            POSTGRES_DB=self.db,POSTGRES_INITDB_ARGS='--auth-host=scram-sha-256 --auth-local=trust'))
        self.names.append(self.pg)
        self.docker('run','-d','--name',self.pg,'--label',self.label,'--network',self.net,
            '--memory','768m','--memory-swap','768m','--cpus',str(self.pg_cpus),'--pids-limit','128',
            '--env-file',str(pgfile),'--mount','type=volume,src='+volume+',dst=/var/lib/postgresql',POSTGRES)
        end=time.monotonic()+50
        while time.monotonic()<end:
            if not self.docker('exec',self.pg,'pg_isready','-h','127.0.0.1','-U','fixture','-d',self.db,check=False).returncode:break
            time.sleep(.4)
        else:raise RuntimeError('POSTGRES_STARTUP_TIMEOUT')
        profile_sql="SELECT json_build_object('version',current_setting('server_version_num'),'jit',current_setting('jit'),'work_mem',current_setting('work_mem'),'plan_cache_mode',current_setting('plan_cache_mode'))"
        self.state['database_profile']=json.loads(self.docker('exec',self.pg,'psql','-U','fixture','-d',self.db,'-Atc',profile_sql).stdout)
        require(self.state['database_profile']==dict(version='180006',jit='on',work_mem='4MB',plan_cache_mode='auto'),'PRE_SEED_LIVE_ENGINE_PROFILE_MISMATCH')
        room=str(uuid.uuid4())
        self.common=dict(DATABASE_URL=f'postgresql+asyncpg://fixture:{self.password}@{self.pg}:5432/{self.db}',
            SECRET_KEY=self.secret,APP_TIMEZONE='Asia/Jakarta',WEB_CONCURRENCY='1',
            DB_POOL_SIZE='2',DB_MAX_OVERFLOW='1',LAYANAN='app',PORT='8000',FIXTURE_RUANG_ID=room)
        self.envs['A']=self.fileenv('bootstrap.env',dict(self.common,RAILWAY_GIT_COMMIT_SHA=BASELINE))
        cname=self.owner+'-migration';self.names.append(cname)
        self.docker('run','--rm','--name',cname,'--label',self.label,'--network',self.net,
            '--memory','512m','--memory-swap','512m','--env-file',str(self.envs['A']),self.images['A'],'true',timeout=120)
        world=self.helper('A','fixture_ops.py','seed','FIXTURE_RESULT=')
        self.company=world['company_id']
        for label in COMMITS:
            self.envs[label]=self.fileenv(label+'.env',dict(self.common,RAILWAY_GIT_COMMIT_SHA=COMMITS[label],
                HMU_COMPANY_ID=self.company,HMU_RUANG_DATA=room,HMU_SESI_LAMA_SAMPAI='0',FIXTURE_WORLD=json.dumps(world)))
        if self.mode in ('plan','benchmark'):
            self.state['distribution_parameter_probe']=self.helper('A','distribution_native.py','distribution-probe','DISTRIBUTION_RESULT=')
        self.state['seed']=self.helper('A','scale_seed.py','scale','SCALE_RESULT=')
        if self.benchmark_pct is not None:
            self.state['benchmark_distribution']=self.helper('A','distribution_native.py','distribution-'+str(self.benchmark_pct),'DISTRIBUTION_RESULT=')
            self.state['protocol']['fixture_warehouse_null_percent']=self.benchmark_pct
            self.state['protocol']['distribution_reason']='Mixed historical scenario chosen before HTTP benchmark: current plan shows cold +2.45% median sum4 but post-prepare improvement; HTTP gate unchanged'
        print('NATIVE_STAGE=seed-complete',json.dumps(self.state['seed']),flush=True)
        self.names.append(self.driver)
        self.docker('run','-d','--name',self.driver,'--label',self.label,'--network',self.net,
            '--memory','192m','--memory-swap','192m','--cpus','.25','--pids-limit','64',
            '--entrypoint','python',self.images['A'],'-c','import time;time.sleep(4000)')
        for name in ('adapters.py','serial_runner.py','leg_driver.py'):
            self.docker('cp',str(ROOT/name),self.driver+':/tmp/'+name)
        self.state['preflight']=dict(host=memory(),resources_mib=dict(postgres=768,app=1024,driver=192,reserve=256),exclusive_runner=True)
        self.thread=threading.Thread(target=self.observe,daemon=True);self.thread.start()
        for _ in range(50):
            if self.observations:break
            time.sleep(.1)
        self.check();self.save()

    def verification(self,phase):
        started=time.monotonic()
        self.check();require(self.active is None,'VERIFY_APP_OVERLAP')
        snapshot=self.helper('A','helper_native.py','snapshot','SERIAL_HELPER_RESULT=')
        readers={k:self.helper(k,'helper_native.py','reader','SERIAL_HELPER_RESULT=') for k in COMMITS}
        keys=('received_hash','pending_hash','total_received','pending_count','page_size')
        require({k:readers['A'][k] for k in keys}=={k:readers['B'][k] for k in keys},'NATIVE_READER_PARITY')
        require(snapshot['settings']['server_version'].split()[0]=='18.6' and snapshot['settings']['jit']=='on' and snapshot['settings']['work_mem']=='4MB' and snapshot['settings']['plan_cache_mode']=='auto','LIVE_ENGINE_PROFILE_MISMATCH')
        result=dict(tables=snapshot['tables'],settings=snapshot['settings'],reader={k:readers['A'][k] for k in keys})
        (self.out/('VERIFICATION-'+phase+'.json')).write_text(json.dumps(result,indent=2))
        self.state.setdefault('verification_stages',[]).append(dict(phase=phase,seconds=time.monotonic()-started))
        return result

    def start(self,label,leg):
        self.check();require(self.active is None,'SERIAL_APP_OVERLAP')
        cname=self.owner+'-leg-'+str(leg)+'-'+label.lower();self.names.append(cname)
        started=time.monotonic()
        self.docker('run','-d','--name',cname,'--label',self.label,'--network',self.net,
            '--memory','1024m','--memory-swap','1024m','--cpus',str(self.app_cpus),'--pids-limit','160',
            '--env-file',str(self.envs[label]),self.images[label])
        self.active=cname
        actual=json.loads(self.docker('inspect',cname).stdout)[0];hc=actual['HostConfig']
        require(actual['Image']==self.images[label] and actual['Config']['Labels'].get('hmu.rehearsal.owner')==self.owner,'APP_IMAGE_OR_OWNER')
        require(actual['Config']['Entrypoint']==['/entrypoint.sh'] and actual['Config']['Cmd']==['python','-m','app.server'],'APP_NATIVE_COMMAND')
        require(hc['Memory']==1024*MIB and hc['MemorySwap']==1024*MIB and hc['NanoCpus']==int(self.app_cpus*1000000000) and hc['PidsLimit']==160,'APP_LIMIT_ATTESTATION')
        require(hc['NetworkMode']==self.net and not hc.get('PortBindings') and not hc.get('Privileged') and not hc.get('Binds'),'APP_NETWORK_OR_MOUNT')
        code="import urllib.request,json;r=urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=2);print(json.dumps(dict(status=r.status,cache_control=r.headers.get('cache-control'),body=json.loads(r.read()))))"
        while time.monotonic()-started<100:
            self.check()
            p=self.docker('exec',cname,'python','-B','-c',code,timeout=4,check=False)
            if p.returncode==0:
                wire=json.loads(p.stdout);h=wire['body']
                if h['status']=='ok':
                    require(wire['status']==200 and 'no-store' in wire['cache_control'],'HEALTH_CACHE_POLICY')
                    require(h['build']['commit']==COMMITS[label] and h['company_id']==self.company and h['skema']['selaras'],'HEALTH_IDENTITY')
                    require(h['health_schema']==1 and h['app']=='padiflow','HEALTH_SCHEMA')
                    stamp=datetime.fromisoformat(h['checked_at'].replace('Z','+00:00'))
                    require(stamp.tzinfo is not None and -5<=time.time()-stamp.timestamp()<=90,'HEALTH_FRESHNESS')
                    break
            time.sleep(.4)
        else:raise RuntimeError('APP_READINESS_TIMEOUT')
        self.state['legs'].append(dict(leg=leg,variant=label,source=COMMITS[label],startup_seconds=time.monotonic()-started,health=h,postgres_before=self.cg(self.pg),postgres_cpus=self.pg_cpus))
        return cname

    def stop(self,name):
        self.check();stats=self.cg(name);started=time.monotonic()
        # Stop observation of the cgroup before it disappears, keep all past samples.
        self.active=None
        self.docker('stop','--time','25',name,timeout=30)
        d=json.loads(self.docker('inspect',name).stdout)[0]
        require(d['State']['ExitCode']==0 and not d['State']['OOMKilled'],'APP_UNCLEAN_EXIT')
        logs=self.docker('logs',name,check=False)
        (self.out/(name+'-startup.log')).write_text(self.redact(logs.stdout+logs.stderr))
        self.docker('rm',name)
        self.state['legs'][-1].update(memory=stats,graceful_exit=0,stopped=True,
            stop_seconds=time.monotonic()-started,postgres_after=self.cg(self.pg))

    def drive(self,label,leg,count,access,warmups=None):
        name=self.start(label,leg);rows=[]
        cfg=dict(owner=self.owner,target=name,count=count,warmups=8 if count==8 else 4,
            cookies={access[label]['cookie_name']:access[label]['cookie'],access[label]['csrf_name']:access[label]['csrf']},
            caps=[x['cap'] for x in access.values()],last_body_mono=self.last_body,
            deadline_mono=self.deadline)
        cfg['warmups']=warmups if warmups is not None else (4 if count in (20,29) else count)
        p=subprocess.Popen(['docker','exec','-i','-w','/tmp',self.driver,'python','-u','-B','/tmp/leg_driver.py'],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        p.stdin.write(json.dumps(cfg));p.stdin.close()
        # Reading output is blocking at most the25s HTTP limit; observer runs independently.
        try:
            for line in p.stdout:
                self.check()
                if not line.startswith('SERIAL_ROW='):continue
                row=json.loads(line.split('=',1)[1]);row.update(variant=label,source=COMMITS[label],leg=leg)
                self.last_body=row['last_body_mono']
                if self.reference is None:self.reference=row['business_sha256']
                require(row['business_sha256']==self.reference,'HTTP_BUSINESS_PARITY')
                rows.append(row)
            p.wait(timeout=5);require(p.returncode==0,'DRIVER_ERROR:'+p.stderr.read()[-700:])
            require(len(rows)==count,'PARTIAL_LEG_NO_AGGREGATE');self.check()
        finally:
            if p.poll() is None:p.kill();p.wait(timeout=5)
        self.stop(name)
        # Preserve the already-issued initial reads for a separate cold-read
        # guard. This adds no requests and stays outside each HTTP timer.
        self.state.setdefault('http_legs',[]).append(dict(leg=leg,variant=label,source=COMMITS[label],rows=rows))
        return rows

    def exercise(self):
        # Calibration is preparation, separately bounded and never benchmark data.
        # The dedicated official Ubuntu protocol has a40 minute measurement
        # window, independently bounded from preparation and cleanup,
        # including both verifications, all8 starts/stops and32 warmup reads.
        self.timed_start=time.monotonic();self.deadline=self.timed_start+1800
        before=self.verification('before')
        access={k:self.helper(k,'helper_native.py','access','SERIAL_HELPER_RESULT=') for k in COMMITS}
        if self.mode=='plan':
            self.state['sql_plan_diagnostic']=[]
            for pct,order in ((0,'AB'),(50,'BA'),(100,'AB')):
                distribution=self.helper('A','distribution_native.py','distribution-'+str(pct),'DISTRIBUTION_RESULT=')
                reads={label:self.helper(label,'plan_native.py','plan','PLAN_RESULT=') for label in order}
                require(reads['A']['business_sha256']==reads['B']['business_sha256'],'PLAN_NATIVE_RESULT_MISMATCH')
                require(reads['A']['settings']==reads['B']['settings'],'PLAN_CONFIGURATION_MISMATCH')
                self.state['sql_plan_diagnostic'].append(dict(distribution=distribution,order=order,reads=reads))
                self.save();print('NATIVE_STAGE=source-plan-case',pct,flush=True)
            self.state['distribution_restored']=self.helper('A','distribution_native.py','distribution-0','DISTRIBUTION_RESULT=')
            after=self.verification('after');require(before==after,'PLAN_TRACE_TABLE_OR_READER_DRIFT')
            self.check();self.state.update(status='PASS_NATIVE_PLAN_DIAGNOSTIC',integrity_identical=True,aggregation_allowed=False,elapsed_seconds=time.monotonic()-self.timed_start)
            self.save();return
        if self.mode=='diagnostic':
            self.state['diagnostics']=[]
            for leg,cpus in enumerate((1,2),1):
                self.check();require(self.active is None,'PG_RESOURCE_CHANGE_WHILE_APP_ACTIVE')
                pgmeta=json.loads(self.docker('inspect',self.pg).stdout)[0]
                require(pgmeta['Config']['Labels'].get('hmu.rehearsal.owner')==self.owner,'FOREIGN_POSTGRES_RESOURCE')
                self.docker('update','--cpus',str(cpus),self.pg)
                pgmeta=json.loads(self.docker('inspect',self.pg).stdout)[0]
                require(pgmeta['HostConfig']['NanoCpus']==cpus*1000000000 and pgmeta['HostConfig']['Memory']==768*MIB,'POSTGRES_CPU_ATTESTATION')
                self.pg_cpus=cpus
                rows=self.drive('A',leg,20,access)
                self.state['diagnostics'].append(dict(leg=leg,source=BASELINE,postgres_cpus=cpus,app_cpus=self.app_cpus,rows=rows))
                self.save();print('NATIVE_STAGE=resource-diagnostic-complete',leg,cpus,flush=True)
            after=self.verification('after');require(before==after,'DIAGNOSTIC_TABLE_OR_READER_DRIFT')
            self.check();self.state.update(status='PASS_NATIVE_DIAGNOSTIC',integrity_identical=True,aggregation_allowed=False,elapsed_seconds=time.monotonic()-self.timed_start)
            self.save();return
        for index,label in enumerate('AB',1):
            rows=self.drive(label,index,20,access,warmups=20)
            self.state['calibration'][label]=dict(rows=rows,decision=calibration(rows));self.save()
        require(all(x['decision']['stable'] for x in self.state['calibration'].values()),'WARMUP_NOT_STABLE_NO_BENCHMARK')
        peaks=[l['memory']['peak'] for l in self.state['legs']]
        require(max(peaks)<1024*MIB,'APP_CALIBRATION_MEMORY_LIMIT')
        self.state['calibration_accepted']=dict(initial_reads_per_leg=4,app_memory_mib=1024,
            criteria='requests13..20 stable; no OOM/swap/pressure; peak below limit',
            steady_state_assumed=False,prepared_transition_included_in_measured_scenario=True)
        # Exact rebuilt baseline starts cleanly again after the candidate. One
        # read-only operator GET also verifies payload after this rollback.
        self.state['rollback_probe']=self.drive('A',3,1,access)
        after=self.verification('after-calibration');require(before==after,'CALIBRATION_TABLE_OR_READER_DRIFT')
        self.state['calibration_elapsed_seconds']=time.monotonic()-self.timed_start
        print('NATIVE_STAGE=calibration-pass',json.dumps({k:x['decision'] for k,x in self.state['calibration'].items()}),flush=True)
        if self.mode=='benchmark':
            # Equal inputs/profile for both variants. This bound uses maxima
            # only as a feasibility estimate, never as a p95/p99 claim.
            request_expected=sum(sum(r['http_ms'] for r in self.state['calibration'][k]['rows'][12:])/8/1000*116 for k in COMMITS)
            request_upper=sum(max(r['http_ms'] for r in self.state['calibration'][k]['rows'][12:])/1000*116 for k in COMMITS)
            lifecycle_bound=8*max(l['startup_seconds']+l['stop_seconds'] for l in self.state['legs'])
            verification_bound=2*max(v['seconds'] for v in self.state['verification_stages'])
            estimate=request_expected+231*2.2+lifecycle_bound+verification_bound
            self.state['paired_feasibility']=dict(expected_seconds=estimate,
                observed_max_scenario_seconds=request_upper+231*2.2+lifecycle_bound+verification_bound,
                verification_bound_seconds=verification_bound,method='Planning only: equal-volume post-transition diagnostic means and measured lifecycle/verification; hard2400s deadline remains independent of estimate')
            require(estimate<2400,'CALIBRATED_PROTOCOL_EXCEEDS_DEADLINE')
            self.timed_start=time.monotonic();self.deadline=self.timed_start+2400
            before=self.verification('before-paired')
            for leg,label in enumerate(SCHEDULE,4):
                rows=self.drive(label,leg,29,access)
                self.state['samples'].extend(r for r in rows if r['measured'])
                self.save();print('COMPLETE_LEG',leg,label,flush=True)
        after=self.verification('after');require(before==after,'BUSINESS_TABLE_OR_READER_DRIFT')
        self.check()
        if self.mode=='benchmark':
            require(all(sum(r['variant']==k for r in self.state['samples'])==100 for k in COMMITS),'SAMPLE_COUNT')
            self.state['summary']={}
            for k in COMMITS:
                rows=[r for r in self.state['samples'] if r['variant']==k]
                self.state['summary'][k]=dict(n=len(rows),http_ms={p:percentile([r['http_ms'] for r in rows],v) for p,v in [('p50',.5),('p95',.95),('p99',.99)]},
                    sql_count=sorted(set(r['sql_count'] for r in rows)),bytes=sorted(set(r['bytes'] for r in rows)))
        self.state.update(status='PASS_NATIVE_'+self.mode.upper(),aggregation_allowed=self.mode=='benchmark',elapsed_seconds=time.monotonic()-self.timed_start,integrity_identical=True,p99_exploratory=True)
        self.save()

    def cleanup(self):
        self.cleaning=True;self.cleanup_deadline=time.monotonic()+35
        self.stop_observer.set()
        if self.thread:self.thread.join(timeout=5)
        errors=[]
        for cid in self.owned():
            d=json.loads(self.docker('inspect',cid).stdout)[0]
            require(d['Config']['Labels'].get('hmu.rehearsal.owner')==self.owner,'CLEANUP_FOREIGN_CONTAINER')
            if self.docker('rm','-f',cid,check=False).returncode:errors.append(cid)
        for kind,name in [('volume',self.owner+'-data'),('network',self.net)]:
            p=self.docker(kind,'inspect',name,check=False)
            if p.returncode:continue
            d=json.loads(p.stdout)[0];require(d['Labels'].get('hmu.rehearsal.owner')==self.owner,'CLEANUP_FOREIGN_RESOURCE')
            if self.docker(kind,'rm',name,check=False).returncode:errors.append(name)
        for label in self.images:
            self.docker('image','rm',self.owner+':'+label,check=False)
        shutil.rmtree(self.private)
        remaining=self.owned()
        self.state['cleanup']=dict(verified=not errors and not remaining,errors=errors,remaining_containers=remaining,private_files_removed=True,slot='RETURNED_CLEAN' if not errors and not remaining else 'UNCERTAIN')
        self.save()

def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--mode',choices=['calibration','benchmark','diagnostic','plan'],required=True);a=p.parse_args()
    require(sys.platform=='linux' and os.environ.get('GITHUB_ACTIONS')=='true' and os.environ.get('RUNNER_OS')=='Linux','OFFICIAL_UBUNTU_ACTIONS_ONLY')
    require(os.environ.get('G1_NATIVE_ADMISSION')=='SYNTHETIC_D306_SERIAL_ONLY','NATIVE_ADMISSION_REQUIRED')
    pre=memory()
    require(pre['available']>=2240*MIB and pre['full_avg10']==0,'PRE_BUILD_MEMORY_GATE')
    require(os.cpu_count()>=4,'OFFICIAL_HOST_REQUIRES_FOUR_CPUS')
    require(shutil.disk_usage(Path.cwd()).free>=4*1024**3,'PRE_BUILD_DISK_BELOW_4_GIB')
    require(not subprocess.check_output(['docker','ps','-q'],text=True).strip(),'PRE_BUILD_DOCKER_BUSY')
    a.out.mkdir(parents=True,exist_ok=False);r=Run(a.out,a.mode)
    signal.signal(signal.SIGTERM,lambda *_:setattr(r,'interrupt',True))
    try:
        r.build(Path.cwd());r.prepare();r.exercise()
    except BaseException as e:
        r.state.update(status='INVALID_NO_AGGREGATE',aggregation_allowed=False,error=r.redact(type(e).__name__+': '+str(e)));r.save();raise
    finally:
        try:r.cleanup()
        except BaseException as e:
            r.state.update(status='CLEANUP_UNCERTAIN',aggregation_allowed=False,
                cleanup=dict(verified=False,error=r.redact(str(e))))
            r.save();raise

if __name__=='__main__':main()
