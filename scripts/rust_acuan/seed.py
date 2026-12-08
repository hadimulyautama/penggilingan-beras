import os,sys,json,asyncio
import common as C
from sqlalchemy import insert,text
from app.models import User,ProduksiAkun,Pelanggan,Supplier,Silo,Dryer
from hmu_core import Perusahaan,ProdukAplikasiPerusahaan,Warehouse
async def main():
 # Seed through an unguarded fixture engine, before the tenant marker exists.
 from sqlalchemy.ext.asyncio import create_async_engine,async_sessionmaker
 e=create_async_engine(C.cfg['url']);S=async_sessionmaker(e,expire_on_commit=False)
 async with S() as db:
  assert not await db.scalar(text('SELECT count(*) FROM users')),'Fixture already seeded'
  db.add(Perusahaan(id=C.cfg['company'],kode=C.tenant,nama='Perusahaan Sintetis '+C.tenant));await db.flush()
  db.add(ProdukAplikasiPerusahaan(company_id=C.cfg['company'],produk='padiflow',aktif=True,warisan=True))
  await db.execute(text('INSERT INTO setelan_pabrik(kunci,nilai) VALUES(:k,:v)'),dict(k='ruang_data_perusahaan',v=json.dumps(dict(company_id=C.cfg['company'],ruang_id=C.cfg['room'],sesi_lama_sampai=0))))
  db.add_all([Warehouse(nama_gudang='Gudang 1',kode_fungsi='g1'),Warehouse(nama_gudang='Gudang 2',kode_fungsi='g2')]);await db.flush()
  for i,role in enumerate(('admin','operator','superadmin'),1):
   u=User(id=i,nama='Aktor Sintetis '+role,role=role,status='aktif',default_warehouse_id=1);db.add(u);await db.flush()
   db.add(ProduksiAkun(id=i,user_id=i,username='fixture'+str(i),password_hash='not-a-login-password',status='aktif',token_version=1))
  rows=[dict(nama_pelanggan=C.tenant+' Pelanggan '+str(i).zfill(4),status='aktif',kledo_contact_id=1000+i) for i in range(1000)]
  for n in ('Áman & Anak','Nama sama','Nama sama','字 Indonesia','<script>tidak jalan</script>'):
   rows.append(dict(nama_pelanggan=C.tenant+' '+n,status='aktif',kledo_contact_id=9001))
  await db.execute(insert(Pelanggan),rows)
  db.add_all([Pelanggan(nama_pelanggan='RAHASIA NONAKTIF',status='nonaktif',kledo_contact_id=9002),Pelanggan(nama_pelanggan='RAHASIA TANPA KONTAK',status='aktif'),Pelanggan(nama_pelanggan='RAHASIA DIHAPUS',status='aktif',kledo_contact_id=9003,deleted_at=C.database.now_local())])
  db.add_all([Supplier(nama_supplier=C.tenant+' Pemasok '+str(i).zfill(3),status='aktif') for i in range(20)])
  db.add_all([Supplier(nama_supplier=C.tenant+' NONAKTIF',status='nonaktif'),
              Supplier(nama_supplier=C.tenant+' DIHAPUS',status='aktif',deleted_at=C.database.now_local()),
              Supplier(nama_supplier=C.tenant+' STATUS LAIN',status='rusak')])
  for wid in (1,2):
   db.add_all([Silo(warehouse_id=wid,nama_silo='Silo A',aktif=True),
               Silo(warehouse_id=wid,nama_silo='Silo <arsip>',aktif=False),
               Dryer(warehouse_id=wid,nama='Pengering A',kapasitas_kg=1000,status='aktif'),
               Dryer(warehouse_id=wid,nama='Pengering rusak',kapasitas_kg=1000,status='rusak'),
               Dryer(warehouse_id=wid,nama='Pengering perawatan',kapasitas_kg=1000,status='maintenance')])
  await db.execute(text("UPDATE warehouses SET nama_gudang='\x1f Gudang 2 — Penyosohan - timur ' WHERE id=2"))
  await db.commit()
 await e.dispose()
 from app.services.seed import seed_master
 await seed_master()
 C.receipt(C.tenant+'-seed.json',await C.snapshot());await C.close()
asyncio.run(main())
