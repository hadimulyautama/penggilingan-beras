"""Partial actual-weight returns share the native claim, stock and audit path.

v2 pending records are seeded here to test reader/rollback compatibility
before the HTTP proposal writer is enabled. No private capacity ledger.
"""
import asyncio
from decimal import Decimal as D
import pytest
from sqlalchemy import select, func

from app.database import now_local
from app.models import (OutgoingItem,PackageSize,Warehouse,FinishedGoodsStock as FG,
                        CustomerReturn,CustomerReturnItem,User,Peristiwa)
from app.penggilingan.inventory.models import ReturRincian
from app.services import retur_pengajuan as native, koreksi_retur_pelanggan as correction
from tests.pg.test_retur_pengajuan import asal,selesai
from tests.pg.test_koreksi_retur_pelanggan import req_plan,save,update_fixture_ticket

pytestmark=pytest.mark.asyncio


@pytest.fixture
async def original(pg,asal):
    async with pg() as db:
        (await db.scalar(select(PackageSize))).ukuran_kg=50
        out=await db.get(OutgoingItem,asal['iid'])
        out.jumlah_karung=1;out.berat_kg=D('50.00')
        g2=await db.scalar(select(Warehouse).where(Warehouse.kode_fungsi=='g2'))
        db.add(FG(product_sku_id=out.product_sku_id,source_type='polishing',source_id=None,
            jumlah_karung=1,berat_total_kg=D('50.00'),warehouse_id=g2.id,
            waktu=now_local(),input_by=asal['uid'],kemasan_mengurangi_stok=False))
        await db.commit()
    await selesai(pg,asal,20)
    return asal


async def pending_v2(pg,obj,kg='20.00',*,ticket=0,physical=1):
    """Seed only a native pending-format record, not an accepted receipt."""
    async with pg() as db:
        await native.kunci_asal(db,obj['oid'])
        items,used=await native.sisa_asal(db,obj['oid'])
        payload=await native.susun_muatan(db,items,used,{obj['iid']:str(kg)},
            karung_item={obj['iid']:physical},bentuk_item={obj['iid']:'curah'})
        row=ReturRincian(outgoing_record_id=obj['oid'],timbangan_transaksi_id=obj['tiket'][ticket],
            input_by=obj['uid'],muatan=payload,wajib_manual=False)
        db.add(row);await db.flush();await db.commit()
        return row.id


async def accept(pg,rid):
    from app.services.retur_penerimaan import periksa_dan_terima
    async with pg() as db:
        receipt=await periksa_dan_terima(db,rid)
        await db.commit()
        return receipt.id if receipt else None


async def receive(pg,obj):
    await update_fixture_ticket(pg,obj,'20.00')
    rid=await pending_v2(pg,obj)
    ident=await accept(pg,rid)
    assert ident
    async with pg() as db:
        item=await db.scalar(select(CustomerReturnItem).where(CustomerReturnItem.customer_return_id==ident))
        return dict(obj,id=ident,rid=rid,item=item.id,stock=item.finished_goods_stock_id,kind='finished_goods')


async def test_actual_twenty_is_not_one_intact_fifty_kg_bag(pg,original):
    obj=await receive(pg,original)
    ids=await asyncio.gather(accept(pg,obj['rid']),accept(pg,obj['rid']))
    assert ids==[obj['id'],obj['id']]
    async with pg() as db:
        stock=await db.get(FG,obj['stock']);item=await db.get(CustomerReturnItem,obj['item'])
        out=await db.get(OutgoingItem,obj['iid']);proposal=await db.get(ReturRincian,obj['rid'])
        assert stock.berat_total_kg==item.berat_total_kg==D('20.00')
        assert stock.jumlah_karung==item.jumlah_karung==0
        assert stock.curah_kemas_ulang and not stock.kemasan_mengurangi_stok
        assert stock.source_id==obj['id'] and stock.source_type=='retur'
        assert item.outgoing_item_id==out.id and out.berat_kg==D('50.00') and out.jumlah_karung==1
        assert proposal.muatan[0]['jumlah_karung']==1  # physical container only
        assert await db.scalar(select(func.count()).select_from(CustomerReturn))==1
        assert await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis==correction.ASAL))==1
        _,used=await native.sisa_asal(db,out.outgoing_record_id)
        assert used[out.id]['kg']==D('20.00') and used[out.id]['karung']==0
        from app.services import retur_detail_timbang
        view=await retur_detail_timbang.baca(db,obj['tiket'][0])
        assert view['muatan'][0]['satuan']=='kg' and view['muatan'][0]['jumlah_karung']==1
        assert D(view['total_rincian_kg'])==D('20.00')


