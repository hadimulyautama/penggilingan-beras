"""Dormant native recipes, exercised ONLY through injected fake I/O.

No allocation on import/construction. SerialRunner still rejects real adapters.
Live command/HTTP bridges additionally remain unconditionally closed here.
The PostgreSQL fixture/seed and external resource observer are NOT provisioned.
"""
from __future__ import annotations
import asyncio
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from serial_runner import BASELINE, CANDIDATE, InvalidRun, Response

LABEL='hmu.rehearsal.owner'
TRANSIENT='hmu.rehearsal.transient=true'
REQUEST='/barang-masuk?status=diterima&batas=20'

def require(value, reason):
    if not value: raise InvalidRun(reason)

def sha(value): return isinstance(value,str) and bool(re.fullmatch(r'[a-f0-9]{64}',value))

@dataclass(frozen=True)
class Image:
    digest: str
    source: str
    env_file: str
    env_sha256: str

@dataclass(frozen=True)
class Config:
    owner: str
    network: str
    images: dict
    company_id: int
    schema: str
    workspace: str
    page_path: str = REQUEST
    app_memory_bytes: int = 1024*1024*1024
    app_cpus_nano: int = 750000000
    app_pids: int = 160
    fixture_tickets: int = 100000

    def validate(self):
        require(bool(re.fullmatch('g1-serial-[a-f0-9]{12}',self.owner)),'INVALID_RUN_OWNER')
        require(self.network==self.owner+'-net','NOT_OWNED_INTERNAL_NETWORK')
        require(type(self.company_id) is int and self.company_id>0 and self.schema,'MISSING_FIXTURE_IDENTITY')
        require(set(self.images)=={'A','B'},'TWO_EXACT_VARIANTS_REQUIRED')
        require(self.fixture_tickets==100000,'FIXTURE_VOLUME_CHANGED')
        require((self.app_memory_bytes,self.app_cpus_nano,self.app_pids)==(1073741824,750000000,160),'RESOURCE_PROPOSAL_CHANGED')
        for label,commit in [('A',BASELINE),('B',CANDIDATE)]:
            image=self.images[label]
            require(bool(re.fullmatch('sha256:[a-f0-9]{64}',image.digest)) and image.source==commit,'UNPINNED_IMAGE_OR_SOURCE')
            require(sha(image.env_sha256),'UNPINNED_ENV_FILE')
            path=Path(image.env_file)
            require(path.is_absolute() and path.is_relative_to(Path(self.workspace)/'runtime'/self.owner),'ENV_OUTSIDE_OWNED_RUNTIME')
        require(self.images['A'].digest!=self.images['B'].digest,'SAME_IMAGE_FOR_TWO_VARIANTS')
        require(self.page_path==REQUEST,'REQUEST_CONTRACT_CHANGED')

    def image(self,target):
        require(target.owner==self.owner and target.variant in self.images,'FOREIGN_TARGET')
        image=self.images[target.variant]
        require(target.source==image.source and 1<=target.leg<=8,'TARGET_SOURCE_OR_LEG')
        return image

@dataclass(frozen=True)
class Completed:
    code: int
    stdout: str = ''
    stderr: str = field(default='',repr=False)

@dataclass(frozen=True)
class WireReply:
    status: int
    headers: dict
    body: bytes = field(repr=False)
    headers_ms: float = 0

class LiveCommands:
    simulated=False
    async def run(self,*args,**kwargs):
        raise InvalidRun('LIVE_PROCESS_EXECUTION_NOT_ADMITTED')

class LiveWireFactory:
    simulated=False
    async def open(self,*args,**kwargs):
        raise InvalidRun('LIVE_HTTP_EXECUTION_NOT_ADMITTED')

