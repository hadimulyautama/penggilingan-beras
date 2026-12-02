"""Partial actual-weight returns share the native claim, stock and audit path.

Compatibility cases seed v2 pending records; public-writer and HTTP cases
also exercise the authorized native path end to end. No private ledger.
"""
import asyncio
from decimal import Decimal as D
import pytest
from sqlalchemy import select, func, text

from app.database import now_local
from app.models import (OutgoingItem,PackageSize,Warehouse,FinishedGoodsStock as FG,
                        CustomerReturn,CustomerReturnItem,User,Peristiwa,ProductSku)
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
        key=f'actual-edit-{i:020d}'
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
    eid=await save(pg,obj,req,plan,'actual-cancel-0000000000000000')
    assert await save(pg,obj,req,plan,'actual-cancel-0000000000000000')==eid
    assert await accept(pg,obj['rid'])==obj['id']
    async with pg() as db:
        assert (await db.get(FG,obj['stock'])).berat_total_kg==0
        assert (await db.get(CustomerReturnItem,obj['item'])).berat_total_kg==0
        assert (await db.get(OutgoingItem,obj['iid'])).berat_kg==D('50.00')
        _,used=await native.sisa_asal(db,obj['oid'])
        assert used[obj['iid']]['kg']==0 and used[obj['iid']]['karung']==0
        from app.services.retur_detail_timbang import baca
        assert (await baca(db,obj['tiket'][0]))['status']=='dibatalkan'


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


async def propose_actual(pg,obj,kg='20.00',*,ticket=0,physical=1):
    async with pg() as db:
        row=await native.simpan(db,pengiriman_id=obj['oid'],tiket_id=obj['tiket'][ticket],
            jumlah={obj['iid']:str(kg)},pelaku_id=obj['uid'],
            bentuk_item={obj['iid']:'curah'},karung_item={obj['iid']:physical})
        await db.commit();return row.id


def partial_form(obj,token,kg='20.00',*,ticket=0):
    return dict(_csrf=token,item_id=str(obj['iid']),jumlah='0',
        tiket_id=str(obj['tiket'][ticket]),**{f'bentuk_{obj["iid"]}':'curah',
        f'berat_aktual_{obj["iid"]}':kg,f'karung_{obj["iid"]}':'1'})


async def test_http_actual_return_is_atomic_and_repeated_post_cannot_credit_twice(pg,original):
    from tests.pg.test_barang_keluar import _klien
    obj=original;url=f'/barang-keluar/{obj["oid"]}/retur'
    async with await _klien(pg,obj['uid'],'partial-native-http') as client:
        page=await client.get(url)
        assert page.status_code==200 and 'Bobot aktual retur (kg)' in page.text
        token=(await client.get('/api/sesi-formulir')).json()['token']
        form=partial_form(obj,token)
        response=await client.post(url,data=form,headers={'Accept':'application/json'})
        assert response.status_code==200,response.text
        ident=response.json()['pengajuan_id']
        repeated=await client.post(url,data=form,headers={'Accept':'application/json'})
        assert repeated.status_code==400 and 'sudah' in repeated.json()['detail']
        detail=await client.get(f'/retur/pengajuan/{ident}?tab_detail=barang')
        assert detail.status_code==200 and 'Terbuka / sebagian' in detail.text
    async with pg() as db:
        stock=await db.scalar(select(FG).where(FG.source_type=='retur'))
        assert stock.berat_total_kg==D('20.00') and stock.jumlah_karung==0 and stock.curah_kemas_ulang
        assert await db.scalar(select(func.count()).select_from(CustomerReturn))==1
        assert (await db.get(OutgoingItem,obj['iid'])).berat_kg==D('50.00')


