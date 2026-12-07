import asyncio,os,json
from pathlib import Path
from urllib.parse import urlsplit
import asyncpg
async def main():
 root=Path(os.environ['UJI_RUST_OUT']);p=root/'private/fixture.json'
 if not p.exists():return
 fixture=json.loads(p.read_text());u=urlsplit(os.environ['UJI_RUST_ADMIN_URL']);assert u.hostname=='127.0.0.1' and u.path.startswith('/uji_') and not u.query
 c=await asyncpg.connect(os.environ['UJI_RUST_ADMIN_URL'].replace('postgresql+asyncpg','postgresql'))
 removed=[]
 try:
  for key,cfg in fixture['tenants'].items():
   name='uji_rust_'+key;assert key in ('pf_a','pf_b') and urlsplit(cfg['url']).path=='/'+name
   await c.execute('DROP DATABASE '+name+' WITH (FORCE)');removed.append(name)
  (root/'evidence/cleanup.json').write_text(json.dumps(dict(owner=fixture['owner'],removed=removed,production=False),indent=2))
 finally:await c.close()
asyncio.run(main())
