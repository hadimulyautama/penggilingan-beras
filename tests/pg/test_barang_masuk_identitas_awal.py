"""Page-before-enrichment preserves full native read contract, no writes."""
import json
from dataclasses import asdict,is_dataclass
from sqlalchemy import select,text
from sqlalchemy.ext.asyncio import async_sessionmaker
import pytest
from app.models import User,PurchaseBatch,Supplier
from app.database import now_local
from app.services import barang_masuk_daftar as bm
from tests.pg.test_konsolidasi_pekerjaan import lengkap,stok_lengkap,sosoh_jasa
from tests.pg.test_barang_masuk_pencarian import seed
from tests.pg.test_tiket_antrean_produksi import _klien,_tiket
from tests.pg.test_halaman_bertahap import _sidik
pytestmark=pytest.mark.asyncio

def normal(v):
 return json.dumps(v,default=lambda x:asdict(x) if is_dataclass(x) else str(x),sort_keys=True)

def native_builder(real):
 def native(g1,g2,terbatas=False,**ignored):return real(g1,g2,terbatas)
 return native

async def user_for(pg,warehouse):
 client=await _klien(pg,role='operator',gudang_id=warehouse)
 async with pg() as db:
  user=await db.scalar(select(User).where(User.nama=='Uji operator',User.default_warehouse_id==warehouse).order_by(User.id.desc()))
 return client,user

async def test_complete_reader_filters_owners_order_and_scopes(pg,lengkap,monkeypatch):
 ids=await seed(pg,160);w=lengkap
 async with pg() as db:
  await db.execute(text("UPDATE timbangan_transaksi SET tanggal='2026-01-01',timbang1_waktu='2026-01-01 01:00:00+00' WHERE id=ANY(:ids)"),dict(ids=ids))
  await db.execute(text('UPDATE purchase_batches SET warehouse_id=:g2 WHERE timbangan_transaksi_id=ANY(:ids)'),dict(g2=w['gudang']['g2'],ids=ids[-7:]))
  await db.execute(text('UPDATE purchase_batches SET dibatalkan_pada=now() WHERE timbangan_transaksi_id=ANY(:ids)'),dict(ids=ids[55:58]))
  await db.execute(text("UPDATE timbangan_transaksi SET arah='KELUAR' WHERE id=:id"),dict(id=ids[60]))
  # G1 permits one active receipt per ticket. Keep the real unique guard;
  # mixed-source G2 is covered by native regression, never fabricated here.
  await db.execute(text('UPDATE purchase_batches SET supplier_id=NULL,jasa_id=:j WHERE timbangan_transaksi_id=:id'),dict(j=w['jasa_id'],id=ids[-11]))
  await db.execute(text('UPDATE timbangan_transaksi SET jasa=true,pelanggan_id=:p,jasa_id=:j WHERE id=:id'),dict(p=w['pelanggan_id'],j=w['jasa_id'],id=ids[-11]))
  await db.commit()
 clients=[]
 try:
  for wh in ['g1','g2']:
   c,u=await user_for(pg,w['gudang'][wh]);clients.append(c)
   if wh=='g1':g1user=u
   else:g2user=u
  before=await _sidik(pg);real=bm.dasar_diterima
  options=[{},dict(batas=10),dict(batas=50),dict(batas=100),dict(halaman=2),dict(halaman=999),dict(cari='TB-CARI'),dict(cari='100%_Uji'),dict(cari='no-match'),dict(pid=w['pelanggan_id']),dict(pid=w['lain']),dict(pemilik='jasa'),dict(pemilik='pabrik'),dict(gudang='g1'),dict(gudang='g2'),dict(jenis='gabah_kering'),dict(pemasok='missing'),dict(cari='  ')]
  checks=0
  for user,g1,g2,admin in [(g1user,True,False,False),(g2user,False,True,False),(None,True,True,True)]:
   for kw in options:
    async with pg() as db:
     await db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
     monkeypatch.setattr(bm,'dasar_diterima',native_builder(real))
     old=await bm.daftar(db,g1=g1,g2=g2,admin=admin,status='diterima',user=user,**kw)
     monkeypatch.setattr(bm,'dasar_diterima',real)
     new=await bm.daftar(db,g1=g1,g2=g2,admin=admin,status='diterima',user=user,**kw)
    assert normal(old)==normal(new),(g1,g2,kw)
    assert len(new['riwayat'])==len({x['id'] for x in new['riwayat']})
    if g1 and not g2 and not kw:
     assert [x['id'] for x in new['riwayat']]==sorted([x['id'] for x in new['riwayat']],reverse=True)
     assert ids[-11] in [x['id'] for x in new['riwayat']]
    checks+=1
  assert checks==54 and await _sidik(pg)==before
 finally:
  monkeypatch.setattr(bm,'dasar_diterima',real)
  for c in clients:await c.aclose()