class FileControl:
    """Cached external observer/lease; no probing inside HTTP timer.

    Missing/stale/nonfinite telemetry is failure, not zero/healthy. This adapter
    doesn't create the observer or renew a lease. Lajur release is a prerequisite.
    """
    def __init__(self, owner, now, read):
        self.owner=owner;self.now=now;self.read=read;self.observations=[]

    def check(self):
        try:
            d=self.read();now=self.now()
            require(d['owner']==self.owner and d['slot']=='EXCLUSIVE_RELEASED_TO_FLOW' and d['cancelled'] is False,'LEASE_OWNER_SLOT_OR_CANCEL')
            require(type(d['lease_at']) in (int,float) and 0<=now-d['lease_at']<90,'LEASE_EXPIRED')
            require(type(d['observed_at']) in (int,float) and 0<=now-d['observed_at']<=5,'RESOURCE_OBSERVATION_STALE')
            require(d['capacity_gate'] is True and d['foreign_workload'] is False,'CAPACITY_OR_FOREIGN_WORKLOAD')
            require(d['reserved_mib']>=2240 and d['available_mib']>=256 and d['swap_delta']==0 and d['pressure']=='normal','RESOURCE_HEADROOM_OR_PRESSURE')
            require(d['oom_kill']==0 and d['oom']==0 and d['memory_current']>=0 and d['memory_peak']>=d['memory_current'],'OOM_OR_INVALID_MEMORY')
            require(d['memory_limit']==1073741824 and d['memory_peak']<=d['memory_limit'],'RESOURCE_LIMIT_OR_PEAK')
            require(d['connection_gate'] is True and d['lock_gate'] is True and d['io_gate'] is True,'POOL_LOCK_IO_GATE')
            # NaN and infinity must not be admitted by loose comparisons.
            import math
            require(all(type(d[k]) in (int,float) and math.isfinite(d[k]) for k in ('lease_at','observed_at','reserved_mib','available_mib','swap_delta','oom','oom_kill','memory_current','memory_peak','memory_limit')),'RESOURCE_NONFINITE')
        except (KeyError,TypeError,ValueError,OSError):
            raise InvalidRun('LEASE_OR_RESOURCE_EVIDENCE_UNAVAILABLE') from None
        self.observations.append(dict(at=now,current=d['memory_current'],peak=d['memory_peak']))

