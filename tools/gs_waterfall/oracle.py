"""Read canonical initial page in the owned PG fixture, not the HTTP worker."""
import asyncio,json,os,re
from pathlib import Path
from urllib.parse import urlsplit
async def main():
 cfg=Path(os.environ['GS_CFG']);assert cfg.parent==Path('/proof') and not cfg.is_symlink() and cfg.stat().st_size<=65536
 d=json.loads(cfg.read_text());owner=d['owner'];assert re.fullmatch('gs-[0-9a-f]{16}',owner) and d['company']==141
 u=urlsplit(os.environ['DATABASE_URL']);assert u.hostname=='127.0.0.1' and u.port==5432 and u.path=='/uji_gs_'+owner[3:]+'_141_small'
 os.environ.update(d['env'])
 from app import database
 from app.services.riwayat_jeda import riwayat_jeda
 result={}
 try:
  for kind in ('giling','sosoh'):
   async with database.SessionLocal() as db:result[kind]=await riwayat_jeda(db,jenis='giling' if kind=='giling' else 'penyosohan',id_=d['ids'][kind],params={'halaman_jeda':'1'})
 finally:await database.engine.dispose()
 target=Path('/proof/oracle.json');fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'w') as f:json.dump({'owner':owner,'company':141,'initial':result},f)
if __name__=='__main__':asyncio.run(main())
