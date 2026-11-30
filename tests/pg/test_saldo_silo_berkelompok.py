"""Read parity for all seven streams; transaction sessions retain native SQL."""
from decimal import Decimal as D
import pytest
from sqlalchemy import select
from app import performa
from app.database import now_local
from app.models import (Silo, User, Warehouse, Pelanggan, Jasa, PkGudang2Intake,
    PkPurchaseBatch, PkTumpukanToSilo, ByproductStock, BrokenKeSilo,
    BerasKeSilo, HasilSampingKeSilo, PolishingProcess, PolishingSiloUsage,
    OutgoingRecord, OutgoingItem)
from app.penggilingan.gudang2 import service as g2
from tests.pg.test_pk_karung import dunia, batch_baru
from tests.pg.test_halaman_bertahap import _sidik

pytestmark=pytest.mark.asyncio


async def halaman(fn,method='GET'):
    result=[]
    async def app(scope,receive,send):result.append(await fn())
    async def unused(*args):raise AssertionError('No transport needed for read context')
    await performa.PerformaMiddleware(app)(dict(type='http',method=method,path='/fixture-saldo'),unused,unused)
    return result[0]


async def sama_native(db,owner):
    expected={sid:g2._jumlah_saldo_silo((await db.execute(
        select(*g2._kolom_saldo_silo(sid,owner)))).one())
        for sid in await db.scalars(select(Silo.id))}
    actual=await halaman(lambda:g2._saldo_silo_halaman(db,owner))
    assert actual==expected
    return actual


@pytest.fixture
async def arus(pg,dunia):
    """Valid legacy rows across owners/warehouses, not production stock."""
    async with pg() as db:
        actor=await db.get(User,dunia[0]);now=now_local()
        sids=list(await db.scalars(select(Silo.id).order_by(Silo.id)))
        wh=Warehouse(nama_gudang='Gudang saldo lain',kode_fungsi='g2');db.add(wh)
        customer=Pelanggan(nama_pelanggan='Pemilik fixture saldo');db.add(customer);await db.flush()
        order=Jasa(kode='JAS-SALDO-GROUP',pelanggan_id=customer.id);db.add(order)
        empty=Silo(nama_silo='Kosong lain',warehouse_id=wh.id);db.add(empty);await db.flush()
        for i,owner in enumerate((None,order.id)):
            sid=sids[i]
            intake=PkGudang2Intake(sumber_tipe='beli_luar',tujuan='silo',silo_id=sid,
                warehouse_id=actor.default_warehouse_id,berat_kg=D('40.25'),jasa_id=owner,
                tanggal_masuk=now.date(),waktu_masuk=now,input_by=actor.id)
            process=PolishingProcess(kode_proses=f'POL-SALDO-{i}',jasa_id=owner,
                waktu_mulai=now,created_by=actor.id,status='selesai')
            source=ByproductStock(warehouse_id=actor.default_warehouse_id,jenis_produk='broken',
                source_type='manual',berat_kg=100,jasa_id=owner,tanggal=now.date(),waktu=now,input_by=actor.id)
            db.add_all([intake,process,source]);await db.flush()
            common=dict(silo_id=sid,tanggal=now.date(),waktu=now,input_by=actor.id,jasa_id=owner)
            db.add(BrokenKeSilo(kode_pindah=f'BKS-SALDO-{i}',byproduct_stock_id=source.id,
                berat_kg=D('10.01'),**common))
            db.add(BrokenKeSilo(kode_pindah=f'BKS-BATAL-{i}',byproduct_stock_id=source.id,
                berat_kg=999,dibatalkan_pada=now,**common))
            db.add(BerasKeSilo(kode_pindah=f'BRS-SALDO-{i}',jenis='medium',
                polishing_process_id=process.id,berat_kg=D('7.02'),**common))
            db.add(HasilSampingKeSilo(kode_pindah=f'HSS-SALDO-{i}',jenis='menir',
                polishing_process_id=process.id,berat_kg=D('3.03'),**common))
            db.add(PolishingSiloUsage(polishing_process_id=process.id,silo_id=sid,
                awal_tetap_kg=D('20.02'),masuk_tetap_kg=0,berat_akhir_kg=0,
                terpakai_lama_kg=D('20.02'),bobot_karung_dinamis=False))
            outgoing=OutgoingRecord(kode=f'OUT-SALDO-{i}',jasa_id=owner,
                tanggal=now.date(),waktu=now,input_by=actor.id,status='selesai')
            db.add(outgoing);await db.flush()
            db.add(OutgoingItem(outgoing_record_id=outgoing.id,item_type='pk_g2',silo_id=sid,berat_kg=D('5.01')))
        await db.commit()
        return dict(silos=sids,empty=empty.id,actor=actor.id)


@pytest.mark.parametrize('owner',['pabrik','jasa','semua'])
async def test_all_streams_owner_cancellation_empty_and_other_location(pg,arus,owner):
    before=await _sidik(pg)
    async with pg() as db:
        values=await sama_native(db,owner)
        assert values[arus['empty']]==0
        assert values[arus['silos'][0]]==pytest.approx(35.28 if owner!='jasa' else 0)
        assert values[arus['silos'][1]]==pytest.approx(35.28 if owner!='pabrik' else 0)
    assert await _sidik(pg)==before


async def test_dynamic_bag_weight_change_cancel_and_fresh_GET(pg,dunia):
    async with pg() as db:
        user,batch,intake=await batch_baru(db,dunia,n=4,w=D('100.03'))
        await g2.pindah_tumpukan_ke_silo(db,user=user,intake_id=intake.id,nama_silo='A',jumlah_karung=1)
        sid=(await g2.get_g2_silo(db,'A')).id
        first=await sama_native(db,'pabrik');assert first[sid]==25.0075
        batch.berat_total_kg=D('100.07');await db.commit()
        second=await sama_native(db,'pabrik');assert second[sid]==25.0175
        move=await db.scalar(select(PkTumpukanToSilo));move.dibatalkan_pada=now_local();await db.commit()
        assert (await sama_native(db,'pabrik'))[sid]==0


@pytest.mark.parametrize('method',['POST','GET'])
async def test_transaction_and_dirty_GET_keep_native_reader(pg,dunia,monkeypatch,method):
    async with pg() as db:
        user,batch,intake=await batch_baru(db,dunia,n=None,w=50)
        if method=='GET':db.add(Warehouse(nama_gudang='Pending fixture',kode_fungsi='g1'))
        def forbidden(*args):raise AssertionError('Grouped query used in transaction/dirty session')
        monkeypatch.setattr(g2,'_query_saldo_silo_berkelompok',forbidden)
        await halaman(lambda:g2._saldo_silo_halaman(db,'pabrik'),method)
        await db.rollback()