async def test_new_pending_partial_is_received_by_worker_without_opening_page(pg,original):
    from app.services.retur_pekerja import sekali
    obj=original
    async with pg() as db:
        await db.execute(text("UPDATE timbangan_transaksi SET status_tiket='TERBUKA',timbang2_kg=NULL,berat_barang_kg=NULL WHERE id=:id"),{'id':obj['tiket'][0]})
        await db.commit()
    rid=await propose_actual(pg,obj)
    await sekali()
    async with pg() as db:
        assert (await db.get(ReturRincian,rid)).customer_return_id is None
    await selesai(pg,obj,20)
    await sekali();await sekali()
    async with pg() as db:
        assert (await db.get(ReturRincian,rid)).customer_return_id
        assert await db.scalar(select(func.sum(FG.berat_total_kg)).where(FG.source_type=='retur'))==D('20.00')
        assert await db.scalar(select(func.count()).select_from(CustomerReturn))==1


async def test_real_native_claims_twenty_plus_thirty_and_no_extra_return(pg,original):
    obj=original
    async with pg() as db:
        await db.execute(text("UPDATE timbangan_transaksi SET status_tiket='SELESAI',timbang2_kg=8970,berat_barang_kg=30 WHERE id=:id"),{'id':obj['tiket'][1]})
        await db.commit()
    a=await propose_actual(pg,obj,'20.00')
    with pytest.raises(ValueError,match='kumulatif'):
        await propose_actual(pg,obj,'30.01',ticket=1)
    # A partial receipt cannot be followed by another nominal full50kg bag.
    async with pg() as db:
        with pytest.raises(ValueError,match='kumulatif'):
            await native.simpan(db,pengiriman_id=obj['oid'],tiket_id=obj['tiket'][1],
                jumlah={obj['iid']:'1'},pelaku_id=obj['uid'])
    b=await propose_actual(pg,obj,'30.00',ticket=1)
    receipts=await asyncio.gather(accept(pg,a),accept(pg,b))
    assert all(receipts) and receipts[0]!=receipts[1]
    async with pg() as db:
        _,used=await native.sisa_asal(db,obj['oid'])
        assert used[obj['iid']]['kg']==D('50.00') and used[obj['iid']]['karung']==0
        assert await db.scalar(select(func.sum(FG.berat_total_kg)).where(FG.source_type=='retur'))==D('50.00')
        assert await db.scalar(select(func.sum(FG.jumlah_karung)).where(FG.source_type=='retur'))==0


@pytest.mark.parametrize('kg,physical',[('0',1),('-1',1),('50.01',1),('NaN',1),
    ('0.001',1),('20',2),('20',100000),('20','1.5'),('20',-1)])
async def test_invalid_actual_quantities_do_not_create_claim_or_stock(pg,original,kg,physical):
    with pytest.raises(ValueError):
        await propose_actual(pg,original,kg,physical=physical)
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(ReturRincian))==0
        assert await db.scalar(select(func.count()).select_from(CustomerReturn))==0
        assert await db.scalar(select(func.count()).select_from(FG).where(FG.source_type=='retur'))==0


async def test_partial_http_scope_owner_and_permission_are_unchanged(pg,original):
    from app.models import Jasa,Pelanggan
    from app.services import kemas_ulang
    from tests.pg.test_barang_keluar import _klien
    obj=original
    async with pg() as db:
        other=Pelanggan(nama_pelanggan='Pelanggan fixture lain');db.add(other);await db.flush()
        owner=Jasa(kode='JAS-PARTIAL-OWNER',pelanggan_id=obj['pid'])
        foreign=Jasa(kode='JAS-PARTIAL-OTHER',pelanggan_id=other.id)
        db.add_all([owner,foreign]);await db.flush()
        (await db.get(OutgoingItem,obj['iid'])).jasa_id=owner.id
        (await db.scalar(select(FG))).jasa_id=owner.id
        g2=await db.scalar(select(Warehouse).where(Warehouse.kode_fungsi=='g2'))
        operator=User(nama='Operator fixture',role='operator',status='aktif',default_warehouse_id=g2.id)
        db.add(operator);await db.commit();operator_id=operator.id
    async with await _klien(pg,operator_id,'partial-operator',mode='operator') as client:
        token=(await client.get('/api/sesi-formulir')).json()['token']
        assert (await client.post(f'/barang-keluar/{obj["oid"]}/retur',data=partial_form(obj,token))).status_code==403
    rid=await propose_actual(pg,obj);ident=await accept(pg,rid)
    async with pg() as db:
        stock=await db.scalar(select(FG).where(FG.source_type=='retur'))
        item=await db.scalar(select(CustomerReturnItem).where(CustomerReturnItem.customer_return_id==ident))
        assert stock.jasa_id==item.jasa_id==owner.id
        assert len(await kemas_ulang.pilihan(db,stock.product_sku_id,None,owner.id,obj['uid']))==1
        assert not await kemas_ulang.pilihan(db,stock.product_sku_id,None,foreign.id,obj['uid'])
        assert not await kemas_ulang.pilihan(db,stock.product_sku_id,None,None,obj['uid'])