class DockerProcesses:
    """Complete native command recipe, no entrypoint/worker substitution."""
    def __init__(self,config,commands,wire,clock,control,read_env):
        config.validate();self.cfg=config;self.cmd=commands;self.wire=wire
        self.clock=clock;self.control=control;self.targets={};self.attested={};self.health_clients={}
        self.read_env=read_env
        self.simulated=commands.simulated is True and wire.simulated is True

    async def command(self,*args,timeout=5):
        r=await self.cmd.run(('docker',*args),timeout=timeout)
        require(r.code==0,'DOCKER_COMMAND_FAILED:'+args[0])
        return r.stdout

    async def owned_live(self,owner):
        require(owner==self.cfg.owner,'FOREIGN_INVENTORY_OWNER');self.control.check()
        names=(await self.command('ps','-a','--format','{{.Names}}','--filter',f'label={LABEL}={owner}','--filter','label='+TRANSIENT)).splitlines()
        # All transient apps/helpers, even stopped/unknown ones, prevent overlap.
        # The synthetic PG/observer/driver have separate nontransient identities.
        return tuple(sorted(n for n in names if n))

    def environment(self,target):
        image=self.cfg.image(target);raw=self.read_env(image.env_file)
        require(isinstance(raw,bytes) and hashlib.sha256(raw).hexdigest()==image.env_sha256,'ENV_CONTENT_CHANGED')
        pairs=[]
        for line in raw.decode('utf-8',errors='strict').splitlines():
            require('=' in line and not line.startswith(('#','export ')),'ENV_SYNTAX')
            key,value=line.split('=',1);pairs.append((key,value))
        env=dict(pairs);require(len(env)==len(pairs),'DUPLICATE_ENV_KEYS')
        allowed={'DATABASE_URL','SECRET_KEY','APP_TIMEZONE','WEB_CONCURRENCY','DB_POOL_SIZE','DB_MAX_OVERFLOW','LAYANAN','PORT','FIXTURE_RUANG_ID','RAILWAY_GIT_COMMIT_SHA','HMU_COMPANY_ID','HMU_RUANG_DATA','HMU_SESI_LAMA_SAMPAI','FIXTURE_WORLD'}
        require(set(env)<=allowed,'UNREVIEWED_ENVIRONMENT_KEY')
        u=urlsplit(env.get('DATABASE_URL',''))
        require(u.scheme=='postgresql+asyncpg' and u.hostname==self.cfg.owner+'-pg' and u.port==5432 and u.username=='fixture' and u.password and u.path=='/uji_g1_serial_'+self.cfg.owner.removeprefix('g1-serial-') and not u.query and not u.fragment,'NOT_ISOLATED_SYNTHETIC_DATABASE')
        required={'WEB_CONCURRENCY':'1','DB_POOL_SIZE':'2','DB_MAX_OVERFLOW':'1','PORT':'8000','LAYANAN':'app','HMU_COMPANY_ID':str(self.cfg.company_id),'RAILWAY_GIT_COMMIT_SHA':target.source,'APP_TIMEZONE':'Asia/Jakarta','HMU_SESI_LAMA_SAMPAI':'0'}
        require(all(env.get(k)==v for k,v in required.items()),'NATIVE_ENV_CONTRACT')
        require(env.get('SECRET_KEY') and env.get('HMU_RUANG_DATA')==env.get('FIXTURE_RUANG_ID') and env.get('HMU_RUANG_DATA'),'MISSING_SYNTHETIC_SECRETS_OR_ROOM')
        return env

    async def inspect(self,target):
        image=self.cfg.image(target)
        rows=json.loads(await self.command('inspect',target.key))
        require(isinstance(rows,list) and len(rows)==1,'INVALID_CONTAINER_INSPECTION')
        d=rows[0];hc=d['HostConfig'];env=d['Config']['Env'];labels=d['Config']['Labels']
        require(d['Name'].lstrip('/')==target.key and labels.get(LABEL)==target.owner and labels.get('hmu.rehearsal.transient')=='true','OWNERSHIP_LABEL_MISMATCH')
        require(d['Image']==image.digest and labels.get('hmu.source')==image.source,'IMAGE_OR_SOURCE_MISMATCH')
        require(hc['Memory']==self.cfg.app_memory_bytes and hc['MemorySwap']==self.cfg.app_memory_bytes and hc['NanoCpus']==self.cfg.app_cpus_nano and hc['PidsLimit']==self.cfg.app_pids,'CONTAINER_LIMITS_CHANGED')
        require(not hc.get('PortBindings') and not hc.get('Privileged') and not hc.get('Binds') and hc['NetworkMode']==self.cfg.network and set(d['NetworkSettings']['Networks'])=={self.cfg.network},'CONTAINER_NETWORK_UNSAFE')
        required={k+'='+v for k,v in self.environment(target).items()}
        require(required.issubset(set(env)),'NATIVE_ENV_CONTRACT')
        # Don't accept duplicates which a set would conceal.
        keys=[x.split('=',1)[0] for x in env]
        require(len(keys)==len(set(keys)),'DUPLICATE_ENV_KEYS')
        require(d['Config']['Entrypoint']==['/entrypoint.sh'] and d['Config']['Cmd']==['python','-m','app.server'],'NATIVE_WORKERS_OR_ENTRYPOINT_CHANGED')
        require(d['State']['OOMKilled'] is False,'CONTAINER_OOM')
        return d

    async def start(self,target):
        image=self.cfg.image(target);self.control.check();self.environment(target)
        require(not await self.owned_live(target.owner),'APP_OR_HELPER_OVERLAP')
        network=json.loads(await self.command('network','inspect',self.cfg.network))
        require(len(network)==1 and network[0]['Internal'] is True and network[0]['Labels'].get(LABEL)==target.owner,'NETWORK_NOT_OWNED_INTERNAL')
        require(target.key not in self.targets,'REUSED_APP_IDENTITY')
        self.targets[target.key]=target # record before any launch can partially succeed
        await self.command('run','-d','--name',target.key,'--label',f'{LABEL}={target.owner}',
            '--label','hmu.source='+target.source,'--label',TRANSIENT,'--network',self.cfg.network,
            '--cpus','0.75','--memory','1024m','--memory-swap','1024m','--pids-limit','160',
            '--env-file',image.env_file,image.digest,timeout=100)
        await self.inspect(target)

    async def ready(self,target):
        self.cfg.image(target);deadline=self.clock.now()+100
        client=await self.wire.open('http://'+target.key+':8000',cookies={},timeout=2,trust_env=False,follow_redirects=False)
        self.health_clients[target.key]=client
        try:
            while self.clock.now()<deadline:
                self.control.check();d=await self.inspect(target)
                require(d['State']['Running'] is True,'NATIVE_APP_EXITED')
                try:response=await client.get('/health',headers={'Cache-Control':'no-cache'})
                except (ConnectionError,TimeoutError):
                    await self.clock.sleep(.4);continue
                if response.status in (502,503):
                    await self.clock.sleep(.4);continue
                require(response.status==200 and len(response.body)<=16384,'HEALTH_HTTP_OR_SIZE')
                h=json.loads(response.body)
                require(h['health_schema']==1 and h['app']=='padiflow' and h['status']=='ok' and type(h['company_id']) is int and h['company_id']==self.cfg.company_id,'HEALTH_IDENTITY')
                require(h['build']['commit']==target.source,'HEALTH_SOURCE_MISMATCH')
                require(h['skema']==dict(revisi=self.cfg.schema,head=self.cfg.schema,selaras=True),'HEALTH_SCHEMA_MISMATCH')
                require('no-store' in response.headers.get('cache-control','').lower(),'HEALTH_CACHE_POLICY')
                stamp=datetime.fromisoformat(h['checked_at'].replace('Z','+00:00'))
                require(stamp.tzinfo is not None and -5<=self.clock.wall()-stamp.timestamp()<=90,'HEALTH_STALE_OR_UNZONED')
                self.attested[target.key]=target.source
                return target.source
            raise InvalidRun('NATIVE_READINESS_TIMEOUT')
        finally:
            await client.close();self.health_clients.pop(target.key,None)

    async def stop(self,target):
        await self.inspect(target)
        await self.command('stop','--time','25',target.key,timeout=30)
        d=await self.inspect(target)
        require(d['State']['Running'] is False and d['State']['ExitCode']==0,'NATIVE_EXIT_NOT_CLEAN')
        await self.command('rm',target.key)
        self.attested.pop(target.key,None)

    async def cleanup(self,owner,targets):
        require(owner==self.cfg.owner,'FOREIGN_CLEANUP_OWNER')
        errors=[]
        for name,client in list(self.health_clients.items()):
            try:await client.close();del self.health_clients[name]
            except Exception:errors.append('health-transport:'+name)
        for target in targets:
            self.cfg.image(target)
            # Never discover-and-delete all containers by a broad prefix.
            r=await self.cmd.run(('docker','ps','-a','--format','{{.Names}}','--filter','name=^/'+target.key+'$'),timeout=5)
            require(r.code==0,'CLEANUP_INVENTORY_FAILED')
            if target.key not in r.stdout.splitlines():continue
            try:
                # Only name+owner are required for removal of a partial start.
                d=json.loads(await self.command('inspect',target.key))[0]
                require(d['Name'].lstrip('/')==target.key and d['Config']['Labels'].get(LABEL)==owner and d['Config']['Labels'].get('hmu.rehearsal.transient')=='true','CLEANUP_OWNERSHIP_MISMATCH')
                await self.command('rm','-f',target.key,timeout=10)
            except (InvalidRun,KeyError,ValueError):errors.append(target.key)
        r=await self.cmd.run(('docker','ps','-a','--format','{{.Names}}','--filter',f'label={LABEL}={owner}','--filter','label='+TRANSIENT),timeout=5)
        require(r.code==0,'CLEANUP_FINAL_INVENTORY_FAILED')
        return tuple(sorted(set(errors+r.stdout.splitlines())))

