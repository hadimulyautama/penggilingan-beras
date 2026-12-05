import asyncio,json,os
from sqlalchemy import select,text,table,column,Integer,String,Date,DateTime,Numeric,insert,literal,func,cast
from app.database import SessionLocal
from app.config import settings
from sqlalchemy.engine import make_url
u=make_url(settings.database_url)
import re
owner=os.environ['FIXTURE_OWNER']
assert re.fullmatch(r'g1-serial-[a-f0-9]{12}',owner)
assert u.host==owner+'-pg' and u.database=='uji_g1_serial_'+owner.removeprefix('g1-serial-') and not u.query
async def sized_seed(pg,world,n):
    assert n in (100000,1000000)
    from app.models import PurchaseBatch,PurchaseBatchQc,PurchaseBatchQcSample,Supplier,User
    from app.database import now_local
    async with pg() as db:
        supplier=await db.scalar(select(Supplier.id).order_by(Supplier.id));uid=await db.scalar(select(User.id).order_by(User.id))
        if supplier is None:
            s=Supplier(nama_supplier='Supplier BM sintetis');db.add(s);await db.flush();supplier=s.id
        if uid is None:
            u=User(nama='Admin BM sintetis',role='admin',status='aktif',default_warehouse_id=world['gudang']['g1']);db.add(u);await db.flush();uid=u.id
        # Historical rows are explicitly legacy (no ledger event), received
        # batches are completed. No real balances or writers are exercised.
        await db.execute(text(f'''INSERT INTO timbangan_transaksi
          (kode,tanggal,arah,jenis_kode,cara_timbang,pihak_nama,supplier_id,nomor_polisi,
           timbang1_kg,timbang1_waktu,timbang2_kg,timbang2_waktu,netto_timbangan_kg,
           berat_barang_kg,berat_acuan_kg,status_tiket,status_transaksi)
          SELECT 'BM-PROF-'||lpad(i::text,6,'0'),
           CAST(:today AS date)-CASE WHEN i<{n-200} THEN i%1825 ELSE 0 END,
           'MASUK','GABAH_KERING','DUA_KALI','Supplier fixture BM',:supplier,
           'UJI '||lpad((i%1000)::text,4,'0'),12000,CAST(:now AS timestamptz),
           12000-(1000+(i%10)::numeric/100),CAST(:now AS timestamptz)+interval '30 minutes',
           1000+(i%10)::numeric/100,1000+(i%10)::numeric/100,0,'SELESAI','AKTIF'
          FROM generate_series(0,{n-1}) i'''),dict(today=now_local().date(),now=now_local(),supplier=supplier))
        t=table('timbangan_transaksi',column('id',Integer),column('kode',String),column('supplier_id',Integer),column('tanggal',Date),column('timbang1_waktu',DateTime(timezone=True)),column('berat_barang_kg',Numeric))
        cols=['kode_batch','supplier_id','berat_total_kg','kondisi_gabah','tanggal_pembelian','waktu_pembelian','input_by','status_batch','timbangan_transaksi_id','sumber_berat','warehouse_id']
        q=select(literal('BM-PB-')+func.lpad(cast(t.c.id,String),10,'0'),t.c.supplier_id,t.c.berat_barang_kg,literal('kering'),t.c.tanggal,t.c.timbang1_waktu,literal(uid),literal('selesai'),t.c.id,literal('timbangan'),literal(world['gudang']['g1'])).where(t.c.kode.like('BM-PROF-%'),t.c.kode<f'BM-PROF-{n-200:06}')
        await db.execute(insert(PurchaseBatch.__table__).from_select(cols,q))
        # Completed historical receipts must not create99800 outstanding QC
        # tasks. Preserve native checks; seed one valid sample and closed QC.
        qc_cols=['purchase_batch_id','biji_hijau','densiti','input_by','ditutup_pada','ditutup_by']
        await db.execute(insert(PurchaseBatchQc.__table__).from_select(qc_cols,
            select(PurchaseBatch.id,literal('hampir_tidak_ada'),literal('padat'),literal(uid),literal(now_local()),literal(uid)).where(PurchaseBatch.kode_batch.like('BM-PB-%'))))
        sample_cols=['purchase_batch_qc_id','nomor_sampel','kadar_air_1','kadar_air_2','biji_hijau','densiti','input_by']
        await db.execute(insert(PurchaseBatchQcSample.__table__).from_select(sample_cols,
            select(PurchaseBatchQc.id,literal(1),literal(13.0),literal(13.0),literal('hampir_tidak_ada'),literal('padat'),literal(uid)).join(PurchaseBatch,PurchaseBatch.id==PurchaseBatchQc.purchase_batch_id).where(PurchaseBatch.kode_batch.like('BM-PB-%'))))
        await db.commit()
        ids=list(await db.scalars(text("SELECT id FROM timbangan_transaksi WHERE kode=:code"),dict(code=f'BM-PROF-{n-201:06}')))
        counts=dict(tickets=await db.scalar(text("SELECT count(*) FROM timbangan_transaksi WHERE kode LIKE 'BM-PROF-%'")),received=await db.scalar(text("SELECT count(*) FROM purchase_batches WHERE kode_batch LIKE 'BM-PB-%'")))
        assert counts==dict(tickets=n,received=n-200)
        for name in ('timbangan_transaksi','purchase_batches','purchase_batch_qc','purchase_batch_qc_samples'):await db.execute(text('ANALYZE '+name))
        await db.commit()
    return dict(**counts,pending=200,closed_QC=n-200,detail_id=ids[0],legacy_completed_receipts=True,not_a_full_stock_or_ledger_capacity_fixture=True)
async def main():
 async with SessionLocal() as db: assert await db.scalar(text('SELECT count(*) FROM timbangan_transaksi'))==0
 v=await sized_seed(SessionLocal,{'gudang':json.loads(os.environ['FIXTURE_WORLD'])['warehouses']},100000)
 print('SCALE_RESULT='+json.dumps(v))
asyncio.run(main())