async def test_receipt_fault_rolls_back_proposal_stock_and_audit_together(pg,original,monkeypatch):
    from unittest.mock import AsyncMock
    from app.services.retur_penerimaan import periksa_dan_terima
    obj=original
    monkeypatch.setattr(correction,'catat_asal',AsyncMock(side_effect=RuntimeError('owned fixture fault')))
    with pytest.raises(RuntimeError,match='fixture fault'):
        async with pg() as db:
            row=await native.simpan(db,pengiriman_id=obj['oid'],tiket_id=obj['tiket'][0],
                jumlah={obj['iid']:'20.00'},pelaku_id=obj['uid'],
                bentuk_item={obj['iid']:'curah'},karung_item={obj['iid']:1})
            await periksa_dan_terima(db,row.id)
            await db.commit()
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(CustomerReturn))==0
        assert await db.scalar(select(func.count()).select_from(ReturRincian))==0
        assert await db.scalar(select(func.count()).select_from(FG).where(FG.source_type=='retur'))==0
        assert await db.scalar(select(func.count()).select_from(Peristiwa))==0


async def test_received_partial_table_separates_intact_bags_from_physical_containers(pg,original):
    from bs4 import BeautifulSoup
    from tests.pg.test_barang_keluar import _klien
    obj=await receive(pg,original)
    async with await _klien(pg,obj['uid'],'partial-receipt-amounts') as client:
        response=await client.get(f'/retur/{obj["id"]}?tab_detail=barang')
        assert response.status_code==200
        text=BeautifulSoup(response.text,'html.parser').select_one('#panel-barang').get_text(' ',strip=True)
        assert 'Curah · bobot aktual' in text and '0 karung utuh' in text
        assert '1 karung fisik saat penerimaan' in text and '20,00 kg' in text


async def test_old_cached_form_cannot_convert_pending_partial_into_nominal_weight(pg,original):
    from tests.pg.test_barang_keluar import _klien
    obj=original;rid=await propose_actual(pg,obj)
    async with pg() as db:before=(await db.get(ReturRincian,rid)).muatan
    async with await _klien(pg,obj['uid'],'old-cached-partial-form') as client:
        token=(await client.get('/api/sesi-formulir')).json()['token']
        response=await client.post(f'/barang-keluar/{obj["oid"]}/retur',data=dict(
            _csrf=token,tiket_id=str(obj['tiket'][0]),pengajuan_id=str(rid),
            item_id=str(obj['iid']),jumlah='1',alasan='Formulir lama yang masih terbuka'),
            headers={'Accept':'application/json'})
        assert response.status_code==400 and 'Formulir lama' in response.json()['detail']
    async with pg() as db:
        assert (await db.get(ReturRincian,rid)).muatan==before
        assert await db.scalar(select(func.count()).select_from(CustomerReturn))==0


