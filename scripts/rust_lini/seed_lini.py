import asyncio,json
import common_lini as C
from app.models import LiniProduksi,JenisProsesProduksi,Warehouse
from sqlalchemy import select
async def main():
 async with C.Session() as db:
  assert not await db.scalar(select(LiniProduksi.id).where(LiniProduksi.kode.like('fixture_%'))),'Already seeded'
  db.add_all([Warehouse(id=3,nama_gudang='Gudang arsip',kode_fungsi='arsip',aktif=False),Warehouse(id=4,nama_gudang='Gudang tambahan',kode_fungsi='tambahan',aktif=True)])
  await db.flush()
  kinds={x.kode:x.id for x in await db.scalars(select(JenisProsesProduksi))}
  for kind in ('pengeringan','penggilingan','penyosohan'):
   for wid in (1,2,3,4):
    for i in range(8):
     db.add(LiniProduksi(kode=f'fixture_{kind}_{i}',nama=C.tenant+' Line sama '+str(i),warehouse_id=wid,jenis_proses_id=kinds[kind],aktif=(i!=7)))
  db.add_all([JenisProsesProduksi(kode='fixture_nonaktif',nama='Nonaktif',aktif=False),JenisProsesProduksi(kode='fixture_kustom',nama='Kustom',aktif=True)])
  await db.flush()
  for kind in ('fixture_nonaktif','fixture_kustom'):
   row=await db.scalar(select(JenisProsesProduksi).where(JenisProsesProduksi.kode==kind))
   db.add(LiniProduksi(kode='fixture_'+kind,nama=C.tenant+' '+kind,warehouse_id=1,jenis_proses_id=row.id,aktif=True))
  await db.commit()
 C.receipt(C.tenant+'-lini-seed.json',dict(lines_added=98,warehouse_ids=[1,2,3,4],synthetic=True));await C.close()
asyncio.run(main())
