import os,json,secrets,uuid,asyncio,subprocess,sys
from pathlib import Path
from urllib.parse import urlsplit,urlunsplit
import asyncpg
async def main():
 root=Path(os.environ['UJI_RUST_OUT']).resolve();(root/'private').mkdir(parents=True,mode=0o700,exist_ok=True);(root/'evidence').mkdir(exist_ok=True)
 path=root/'private/fixture.json';assert not path.exists(),'Read existing receipt before retry'
 u=urlsplit(os.environ['UJI_RUST_ADMIN_URL']);assert u.scheme=='postgresql+asyncpg' and u.hostname=='127.0.0.1' and u.path.startswith('/uji_') and not u.query
 c=await asyncpg.connect(os.environ['UJI_RUST_ADMIN_URL'].replace('postgresql+asyncpg','postgresql'))
 config=dict(owner='pf-rust-'+uuid.uuid4().hex,port=u.port,password=u.password,tenants={})
 try:
  for i,key in enumerate(('pf_a','pf_b'),41):
   name='uji_rust_'+key;assert not await c.fetchval('SELECT EXISTS(SELECT 1 FROM pg_database WHERE datname=$1)',name)
   await c.execute('CREATE DATABASE '+name)
   url=urlunsplit((u.scheme,u.netloc,'/'+name,'',''))
   config['tenants'][key]=dict(company=i,room=f'00000000-0000-4000-8000-{i:012}',secret=secrets.token_hex(32),url=url)
  path.write_text(json.dumps(config));path.chmod(0o600)
 finally:await c.close()
asyncio.run(main())