async def test_real_repack_conserves_twenty_then_blocks_return_cancellation(pg,original):
    from app.models import PackagingMaterial,Brand
    from app.services import kemas_ulang
    from app.penggilingan.inventory.packaging import beli_kemasan
    obj=original
    async with pg() as db:
        out=await db.get(OutgoingItem,obj['iid'])
        (await db.get(ProductSku,out.product_sku_id)).kategori='beras_b'
        user=await db.get(User,obj['uid'])
        user.default_warehouse_id=await db.scalar(select(Warehouse.id).where(Warehouse.kode_fungsi=='g2'))
        db.add_all([PackagingMaterial(kode='biasa',nama='Karung fixture20',aktif=True),
                    PackageSize(ukuran_kg=20,aktif=True),Brand(nama='polos',aktif=True)])
        await db.commit()
        await beli_kemasan(db,user=user,material_kode='biasa',ukuran=20,jumlah=2,brand_nama='polos')
    rid=await propose_actual(pg,obj);ident=await accept(pg,rid)
    async with pg() as db:
        item=await db.scalar(select(CustomerReturnItem).where(CustomerReturnItem.customer_return_id==ident))
        stock=await db.get(FG,item.finished_goods_stock_id)
        option=next(x for x in await kemas_ulang.pilihan(db,stock.product_sku_id,None,None,obj['uid']) if x['id']==stock.id)
        await kemas_ulang.simpan(db,user=await db.get(User,obj['uid']),sumber_id=stock.id,
            kunci=option['kunci'],jumlah_asal='20.00',material='biasa',ukuran=20,merk='polos',jumlah_baru=1)
    async with pg() as db:
        total=await db.scalar(select(func.sum(FG.berat_total_kg)).where(FG.source_type=='retur',FG.source_id==ident))
        assert total==D('20.00')
        assert (await db.get(OutgoingItem,obj['iid'])).berat_kg==D('50.00')
        data=await correction.data(db,ident,await db.get(User,obj['uid']))
        assert not data['boleh_batal']
        with pytest.raises(ValueError):
            await correction.rencana(db,ident,await db.get(User,obj['uid']),
                dict(data['values'],aksi='batal',alasan='Tidak boleh menghapus stok yang sudah dikemas'))
        assert (await db.get(CustomerReturn,ident)).berat_rincian_kg==D('20.00')
        _,used=await native.sisa_asal(db,obj['oid'])
        assert used[obj['iid']]['kg']==D('20.00')


@pytest.mark.parametrize('wrong',['company','room'])
async def test_partial_writer_rejects_wrong_database_company_or_room(pg,original,monkeypatch,wrong):
    import os
    from sqlalchemy.ext.asyncio import create_async_engine,async_sessionmaker
    from hmu_identitas.ruang_data import RuangData,RuangDataTidakCocok,pasang_pagar
    from tests.pg.test_ruang_perusahaan import siapkan,aktifkan,konfigurasi,B
    room=await siapkan(pg);await aktifkan(pg,room)
    bad=RuangData(room.company_id+(wrong=='company'),B if wrong=='room' else room.ruang_id,room.sesi_lama_sampai)
    konfigurasi(monkeypatch,bad)
    engine=create_async_engine(os.environ['UJI_PG_URL']);pasang_pagar(engine,wajib=True)
    try:
        with pytest.raises(RuangDataTidakCocok):
            async with async_sessionmaker(engine,expire_on_commit=False)() as db:
                await native.simpan(db,pengiriman_id=original['oid'],tiket_id=original['tiket'][0],
                    jumlah={original['iid']:'20.00'},pelaku_id=original['uid'],
                    bentuk_item={original['iid']:'curah'},karung_item={original['iid']:1})
    finally:
        await engine.dispose();konfigurasi(monkeypatch,room)
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(CustomerReturn))==0
        assert await db.scalar(select(func.count()).select_from(ReturRincian))==0


async def test_recovery_disables_new_partial_writer_without_touching_existing_mass(pg,original,monkeypatch):
    monkeypatch.setattr(native,'RETUR_AKTUAL_AKTIF',False)
    with pytest.raises(ValueError,match='sementara tidak tersedia'):
        await propose_actual(pg,original)
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(ReturRincian))==0
        assert await db.scalar(select(func.count()).select_from(CustomerReturn))==0


