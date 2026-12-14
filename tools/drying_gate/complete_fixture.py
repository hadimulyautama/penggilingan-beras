from pathlib import Path
import asyncio,json,os
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine,async_sessionmaker
async def main():
 cfg=json.loads(Path(os.environ['DRYING_FIXTURE_CONFIG']).read_text());c=os.environ['GS_COMPANY'];p=Path(os.environ['DRYING_FIXTURE_CONFIG']).parent/('fixture-'+c+'.json');f=json.loads(p.read_text());assert f['owner']==cfg['owner'] and c in ('141','142');assert os.environ['DATABASE_URL']==cfg['databases'][c]['url']
 os.environ.update(f['env']);engine=create_async_engine(os.environ['DATABASE_URL']);S=async_sessionmaker(engine)
 try:
  async with S() as db:
   assert await db.scalar(text('SELECT count(*) FROM jeda_proses'))==2000
   await db.execute(text("UPDATE jeda_proses SET selesai=mulai+interval '1 second' WHERE selesai IS NULL"));await db.commit()
   from app.services.riwayat_jeda import riwayat_jeda
   f['oracle']={str(n):await riwayat_jeda(db,jenis='pengeringan',id_=f['ids'][0],params={'halaman_jeda':str(n)}) for n in (1,2,7,13,999,-1)}
   f['synthetic_pause_completion']='all_closed_fixed_1s';p.write_text(json.dumps(f));p.chmod(0o600)
 finally:await engine.dispose()
asyncio.run(main())