async def test_two_corrections_cancel_and_retry_keep_mass_and_claims(pg,original):
    obj=await receive(pg,original)
    for i,weight in enumerate(('19.99','18.01')):
        await update_fixture_ticket(pg,obj,weight)
        req,plan=await req_plan(pg,obj,number=weight)
        key=f'actual-return-correction-{i:020d}'
        eid=await save(pg,obj,req,plan,key)
        assert await save(pg,obj,req,plan,key)==eid
        async with pg() as db:
            stock=await db.get(FG,obj['stock']);item=await db.get(CustomerReturnItem,obj['item'])
            assert stock.berat_total_kg==item.berat_total_kg==D(weight)
            assert stock.jumlah_karung==item.jumlah_karung==0
            assert stock.curah_kemas_ulang
            _,used=await native.sisa_asal(db,obj['oid'])
            assert used[obj['iid']]['kg']==D(weight)
    req,plan=await req_plan(pg,obj,number='0',action='batal')
    eid=await save(pg,obj,req,plan,'actual-return-cancel-0000000000000')
    assert await save(pg,obj,req,plan,'actual-return-cancel-0000000000000')==eid
    assert await accept(pg,obj['rid'])==obj['id']
    async with pg() as db:
        assert (await db.get(FG,obj['stock'])).berat_total_kg==0
        assert (await db.get(CustomerReturnItem,obj['item'])).berat_total_kg==0
        assert (await db.get(OutgoingItem,obj['iid'])).berat_kg==D('50.00')
        _,used=await native.sisa_asal(db,obj['oid'])
        assert used[obj['iid']]['kg']==0 and used[obj['iid']]['karung']==0


async def test_pending_partial_claims_share_same_fifty_kg_capacity(pg,original):
    obj=original
    await pending_v2(pg,obj,'20.00')
    with pytest.raises(ValueError,match='kumulatif'):
        await pending_v2(pg,obj,'30.01',ticket=1)
    rid=await pending_v2(pg,obj,'30.00',ticket=1)
    async with pg() as db:
        _,used=await native.sisa_asal(db,obj['oid'])
        assert used[obj['iid']]['kg']==D('50.00') and used[obj['iid']]['karung']==0
        assert (await db.get(ReturRincian,rid)).customer_return_id is None
        assert await db.scalar(select(func.count()).select_from(CustomerReturn))==0


@pytest.mark.parametrize('bad',[dict(format_retur=3,bentuk_stok='curah'),
    dict(format_retur=2,bentuk_stok='kemasan'),dict(bentuk_stok='curah')])
async def test_unknown_payload_formats_fail_closed(pg,original,bad):
    obj=original;rid=await pending_v2(pg,obj)
    async with pg() as db:
        row=await db.get(ReturRincian,rid)
        body=dict(row.muatan[0]);body.pop('format_retur');body.pop('bentuk_stok');body.update(bad)
        row.muatan=[body];await db.commit()
    with pytest.raises(ValueError,match='Format penerimaan'):
        await accept(pg,rid)
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(CustomerReturn))==0


async def test_projection_and_edit_form_use_actual_kg_without_saving(pg,original):
    from tests.pg.test_barang_keluar import _klien
    obj=await receive(pg,original)
    async with pg() as db:
        data=await correction.data(db,obj['id'],await db.get(User,obj['uid']))
        field=next(f for f in data['fields'] if f['name']=='jumlah_'+str(obj['item']))
        assert 'kg curah' in field['label'] and field['step']=='0.01'
        assert D(data['values'][field['name']])==D('20.00')
    async with await _klien(pg,obj['uid'],'partial-return-correction-browser-entry') as client:
        response=await client.get(f'/koreksi-persediaan/retur-pelanggan/{obj["id"]}')
        assert response.status_code==200 and 'kg curah yang benar' in response.text
    async with pg() as db:
        assert (await db.get(FG,obj['stock'])).berat_total_kg==D('20.00')