class Business(HTMLParser):
    """Same scope as native list; scripts/templates never count as results."""
    VOID={'input','img','br','hr','meta','link','source','wbr','area','base','embed','param','track'}
    def __init__(self):super().__init__();self.stack=[];self.events=[];self.roots=set();self.ready=True
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);parent=self.stack[-1][1] if self.stack else False
        muted=tag in ('script','style','template') or (self.stack and self.stack[-1][2])
        if not muted and (a.get('aria-busy')=='true' and 'data-bm-results' in a or 'data-bm-bootstrap' in a or 'data-bm-error' in a and 'hidden' not in a):self.ready=False
        root=('results' if 'data-bm-results' in a else 'count' if 'bm-jumlah' in a.get('class','').split() else 'names' if tag=='select' and a.get('name')=='pemasok' else None)
        include=(parent or root is not None) and not muted
        if include:self.events.append(('start',tag,sorted(attrs)))
        if root and not muted:self.roots.add(root)
        if tag not in self.VOID:self.stack.append((tag,include,bool(muted)))
    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i][0]==tag:
                if self.stack[i][1]:self.events.append(('end',tag))
                self.stack=self.stack[:i];break
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        if tag not in self.VOID:self.handle_endtag(tag)
    def handle_data(self,data):
        if self.stack and self.stack[-1][1] and data.strip():self.events.append(('text',' '.join(data.split())))