@pytest.mark.parametrize('batas',[10,20,50,100])
@pytest.mark.parametrize('visible',[0,10,30])
async def test_old_sparse_and_small_or_empty_page(pg,lengkap,monkeypatch,visible,batas):
 ids=await seed(pg,80);c,user=await user_for(pg,lengkap['gudang']['g1'])
 try:
  async with pg() as db:
   await db.execute(text('UPDATE purchase_batches SET warehouse_id=:g2 WHERE timbangan_transaksi_id=ANY(:ids)'),dict(g2=lengkap['gudang']['g2'],ids=ids))
   if visible:await db.execute(text('UPDATE purchase_batches SET warehouse_id=:g1 WHERE timbangan_transaksi_id=ANY(:ids)'),dict(g1=lengkap['gudang']['g1'],ids=ids[:visible]))
   await db.commit()
  real=bm.dasar_diterima
  async with pg() as db:
   monkeypatch.setattr(bm,'dasar_diterima',native_builder(real));old=await bm.daftar(db,g1=True,g2=False,admin=False,status='diterima',user=user,batas=batas)
   monkeypatch.setattr(bm,'dasar_diterima',real);new=await bm.daftar(db,g1=True,g2=False,admin=False,status='diterima',user=user,batas=batas)
  assert normal(old)==normal(new) and new['jumlah']==visible
  assert [x['id'] for x in new['riwayat']]==sorted(ids[:visible],reverse=True)[:bm.ukuran_diterima(batas)]
 finally:await c.aclose()

async def test_snapshot_then_fresh_commit(pg,lengkap,monkeypatch):
 await seed(pg,80);c,user=await user_for(pg,lengkap['gudang']['g1']);real=bm.dasar_diterima
 rr=pg.kw['bind'].execution_options(isolation_level='REPEATABLE READ');factory=async_sessionmaker(rr,expire_on_commit=False)
 try:
  async with factory() as db:
   await db.execute(text('SET TRANSACTION READ ONLY'))
   monkeypatch.setattr(bm,'dasar_diterima',native_builder(real));old=await bm.daftar(db,g1=True,g2=False,admin=False,status='diterima',user=user)
   async with pg() as writer:
    sup=await writer.scalar(select(Supplier.id).order_by(Supplier.id));tid=await _tiket(writer,'IDS-CONCURRENT','GABAH_KERING');now=now_local()
    writer.add(PurchaseBatch(kode_batch='IDS-CONCURRENT-PB',supplier_id=sup,berat_total_kg=1000,kondisi_gabah='kering',tanggal_pembelian=now.date(),waktu_pembelian=now,input_by=user.id,status_batch='selesai',timbangan_transaksi_id=tid,sumber_berat='timbangan',warehouse_id=lengkap['gudang']['g1']))
    await writer.commit()
   monkeypatch.setattr(bm,'dasar_diterima',real);new=await bm.daftar(db,g1=True,g2=False,admin=False,status='diterima',user=user)
   assert normal(old)==normal(new) and tid not in [x['id'] for x in new['riwayat']]
  async with pg() as db:
   assert await db.scalar(text('SHOW transaction_isolation'))=='read committed'
   fresh=await bm.daftar(db,g1=True,g2=False,admin=False,status='diterima',user=user)
   assert fresh['jumlah']==old['jumlah']+1 and fresh['riwayat'][0]['id']==tid
 finally:
  monkeypatch.setattr(bm,'dasar_diterima',real);await c.aclose();await rr.dispose()
