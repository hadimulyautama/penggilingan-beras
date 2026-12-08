"""Only the owned loopback fixture bootstrapped by rust_acuan; no writers."""
import asyncio
from datetime import datetime,timedelta,timezone
from decimal import Decimal
import common_qc as C
from app.models import (PurchaseBatch,PurchaseBatchQc,PurchaseBatchQcSample,PkPurchaseBatch,PkPurchaseQcLog,MillingProcess,MillingQcLog,MillingProcessSource,DryingLot,DryingLotBatch,PolishingProcess,SampelQcSosoh,PolishingSiloUsage,SiloStorage,Jasa,User,ProduksiAkun,LiniProduksi,JenisProsesProduksi,Silo,Dryer)
from sqlalchemy import select,func
async def main():
 stamp=datetime(2026,12,1,0,0,tzinfo=timezone.utc)
 async with C.Session() as db:
  assert not await db.scalar(select(func.count()).select_from(PurchaseBatch)),'Already seeded'
  for id,wid in ((4,3),(5,4)):
   db.add(User(id=id,nama=f"Operator gudang {wid}",role="operator",status="aktif",default_warehouse_id=wid));await db.flush()
   db.add(ProduksiAkun(id=id,user_id=id,username=f"fixture{id}",password_hash="not-a-login-password",status="aktif",token_version=1))
  jobs=[]
  for i in range(3):
   j=Jasa(kode=f'JAS-QC-{i}',pelanggan_id=1 if i<2 else 2,dibuat_oleh_id=1);db.add(j);await db.flush();jobs.append(j.id)
  lines={}
  for line,kind in await db.execute(select(LiniProduksi,JenisProsesProduksi.kode).join(JenisProsesProduksi)):
   if line.aktif:lines.setdefault((line.warehouse_id,kind),line.id)
  silos={s.warehouse_id:s.id for s in await db.scalars(select(Silo).where(Silo.aktif))}
  dryers={d.warehouse_id:d.id for d in await db.scalars(select(Dryer).where(Dryer.status=='aktif'))}
  physical_silos=dict(silos)
  for wid in (3,4):
   silo=Silo(warehouse_id=wid,nama_silo='Fixture historical source',aktif=True);db.add(silo);await db.flush();physical_silos[wid]=silo.id
  for wid in (1,2,3,4):
   for i in range(27):
    # Same latest timestamp but different first samples exercise native ties.
    when=stamp+timedelta(seconds=i//3,microseconds=wid)
    job=jobs[i%3] if i%4 else None;parents=[]
    for cond in ('basah','kering'):
     b=PurchaseBatch(kode_batch=f'{C.tenant}-{cond[:1]}{wid}-{i:03}',warehouse_id=wid if i else None,dryer_id=dryers.get(wid) if i==0 else None,supplier_id=None if job else 1+(i%2),jasa_id=job,berat_total_kg=Decimal('12345.67'),kondisi_gabah=cond,kadar_air_awal_persen=Decimal('18.23'),tanggal_pembelian=stamp.date(),waktu_pembelian=stamp,input_by=1,status_batch='baru',sumber_berat='manual',no_polisi_truk=f'{C.tenant} W{wid} <&>')
     if i==26:b.dibatalkan_pada=stamp
     db.add(b);await db.flush();parents.append(b)
     q=PurchaseBatchQc(purchase_batch_id=b.id,lamur=True,jumlah_sak_lamur=2,biji_hijau='sedikit',densiti='padat',input_by=1);db.add(q);await db.flush()
     for n in range(5):db.add(PurchaseBatchQcSample(purchase_batch_qc_id=q.id,nomor_sampel=n+1,kadar_air_1=Decimal('18.25')+n,kadar_air_2=Decimal('21.75')-n,lamur=n==0,jumlah_sak_lamur=2 if n==0 else 0,biji_hijau='sedikit',densiti='padat',input_by=1,created_at=when+timedelta(microseconds=n)))
    pk=PkPurchaseBatch(kode_batch=f'{C.tenant}-p{wid}-{i:03}',warehouse_id=wid if i else None,supplier_id=None if job else 1,jasa_id=job,berat_total_kg=Decimal('100.01'),jumlah_karung=2,ukuran_karung_kg=50,tanggal_pembelian=stamp.date(),waktu_pembelian=stamp,input_by=1,status_batch='diterima',jenis_pk='ks',sumber_berat='manual',no_polisi_truk=f'{C.tenant} PK <&>')
    if i==26:pk.dibatalkan_pada=stamp # Native QC history deliberately retains it.
    mill=MillingProcess(kode_proses=f'{C.tenant}-m{wid}-{i:03}',warehouse_id=wid if i else None,lini_produksi_id=lines[(wid,'penggilingan')] if i%2 else None,silo_id=physical_silos[wid],waktu_mulai=stamp,status='selesai',created_by=1,jasa_id=job)
    pol=PolishingProcess(kode_proses=f'{C.tenant}-s{wid}-{i:03}',lini_produksi_id=lines[(wid,'penyosohan')] if i%2 else None,waktu_mulai=stamp,status='proses' if i%2 else 'selesai',created_by=1,jasa_id=job)
    db.add_all([pk,mill,pol]);await db.flush()
    if i%2==0 and wid in silos:db.add(PolishingSiloUsage(polishing_process_id=pol.id,silo_id=silos[wid],awal_tetap_kg=Decimal('1000.01'),masuk_tetap_kg=0))
    # Both direct and drying-lot sources, with several names/plates.
    direct_storage=SiloStorage(silo_id=physical_silos[wid],purchase_batch_id=parents[1].id,tipe_masuk='langsung_kering',jasa_id=job,tanggal_masuk=stamp,tanggal_keluar=stamp+timedelta(hours=1),input_by=1,status='kosong');db.add(direct_storage);await db.flush()
    db.add(MillingProcessSource(milling_process_id=mill.id,silo_storage_id=direct_storage.id,purchase_batch_id=parents[1].id,berat_kg=Decimal('123.45')))
    lot=DryingLot(kode_lot=f'DQ-{wid}-{i:03}',dryer_id=dryers.get(wid),status='selesai',created_by=1,jasa_id=job);db.add(lot);await db.flush()
    db.add(DryingLotBatch(drying_lot_id=lot.id,purchase_batch_id=parents[0].id))
    lot_storage=SiloStorage(silo_id=physical_silos[wid],drying_lot_id=lot.id,tipe_masuk='dari_pengeringan',jasa_id=job,tanggal_masuk=stamp,tanggal_keluar=stamp+timedelta(hours=1),input_by=1,status='kosong');db.add(lot_storage);await db.flush()
    db.add(MillingProcessSource(milling_process_id=mill.id,silo_storage_id=lot_storage.id,drying_lot_id=lot.id,berat_kg=Decimal('234.56')))
    for n in range(5):
     ts=when+timedelta(microseconds=n if n==4 else -i*10+n)
     values=dict(kadar_air=Decimal('13.25')+n,broken_persen=Decimal('20.75')-n,susut_persen=Decimal('1.25'),butir_kuning='sedikit',gabah='bersih',merang='bersih',catatan_lab=f'{C.tenant} <b>LAB & literal</b>' if n==0 else None,waktu=ts,input_by=1 if n else None)
     db.add(PkPurchaseQcLog(pk_purchase_batch_id=pk.id,asal_lama=n==0,**values));db.add(MillingQcLog(milling_process_id=mill.id,kondisi='KS',**{**values,'input_by':1}))
     db.add(SampelQcSosoh(polishing_process_id=pol.id,jenis='premium',waktu_sampel=ts,dicatat_pada=ts,pengambil_id=1,hasil_pada=ts if n%2 else None,pemeriksa_id=1 if n%2 else None,kadar_air=Decimal('13.25') if n%2 else None,dibatalkan_pada=ts if n==4 else None,dibatalkan_oleh_id=1 if n==4 else None,alasan_batal='Fixture cancellation' if n==4 else None))
  await db.commit()
 C.receipt(C.tenant+'-qc-seed.json',dict(parents_per_category=108,rounds_each=5,warehouse_ids=[1,2,3,4],legacy_fallback=True,owner_orders=3,synthetic=True));await C.close()
asyncio.run(main())
