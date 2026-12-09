"""Gerbang image/latensi terarah. Hanya Docker network + PG database milik run ini."""
import asyncio,hashlib,json,math,os,platform,shutil,socket,subprocess,sys,time,uuid
from datetime import datetime,timezone,timedelta
from pathlib import Path
SOURCE=Path(os.environ['UJI_PF_SOURCE']).resolve();BASELINE=Path(os.environ['UJI_BASE_SOURCE']).resolve();ROOT=Path(os.environ['UJI_STATUS_OUT']).resolve()
ROOT.mkdir(parents=True,exist_ok=True)
HOST=platform.system()+'/'+platform.machine();EXECUTION='linux/amd64 native' if platform.system()=='Linux' and platform.machine() in ('x86_64','amd64') else 'linux/amd64 emulated on '+HOST
OWNER=uuid.uuid4().hex[:12];OUT=ROOT/('linux-gate-'+OWNER);PRIVATE=OUT/'private';EVIDENCE=OUT/'evidence'
CANDIDATE='pf-status-pengiriman:linux-candidate';BASE='pf-status-pengiriman:linux-baseline'
PG_IMAGE='postgres:18.6@sha256:e3d24f6906d0760bf4da0dae872415391ededefad23fd471c47dc53b0ddf3c42'
TF=Path(os.environ['UJI_TF_SOURCE']).resolve()
TFPY=Path(os.environ['UJI_TF_PYTHON']).resolve()
NETWORK='pf-status-net-'+OWNER;PG_NAME='pf-status-pg-'+OWNER
OWNED=[];CREATED_NETWORK=False

def docker(*args,timeout=180):
 p=subprocess.run(['docker',*args],capture_output=True,text=True,timeout=timeout)
 if p.returncode:raise RuntimeError(p.stderr[-1800:])
 return (p.stdout+p.stderr if args and args[0]=='logs' else p.stdout).strip()
def port():
 with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
def save(name,data):(EVIDENCE/name).write_text(json.dumps(data,ensure_ascii=False,indent=2,default=str)+'\n')
def run(cmd,env,name,repo=SOURCE,timeout=300):
 with (EVIDENCE/name).open('w') as log:
  p=subprocess.run(cmd,env=env,cwd=repo,stdout=log,stderr=subprocess.STDOUT,timeout=timeout)
 assert p.returncode==0,f'{name}: periksa log fixture'
def pct(values,p):return sorted(values)[max(0,math.ceil(len(values)*p)-1)]