async def test_recovery_holds_pending_v2_then_forward_worker_receives_once(pg,original,monkeypatch):
    from app.services.retur_pekerja import sekali
    obj=original;rid=await propose_actual(pg,obj)
    monkeypatch.setattr(native,'RETUR_AKTUAL_AKTIF',False)
    with pytest.raises(ValueError,match='sementara tidak tersedia'):
        await accept(pg,rid)
    await sekali()
    async with pg() as db:
        assert (await db.get(ReturRincian,rid)).customer_return_id is None
        assert await db.scalar(select(func.count()).select_from(CustomerReturn))==0
    monkeypatch.setattr(native,'RETUR_AKTUAL_AKTIF',True)
    await sekali();await sekali()
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(CustomerReturn))==1
        assert await db.scalar(select(func.sum(FG.berat_total_kg)).where(FG.source_type=='retur'))==D('20.00')


async def test_recovery_preserves_v2_reads_and_notes_but_blocks_physical_correction(pg,original,monkeypatch):
    obj=await receive(pg,original)
    monkeypatch.setattr(native,'RETUR_AKTUAL_AKTIF',False)
    async with pg() as db:
        data=await correction.data(db,obj['id'],await db.get(User,obj['uid']))
        assert not data['boleh_batal'] and [x['name'] for x in data['fields']]==['catatan']
        with pytest.raises(ValueError,match='sementara tidak tersedia'):
            await correction.rencana(db,obj['id'],await db.get(User,obj['uid']),
                dict(aksi='batal',alasan='Tidak boleh mengubah fisik saat pemulihan',catatan=''))
        from app.services.retur_detail_timbang import baca
        view=await baca(db,obj['tiket'][0])
        assert view['muatan'][0]['satuan']=='kg' and D(view['total_rincian_kg'])==D('20.00')
    req,plan=await req_plan(pg,obj,note='Penjelasan fixture saat pemulihan')
    await save(pg,obj,req,plan,'recovery-note-0000000000000000')
    async with pg() as db:
        assert (await db.get(FG,obj['stock'])).berat_total_kg==D('20.00')
        assert (await db.get(OutgoingItem,obj['iid'])).berat_kg==D('50.00')


async def test_recovery_keeps_legacy_intact_returns_enabled(pg,original,monkeypatch):
    obj=original;await selesai(pg,obj,50)
    monkeypatch.setattr(native,'RETUR_AKTUAL_AKTIF',False)
    async with pg() as db:
        row=await native.simpan(db,pengiriman_id=obj['oid'],tiket_id=obj['tiket'][0],
            jumlah={obj['iid']:'1'},pelaku_id=obj['uid'])
        await db.commit();rid=row.id
    assert await accept(pg,rid)
    async with pg() as db:
        stock=await db.scalar(select(FG).where(FG.source_type=='retur'))
        assert stock.berat_total_kg==D('50.00') and stock.jumlah_karung==1 and not stock.curah_kemas_ulang


async def test_origin_balance_and_next_form_show_actual_partial_capacity(pg,original):
    from bs4 import BeautifulSoup
    from app.models import OutgoingRecord
    from app.web.riwayat_kiriman import baca
    from tests.pg.test_barang_keluar import _klien
    obj=original;rid=await propose_actual(pg,obj);assert await accept(pg,rid)
    async with pg() as db:
        view=await baca(db,await db.get(OutgoingRecord,obj['oid']),boleh_retur=True)
        balance=view['pelanggan'][0]['barang'][0]['saldo']
        assert balance['satuan']=='kg' and balance['diterima']==D('20.00') and balance['sisa']==D('30.00')
    async with await _klien(pg,obj['uid'],'partial-source-remaining') as client:
        response=await client.get(f'/barang-keluar/{obj["oid"]}/retur')
        assert response.status_code==200
        form=BeautifulSoup(response.text,'html.parser')
        assert D(form.select_one('[name="jumlah"]')['max'])==0
        assert D(form.select_one(f'[name="berat_aktual_{obj["iid"]}"]')['max'])==D('30.00')
