"""Regression for PR131 review: reservation coverage and small positive tails."""
import copy
import json
from decimal import Decimal as D
import pytest
from sqlalchemy import select,func
from app.database import now_local
from app.models import (User,OutgoingRecord,OutgoingItem,ByproductStock,Peristiwa,ActivityLog,Warehouse)
from app.services import kepemilikan_otomatis as auto,kepemilikan_detail as native,kepemilikan as s
from tests.pg.test_kepemilikan_broken_otomatis import world,seed,body,save
pytestmark=pytest.mark.asyncio

async def order(pg,w,*,owner=None,pending='500',loaded='0',warehouse=None):
    async with pg() as db:
        now=now_local();r=OutgoingRecord(kode='OUT-REVIEW-PENDING',tanggal=now.date(),waktu=now,input_by=w['user'],warehouse_id=warehouse or w['wh'],status='perintah')
        db.add(r);await db.flush();item=OutgoingItem(outgoing_record_id=r.id,item_type='byproduct_curah',jenis_byproduct='broken',jasa_id=owner,berat_perintah_kg=D(pending)+D(loaded),berat_kg=D(loaded));db.add(item);await db.commit();return r.id,item.id

async def incoming(pg,w,amount,owner=None):
    async with pg() as db:
        now=now_local();r=ByproductStock(jenis_produk='broken',source_type='retur',source_id=None,warehouse_id=w['wh'],berat_kg=D(amount),jasa_id=owner,tanggal=now.date(),waktu=now,input_by=w['user']);db.add(r);await db.commit();return r.id


@pytest.mark.parametrize('pending,existing,loaded,reverse',[
 ('500','0','0',False),('0.25','0','0',False),('500.01','100.00','0',False),
 ('500','100','100',False),('500','0','300',False),('500','0','0',True)])
async def test_preview_save_preserve_orders_and_exact_coverage(pg,world,pending,existing,loaded,reverse):
    w=world;owner=w['owners'][2] if reverse else None;dest=None if reverse else w['owners'][0]
    p=await seed(pg,w,owner)
    if D(existing):await incoming(pg,w,existing,owner)
    oid,iid=await order(pg,w,owner=owner,pending=pending,loaded=loaded)
    async with pg() as db:
        records=[s.raw(await db.get(OutgoingRecord,oid)),s.raw(await db.get(OutgoingItem,iid))]
        before=[await auto.saldo(db,x) for x in [owner,dest]]
        b=await body(db,w,p,dest);pre=await auto.periksa(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p,req=b)
        coverage=sum((D(x['kg']) for x in pre['plan']['preparation']),D(0))
        assert coverage==max(D(0),D(pending)+D(loaded)-D(existing))
        assert pre['plan']['parts'][0]['after']==str(D(2400)-D(800)-coverage)
        assert await db.scalar(select(func.count()).select_from(ByproductStock).where(ByproductStock.source_id==p,ByproductStock.source_type=='polishing'))==0
        await db.rollback()
    result,b=await save(pg,w,p,dest)
    async with pg() as db:
        assert [s.raw(await db.get(OutgoingRecord,oid)),s.raw(await db.get(OutgoingItem,iid))]==records
        assert [await auto.saldo(db,x) for x in [owner,dest]]==[before[0]-800,before[1]+800]
        event=await db.get(Peristiwa,result['events'][0]);bound=json.loads(await db.scalar(select(ActivityLog.new_value).where(ActivityLog.record_id==event.id,ActivityLog.table_name=='peristiwa',ActivityLog.field_name=='cakupan_pesanan')))
        assert sum(D(x['kg']) for x in bound)==coverage
        for x in bound:
            row=await db.get(ByproductStock,x['stock_id']);assert row.jasa_id==owner and row.warehouse_id==w['wh']
            assert await db.scalar(select(ActivityLog.id).where(ActivityLog.table_name=='byproduct_stock',ActivityLog.record_id==row.id,ActivityLog.field_name=='cakupan_pesanan_kepemilikan'))
        old_count=await db.scalar(select(func.count()).select_from(ByproductStock))
        again=await auto.simpan(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p,req=b);await db.commit()
        assert again['retry'] and await db.scalar(select(func.count()).select_from(ByproductStock))==old_count
        ctx=await auto.konteks(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p)
        assert D(ctx['parts'][0]['total'])==D(pre['plan']['parts'][0]['after'])