async def main():
 global CREATED_NETWORK
 # Jangan mulai fixture sebelum kedua image benar-benar tersedia.
 images={k:json.loads(docker('image','inspect',v))[0] for k,v in [('baseline',BASE),('candidate',CANDIDATE)]}
 assert all(v['Architecture']=='amd64' and v['Os']=='linux' for v in images.values())
 OUT.mkdir();PRIVATE.mkdir(mode=0o700);EVIDENCE.mkdir();(PRIVATE/'owner').write_text(OWNER)
 save('provenance.json',dict(owner=OWNER,candidate=subprocess.check_output(['git','rev-parse','HEAD'],cwd=SOURCE,text=True).strip(),baseline='cf35392d95abd573ad650b447214bdc86e0add1b',images={k:v['Id'] for k,v in images.items()},platform=EXECUTION,full_ci=False,production=False))
 docker('network','create',NETWORK);CREATED_NETWORK=True
 dbport=port()
 docker('run','--detach','--name',PG_NAME,'--network',NETWORK,'--memory','384m','--memory-swap','384m','--cpus','.5','-p',f'127.0.0.1:{dbport}:5432','-e','POSTGRES_USER=fixture','-e','POSTGRES_PASSWORD=uji','-e','POSTGRES_DB=uji_rust_admin',PG_IMAGE,'-c','shared_buffers=16MB','-c','max_connections=40','-c','log_min_duration_statement=0','-c','log_parameter_max_length=0','-c','log_line_prefix=%p|%a|')
 OWNED.append(PG_NAME)
 import asyncpg,httpx
 for _ in range(100):
  try:
   c=await asyncpg.connect(host='127.0.0.1',port=dbport,user='fixture',password='uji',database='uji_rust_admin');await c.close();break
  except Exception:await asyncio.sleep(.2)
 else:raise AssertionError('PG fixture belum siap')
 env={**os.environ,'UJI_RUST_OUT':str(OUT),'UJI_RUST_BINARY':os.environ.get('UJI_RUST_BINARY','/not-used-for-fixture-seed'),'UJI_PF_SOURCE':str(SOURCE),'UJI_TF_SOURCE':str(TF),'UJI_TF_PYTHON':str(TFPY),'UJI_RUST_ADMIN_URL':f'postgresql+asyncpg://fixture:uji@127.0.0.1:{dbport}/uji_rust_admin'}
 run([sys.executable,'scripts/rust_acuan/init_fixture.py'],env,'init.log')
 run([sys.executable,'scripts/rust_acuan/bootstrap_shared.py'],env,'bootstrap.log',timeout=600)
 run([sys.executable,'scripts/rust_acuan/seed.py','pf_a'],env,'seed.log')
 cfg=json.loads((PRIVATE/'fixture.json').read_text())['tenants']['pf_a']
 c=await asyncpg.connect(cfg['url'].replace('postgresql+asyncpg','postgresql'))
 try:
  await c.execute("INSERT INTO hmu_company_products(company_id,produk,aktif,warisan) VALUES(41,'teraflow',true,true)")
  await c.execute("INSERT INTO hmu_company_integrations(company_id,kode,aktif) VALUES(41,'padiflow_teraflow',true)")
  await c.execute('UPDATE users SET default_warehouse_id=2 WHERE id=2')
  await c.execute("INSERT INTO kiriman_keluar(id,timbangan_transaksi_id) VALUES(3,7)")
  await c.execute("INSERT INTO kiriman_keluar(id,timbangan_transaksi_id) SELECT 1000+g,5000000+g FROM generate_series(0,14999) g")
  cols='id,kode,warehouse_id,pelanggan_id,kiriman_id,tanggal,waktu,input_by,status,timbangan_transaksi_id'
  await c.execute(f"INSERT INTO outgoing_records({cols}) VALUES(1,'STATUS-1',2,1,3,current_date,now(),1,'selesai',NULL),(2,'STATUS-2',2,2,3,current_date,now(),1,'dimuat',NULL),(3,'STATUS-3',2,1,NULL,current_date,now(),1,'selesai',11)")
  await c.execute(f"INSERT INTO outgoing_records({cols}) SELECT 1000+g,'STATUS-L-'||g,2,1,NULL,current_date,now(),1,CASE WHEN g%10<2 THEN 'perintah' WHEN g%10<4 THEN 'dimuat' WHEN g%10<9 THEN 'selesai' ELSE 'batal' END,100000+g FROM generate_series(0,69996) g")
  await c.execute(f"INSERT INTO outgoing_records({cols}) SELECT 100000+g,'STATUS-G-'||g,2,1+g%2,1000+g/2,current_date,now(),1,CASE WHEN g%10<4 THEN 'dimuat' WHEN g%10<9 THEN 'selesai' ELSE 'batal' END,NULL FROM generate_series(0,29999) g")
  assert await c.fetchval('SELECT count(*) FROM outgoing_records')==100000
  await c.execute("UPDATE outgoing_records SET nama_pembeli='Pelanggan sintetis '||(id%1000),metode='truk_sendiri',no_polisi='UJI '||(id%9999),catatan=repeat('Catatan fixture pengiriman. ',3),diperintah_oleh=1,dimuat_oleh=CASE WHEN status IN ('dimuat','selesai') THEN 2 END,diverifikasi_oleh=CASE WHEN status='selesai' THEN 1 END,waktu_perintah=waktu-interval '2 hour',waktu_muat=CASE WHEN status IN ('dimuat','selesai') THEN waktu-interval '1 hour' END,waktu_verifikasi=CASE WHEN status='selesai' THEN waktu END")
  # Hanya fixture: rapatkan hasil seed/update agar dead tuple bukan variabel tersembunyi.
  await c.execute('VACUUM (FULL, ANALYZE) outgoing_records,kiriman_keluar')
  save('fixture-size.json',dict(profile='synthetic wide rows compacted before measurement',orders=100000,table_bytes=await c.fetchval("SELECT pg_relation_size('outgoing_records')"),indexes_bytes=await c.fetchval("SELECT pg_indexes_size('outgoing_records')")))
  indexes=await c.fetch("SELECT tablename,indexdef FROM pg_indexes WHERE tablename IN ('outgoing_records','kiriman_keluar') ORDER BY tablename,indexname")
  save('fixture-indexes.json',[dict(x) for x in indexes])
  plan=await c.fetchval("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) SELECT o.id,o.kode,o.status,o.kiriman_id FROM outgoing_records o LEFT JOIN kiriman_keluar k ON k.id=o.kiriman_id WHERE COALESCE(k.timbangan_transaksi_id,o.timbangan_transaksi_id)=7 ORDER BY o.id LIMIT 1001")
  save('data-plan.json',json.loads(plan))
  async def snapshot():
   result={}
   for n in await c.fetch("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"):
    t=n['tablename'];assert t.replace('_','').isalnum()
    result[t]=list(await c.fetchrow('SELECT count(*),md5(coalesce(string_agg(md5(row_to_json(x)::text),\'\' ORDER BY md5(row_to_json(x)::text)),\'\')) FROM "'+t+'" x'))
   return result
  before=await snapshot();save('snapshot-before.json',before)
  monitoring_started=datetime.now(timezone.utc)
  assert await c.fetchval('SELECT count(*) FROM hmu_monitoring_sources')==0
  save('monitoring-before.json',[])
  values=dict(DATABASE_URL=f"postgresql+asyncpg://fixture:uji@{PG_NAME}:5432/uji_rust_pf_a",SECRET_KEY=cfg['secret'],TIMBANGAN_SECRET_KEY=cfg['secret'],HMU_COMPANY_ID='41',HMU_RUANG_DATA=cfg['room'],HMU_SESI_LAMA_SAMPAI='0',INTERNAL_API_TOKEN='fixture-status-only',HMU_MONITORING_ENABLED='0',KLEDO_API_KEY='',WEB_CONCURRENCY='1',PORT='18080',DB_POOL_SIZE='2',DB_MAX_OVERFLOW='2',APP_TIMEZONE='Asia/Jakarta')
  envfile=PRIVATE/'image.env';envfile.write_text('\n'.join(k+'='+v for k,v in values.items())+'\n');envfile.chmod(0o600)
  headers={'X-Internal-Token':'fixture-status-only','X-HMU-Company':'41','X-HMU-Ruang':cfg['room'],'X-Operator-Akun':'1','X-Operator-Versi':'1'}
  cycles=[];metrics=[]
  def other_load():
   rows=docker('stats','--no-stream','--format','{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}').splitlines()
   other=[line for line in rows if not line.startswith(('pf-status-app-'+OWNER,PG_NAME))]
   cpus=sum(float(line.split('|')[1].rstrip('%')) for line in other)
   assert cpus<40,('Beban proyek lain mencemari jendela ukur',cpus)
   return dict(other_cpu_percent=cpus,containers=other)
  save('other-load-preflight.json',other_load())
  for i,(image,flag,expected) in enumerate([(BASE,None,404),(CANDIDATE,None,503),(CANDIDATE,'1',200),(CANDIDATE,'0',503),(BASE,None,404)]):
   name='pf-status-app-'+OWNER+'-'+str(i);p=port();args=['run','--detach','--name',name,'--network',NETWORK,'--memory','1280m','--memory-swap','1280m','--cpus','1','-p',f'127.0.0.1:{p}:18080','--env-file',str(envfile)]
   if flag is not None:args+=['-e','PADIFLOW_RUST_PENGIRIMAN_STATUS='+flag]
   docker(*args,image);OWNED.append(name)
   try:
    async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{p}',trust_env=False,timeout=10) as h:
     for _ in range(900):
      try:
       health=await h.get('/health')
       if health.status_code==200 and health.json()['status']=='ok':break
      except httpx.HTTPError:pass
      await asyncio.sleep(.2)
     else:raise AssertionError('Startup image belum sehat')
     probe='''import json,urllib.request,urllib.error
from pathlib import Path
children=[]
for p in Path('/proc').iterdir():
 if not p.name.isdigit():continue
 try:
  cmd=(p/'cmdline').read_bytes().split(bytes([0]))
  if Path(cmd[0].decode()).name!='padiflow-pelanggan-reader':continue
  env=dict(x.split('=',1) for x in (p/'environ').read_text().split(chr(0)) if '=' in x)
  children.append(env)
 except (OSError,UnicodeError):continue
assert len(children)==1,len(children)
e=children[0];opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
req=urllib.request.Request(e['APP_URL']+'/api/readiness',headers={'x-reader-instance':e['PADIFLOW_RUST_INSTANCE']})
with opener.open(req,timeout=5) as r:meta=json.load(r)
assert meta['instance']==e['PADIFLOW_RUST_INSTANCE'] and meta['database']=='read-only-ready'
try:
 with opener.open(e['APP_URL']+'/api/v1/pengiriman-status',timeout=5) as r:status=r.status
except urllib.error.HTTPError as exc:status=exc.code
print(json.dumps(dict(children=1,framework=meta['framework'],database=meta['database'],private_unsigned_status=status)))
'''
     pr=subprocess.run(['docker','exec','-i',name,'python','-'],input=probe,capture_output=True,text=True,timeout=30)
     assert pr.returncode==0,pr.stderr[-1000:]
     runtime=json.loads(pr.stdout);assert runtime['private_unsigned_status']==(404 if image==BASE else 403)
     save(f'runtime-{i}.json',runtime)
     data=await h.get('/internal/pengiriman/v1/tiket/7/status',headers=headers)
     assert data.status_code==expected,(i,data.status_code,data.text)
     if expected==200:
      assert data.json()['kode']=='menunggu'
      assert (await h.get('/internal/pengiriman/v1/tiket/11/status',headers=headers)).json()['kode']=='terverifikasi'
      assert (await h.get('/internal/pengiriman/v1/tiket/8/status',headers=headers)).json()['kode']=='belum'
      assert (await h.get('/internal/pengiriman/v1/tiket/7/status',headers={**headers,'X-HMU-Company':'42'})).status_code==403
      assert (await h.get('/internal/pengiriman/v1/tiket/7/status',headers={**headers,'X-Internal-Token':'salah'})).status_code==403
      # Penanda waktu berbeda; field status/identitas harus sama setiap GET.
      expected_data={k:v for k,v in data.json().items() if k!='checked_at'}
      for actor in ('1','2'):
       ah={**headers,'X-Operator-Akun':actor}
       for _ in range(10):assert (await h.get('/internal/pengiriman/v1/tiket/7/status',headers=ah)).status_code==200
       for concurrency in (1,2,4):
        load=other_load()
        values_ms=[];counts=[];app_ms=[];pending=list(range(120))
        async def request():
         started=time.perf_counter();r=await h.get('/internal/pengiriman/v1/tiket/7/status',headers=ah);ms=(time.perf_counter()-started)*1000
         assert r.status_code==200 and {k:v for k,v in r.json().items() if k!='checked_at'}==expected_data
         values_ms.append(ms);counts.append(int(r.headers['x-sql-count']));app_ms.append(float(r.headers['server-timing'].split('dur=')[1]))
        started=time.perf_counter()
        for j in range(0,120,concurrency):await asyncio.gather(*(request() for _ in range(concurrency)))
        metrics.append(dict(other_load=load,actor=actor,concurrency=concurrency,n=120,p50_ms=pct(values_ms,.5),p95_ms=pct(values_ms,.95),min_ms=min(values_ms),max_ms=max(values_ms),server_p95_ms=pct(app_ms,.95),gateway_query_counts=sorted(set(counts)),samples=values_ms,elapsed_s=time.perf_counter()-started))
        save('latency-progress.json',metrics)
     assert (await h.get('/api/v1/pengiriman-status')).status_code==404
     cycles.append(dict(image=image,flag=flag,status=data.status_code,health=health.json(),image_id=images['baseline' if image==BASE else 'candidate']['Id']))
   finally:
    (EVIDENCE/f'app-{i}.log').write_text(docker('logs',name))
    docker('stop','--time','20',name);docker('rm','-v',name);OWNED.remove(name)
  after=await snapshot();save('snapshot-after.json',after)
  differences=[t for t in before if before[t]!=after[t]];save('snapshot-differences.json',differences)
  # Native lifespan selalu mengirim dua heartbeat, tanpa feature flag.
  # Validasi payload metadata secara eksplisit; jangan mengecualikan tabel buta.
  monitoring=[dict(x) for x in await c.fetch('SELECT company_id,aplikasi,mulai,terakhir,versi FROM hmu_monitoring_sources ORDER BY aplikasi')]
  save('monitoring-after.json',monitoring)
  assert {(r['company_id'],r['aplikasi']) for r in monitoring}=={(41,'padiflow'),(41,'portal')}
  assert len(monitoring)==2 and all(r['versi']=='' and monitoring_started<=r['mulai']<=r['terakhir']<=datetime.now(timezone.utc)+timedelta(seconds=5) for r in monitoring)
  unexpected=[t for t in differences if t!='hmu_monitoring_sources']
  assert not unexpected,('Unexpected fixture mutation',unexpected)
  save('integrity.json',dict(business_and_auth_tables_identical=True,only_native_heartbeat_rows_changed=2,validated_monitoring_scope=True))
  save('cycles.json',cycles);save('latency.json',dict(cells=metrics,volume=100000,n_per_cell=120,platform=EXECUTION,production=False,p99_claim=False,speedup_claim=False))
 finally:await c.close()
 print('Linux image cycles and controlled-volume latency PASS; '+str(OUT),flush=True)

if __name__=='__main__':
 try:asyncio.run(main())
 finally:
  cleanup_errors=[]
  for name in reversed(OWNED):
   try:docker('stop','--time','10',name);docker('rm','-v',name)
   except Exception as exc:cleanup_errors.append(dict(resource=name,error=str(exc)))
  if CREATED_NETWORK:
   try:docker('network','rm',NETWORK)
   except Exception as exc:cleanup_errors.append(dict(resource=NETWORK,error=str(exc)))
  if PRIVATE.exists():
   assert (PRIVATE/'owner').read_text()==OWNER
   shutil.rmtree(PRIVATE)
  if EVIDENCE.exists():save('cleanup.json',dict(owner=OWNER,errors=cleanup_errors,private_removed=not PRIVATE.exists()))
  assert not cleanup_errors,cleanup_errors
