"""Canonical migration order on two empty, owned loopback fixture DBs only."""
from pathlib import Path
import asyncio,asyncpg,json,os,subprocess,sys
from urllib.parse import urlsplit
r=Path(os.environ['UJI_RUST_OUT']).resolve();source=Path(os.environ['UJI_TF_SOURCE']);f=json.loads((r/'private/fixture.json').read_text())
async def main():
 for key,cfg in f['tenants'].items():
  receipt=r/'evidence'/f'{key}-bootstrap.json';assert not receipt.exists(),'Already bootstrapped; inspect receipt'
  u=urlsplit(cfg['url']);assert u.hostname=='127.0.0.1' and u.port==f['port'] and u.path=='/uji_rust_'+key
  c=await asyncpg.connect(host=u.hostname,port=u.port,user='fixture',password=f['password'],database=u.path[1:])
  try:assert await c.fetchval("SELECT count(*) FROM pg_tables WHERE schemaname='public'")==0,'Not empty: inspect migration logs before resume'
  finally:await c.close()
  env=dict(os.environ,DATABASE_URL=cfg['url'],SECRET_KEY=cfg['secret'],TIMBANGAN_SECRET_KEY=cfg['secret'],HMU_COMPANY_ID=str(cfg['company']),HMU_RUANG_DATA=cfg['room'],HMU_SESI_LAMA_SAMPAI='0')
  jobs=[('pf',['upgrade','0063_sebab_selisih_timbang']),('tf',['stamp','0026_timbangan_hapus_pengawas']),('tf',['upgrade','0038_kunci_baris_64']),('pf',['upgrade','head']),('tf',['upgrade','head'])]
  for index,(app,args) in enumerate(jobs):
   py=sys.executable if app=='pf' else os.environ['UJI_TF_PYTHON'];repo=Path(os.environ['UJI_PF_SOURCE']) if app=='pf' else source
   p=subprocess.run([str(py),'-m','alembic',*args],env=env,cwd=repo,capture_output=True,text=True,timeout=180)
   (r/'evidence'/f'{key}-bootstrap-{index}.log').write_text(p.stdout+p.stderr);assert p.returncode==0,(key,index,'See migration log')
  c=await asyncpg.connect(host=u.hostname,port=u.port,user='fixture',password=f['password'],database=u.path[1:])
  try:
   tables=await c.fetch("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename NOT LIKE 'alembic_version%'")
   assert all(x['tablename'].replace('_','').isalnum() for x in tables)
   await c.execute('TRUNCATE '+','.join('"'+x['tablename']+'"' for x in tables)+' RESTART IDENTITY CASCADE')
   versions={t:await c.fetchval('SELECT version_num FROM '+t) for t in ('alembic_version','alembic_version_timbangan')}
  finally:await c.close()
  receipt.write_text(json.dumps(dict(database=key,versions=versions,canonical_order=True,production=False),indent=2));print(key,'schema ready',versions,flush=True)
asyncio.run(main())