@pytest.mark.parametrize('tail',['0.01','0.25','0.50','0.51'])
async def test_positive_tail_can_move_and_audit_exactly(pg,world,tail):
    w=world;p=await seed(pg,w)
    await save(pg,w,p,w['owners'][0],str(D('2400')-D(tail)))
    async with pg() as db:
        ctx=await auto.konteks(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p)
        assert D(ctx['parts'][0]['available'])==D(tail)
        if D(tail)<=D('.50'):
            from app.models import PolishingProcess
            from app.services.saldo_broken_silo import proses
            silo=await proses(db,await db.get(PolishingProcess,p),None,w['wh'])
            assert silo['mesin']==0 # existing silo tolerance is deliberately unchanged
    result,_=await save(pg,w,p,w['owners'][0],tail)
    async with pg() as db:
        event=await db.get(Peristiwa,result['events'][0]);assert D(event.muatan['kg'])==D(tail)
        assert await auto.saldo(db,None)==0
        assert await auto.saldo(db,w['owners'][0])==D('7400.55')


async def test_coverage_follows_source_fifo_without_changing_selected_origin(pg,world):
    from app.models import PolishingProcess,PolishingOutputLog
    w=world;first=await seed(pg,w)
    async with pg() as db:
        (await db.get(PolishingProcess,first)).kode_proses='POL-COVER-OLDER'
        (await db.scalar(select(PolishingOutputLog).where(PolishingOutputLog.polishing_process_id==first))).berat_kg=100
        await db.commit()
    selected=await seed(pg,w);await order(pg,w)
    async with pg() as db:
        b=await body(db,w,selected,w['owners'][0]);pre=await auto.periksa(db,user=await db.get(User,w['user']),kind=auto.KIND,id=selected,req=b)
        assert [x['process_id'] for x in pre['plan']['preparation']]==[first,selected]
        assert [D(x['kg']) for x in pre['plan']['preparation']]==[100,400]
    result,_=await save(pg,w,selected,w['owners'][0])
    async with pg() as db:
        event=await db.get(Peristiwa,result['events'][0]);assert event.muatan['lines'][0]['source_before']['source_id']==selected
        links=json.loads(await db.scalar(select(ActivityLog.new_value).where(ActivityLog.record_id==event.id,ActivityLog.table_name=='peristiwa',ActivityLog.field_name=='cakupan_pesanan')));assert [D(x['kg']) for x in links]==[100,400]


async def test_failure_after_preparation_rolls_back_even_if_caller_commits(pg,world,monkeypatch):
    w=world;p=await seed(pg,w);await order(pg,w)
    async with pg() as db:
        b=await body(db,w,p,w['owners'][0]);pre=await auto.periksa(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p,req=b);await db.rollback();b.update(review=pre['review'],confirm=True)
        async def fail(*a,**k):raise s.InventoryError('native failure after coverage')
        with monkeypatch.context() as patch:
            patch.setattr(native,'simpan',fail)
            with pytest.raises(s.InventoryError,match='native failure'):
                await auto.simpan(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p,req=b)
        await db.commit()
        assert await db.scalar(select(func.count()).select_from(ByproductStock).where(ByproductStock.source_id==p,ByproductStock.source_type=='polishing'))==0
        assert await db.scalar(select(func.count()).select_from(Peristiwa))==0
        result=await auto.simpan(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p,req=b);await db.commit();assert result['recorded']