class NativeTransport:
    def __init__(self,config,wire,processes,access):
        self.cfg=config;self.wire=wire;self.processes=processes;self.access=access
        self.clients={};self.simulated=wire.simulated is True and processes.simulated is True
    async def open(self,target):
        self.cfg.image(target)
        require(not self.clients,'TRANSPORT_OVERLAP')
        require(self.processes.attested.get(target.key)==target.source,'UNATTESTED_TARGET')
        require(self.access.get('company_id')==self.cfg.company_id and self.access.get('role')=='operator-g1','ACCESS_SCOPE_MISMATCH')
        require(self.access.get('commits')=={'A':BASELINE,'B':CANDIDATE},'ACCESS_SOURCE_MISMATCH')
        cookies=self.access['cookies'];require(cookies and all(isinstance(k,str) and isinstance(v,str) and v for k,v in cookies.items()),'MISSING_EPHEMERAL_ACCESS')
        self.clients[target.key]=await self.wire.open('http://'+target.key+':8000',cookies=cookies,timeout=25,trust_env=False,follow_redirects=False)
    async def receive(self,target):
        self.cfg.image(target)
        require(self.processes.attested.get(target.key)==target.source,'SOURCE_ATTESTATION_LOST')
        return await self.clients[target.key].get(self.cfg.page_path,headers={'X-Barang-Masuk-Cari':'1'})
    async def decode(self,target,raw):
        require(raw.status==200,'NATIVE_HTTP_STATUS')
        require(raw.headers.get('content-type','').split(';')[0]=='text/html','NATIVE_NOT_HTML')
        require(raw.body and len(raw.body)<=8*1024*1024,'NATIVE_BODY_BOUND')
        parser=Business();parser.feed(raw.body.decode('utf-8',errors='strict'));parser.close()
        require(parser.roots=={'results','count','names'},'MISSING_NATIVE_PAYLOAD_SECTIONS')
        require(parser.ready,'NATIVE_LIST_NOT_READY')
        business=json.dumps(parser.events,ensure_ascii=True,sort_keys=True)
        # Exact allowlist only: tokens must be nonempty and exact-source scoped.
        caps=self.access.get('caps',{})
        require(set(caps)=={BASELINE,CANDIDATE} and all(isinstance(c,str) and len(c)>=8 for c in caps.values()),'MISSING_SOURCE_CAPS')
        for token in caps.values():business=business.replace(token,'[SOURCE_CAP]')
        require(bool(re.fullmatch('[0-9]+',raw.headers.get('x-sql-count',''))),'MISSING_NATIVE_SQL_COUNT')
        require(raw.headers.get('server-timing'),'MISSING_NATIVE_SERVER_TIMING')
        return Response(raw.status,target.source,raw.headers_ms,len(raw.body),hashlib.sha256(raw.body).hexdigest(),hashlib.sha256(business.encode()).hexdigest(),int(raw.headers['x-sql-count']),raw.headers['server-timing'])
    async def request(self,target):return await self.decode(target,await self.receive(target))
    async def close_target(self,target):
        if target.key in self.clients:
            await self.clients[target.key].close();del self.clients[target.key]
    async def close(self):
        failures=[]
        for name,client in list(self.clients.items()):
            try:await client.close();del self.clients[name]
            except Exception:failures.append(name)
        require(not failures,'TRANSPORT_CLOSE_FAILED')

class HelperVerifier:
    """Serial stopped-app snapshots; helper I/O contract remains injectable.

    Helper implementation MUST be exact-source streaming/read-only and validate
    current pagination. The stale old helper's 25-row assertion is NOT admitted.
    """
    def __init__(self,config,processes,helper):
        self.cfg=config;self.processes=processes;self.helper=helper
        self.simulated=processes.simulated is True and helper.simulated is True
    async def snapshot(self,phase):
        require(phase in ('before','after'),'INVALID_HELPER_PHASE')
        require(not await self.processes.owned_live(self.cfg.owner),'HELPER_APP_OVERLAP')
        d=await self.helper.snapshot(phase,self.cfg)
        require(d['read_only'] is True and d['stream_chunk']==500 and d['page_size']==20 and d['tickets']==100000,'HELPER_CONTRACT_MISMATCH')
        require(d['commits']=={'A':BASELINE,'B':CANDIDATE} and d['reader_A']==d['reader_B'] and sha(d['reader_A']),'HELPER_READER_PARITY')
        require(d['tables'] and all(type(x['count']) is int and x['count']>=0 and sha(x['sha256']) for x in d['tables'].values()),'MISSING_TABLE_FINGERPRINTS')
        require(d['helper_removed'] is True,'HELPER_CLEANUP_NOT_VERIFIED')
        return hashlib.sha256(json.dumps({'tables':d['tables'],'reader':d['reader_A']},sort_keys=True).encode()).hexdigest()
    async def close(self):await self.helper.close()