async def test_changed_order_invalidates_preview_before_binding(pg,world):
    w=world;p=await seed(pg,w);_,iid=await order(pg,w)
    async with pg() as db:
        b=await body(db,w,p,w['owners'][0]);pre=await auto.periksa(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p,req=b);await db.rollback();b.update(review=pre['review'],confirm=True)
        item=await db.get(OutgoingItem,iid);item.berat_perintah_kg=D('500.01');await db.commit()
        with pytest.raises(s.InventoryError,match='berubah'):
            await auto.simpan(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p,req=b)
        await db.commit()
        assert await db.scalar(select(func.count()).select_from(ByproductStock).where(ByproductStock.source_id==p,ByproductStock.source_type=='polishing'))==0


async def test_other_warehouse_unbacked_order_is_not_funded_from_this_source(pg,world):
    w=world;p=await seed(pg,w)
    async with pg() as db:
        wh=Warehouse(nama_gudang='Gudang fixture lain',aktif=True);db.add(wh);await db.commit();wid=wh.id
    await order(pg,w,warehouse=wid)
    async with pg() as db:
        with pytest.raises(s.InventoryError,match='gudang lain'):
            await auto.konteks(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p)
        assert await db.scalar(select(func.count()).select_from(ByproductStock).where(ByproductStock.source_id==p,ByproductStock.source_type=='polishing'))==0


async def test_binary_float_residue_does_not_consume_transfer_hundredth(pg,world):
    from app.models import BrokenKeSilo,Silo
    w=world;p=await seed(pg,w);rid=await incoming(pg,w,'1000.30')
    async with pg() as db:
        now=now_local();silo=await db.scalar(select(Silo).where(Silo.warehouse_id==w['wh']))
        db.add(BrokenKeSilo(kode_pindah='BR-ROUND-FIXTURE',byproduct_stock_id=rid,silo_id=silo.id,berat_kg=1000,tanggal=now.date(),waktu=now,input_by=w['user'],jasa_id=None));await db.commit()
    await order(pg,w,pending='500',loaded='0.30')
    result,_=await save(pg,w,p,w['owners'][0])
    async with pg() as db:
        event=await db.get(Peristiwa,result['events'][0]);assert D(event.muatan['kg'])==800
        links=json.loads(await db.scalar(select(ActivityLog.new_value).where(ActivityLog.record_id==event.id,ActivityLog.table_name=='peristiwa',ActivityLog.field_name=='cakupan_pesanan')));assert sum(D(x['kg']) for x in links)==500


async def test_pending_coverage_two_corrections_cancel_no_rebinding(pg,world):
    from tests.pg.test_kepemilikan_koreksi import change
    w=world;p=await seed(pg,w);_,iid=await order(pg,w)
    result,body=await save(pg,w,p,w['owners'][0]);ident=result['events'][0]
    async with pg() as db:
        pending=s.raw(await db.get(OutgoingItem,iid))
        cover=await db.scalar(select(ByproductStock).join(ActivityLog,ActivityLog.record_id==ByproductStock.id).where(ActivityLog.table_name=='byproduct_stock',ActivityLog.field_name=='cakupan_pesanan_kepemilikan'))
        cover_id=cover.id;cover_before=s.raw(cover)
    for amount in [600,700]:
        await change(pg,w,ident,amount)
        async with pg() as db:
            assert await auto.saldo(db,None)==D(2400-amount)
            assert await auto.saldo(db,w['owners'][0])==D('5000.55')+amount
            assert s.raw(await db.get(ByproductStock,cover_id))==cover_before
            assert s.raw(await db.get(OutgoingItem,iid))==pending
    await change(pg,w,ident,mode='batal',quantity=None)
    async with pg() as db:
        assert await auto.saldo(db,None)==D(2400)
        assert await auto.saldo(db,w['owners'][0])==D('5000.55')
        assert s.raw(await db.get(ByproductStock,cover_id))==cover_before
        assert s.raw(await db.get(OutgoingItem,iid))==pending
        assert await db.scalar(select(func.count()).select_from(ActivityLog).where(ActivityLog.field_name=='cakupan_pesanan_kepemilikan'))==1
