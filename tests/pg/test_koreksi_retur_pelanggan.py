"""Native received-return correction across all five existing source types."""
import asyncio
from decimal import Decimal as D
from unittest.mock import AsyncMock
from bs4 import BeautifulSoup
import pytest
from sqlalchemy import select,func,text
from app.database import now_local
from app.models import (User,OutgoingItem,CustomerReturn,CustomerReturnItem,FinishedGoodsStock as FG,
    ByproductStock as BP,PkGudang2Intake as PK,Peristiwa,PackagingMaterial,PackageSize,KemasanTara,
    Warehouse,Silo,MillingProcess,MillingProcessVerification,Supplier,PurchaseBatch,SiloStorage,GabahKeringLot)
from app.services import koreksi_retur_pelanggan as s,peristiwa
from app.services.koreksi_pengiriman import cap
from tests.pg.test_retur_pengajuan import asal,selesai,simpan as propose,terima
from tests.pg.test_halaman_bertahap import _sidik
from tests.pg.test_barang_keluar import _klien
from tests.pg.test_koreksi_sesi_aman import cap as csrf_cap

pytestmark=pytest.mark.asyncio


@pytest.fixture(params=['finished_goods','byproduct_curah','pk_g2','pk_langsung','gabah_langsung'])
async def received(pg,asal,request):
    kind=request.param
    async with pg() as db:
        item=await db.get(OutgoingItem,asal['iid']);item.item_type=kind
        now=now_local();g1=await db.scalar(select(Warehouse).where(Warehouse.kode_fungsi=='g1'))
        g2=await db.scalar(select(Warehouse).where(Warehouse.kode_fungsi=='g2'))
        material_id=None
        if kind=='finished_goods':
            # Physical original shipment was covered before these 250 kg
            # returned; otherwise the fixture would start with a deficit.
            db.add(FG(product_sku_id=item.product_sku_id,source_type='polishing',source_id=None,
                jumlah_karung=20,berat_total_kg=500,waktu=now,input_by=asal['uid'],warehouse_id=g2.id,
                kemasan_mengurangi_stok=False))
        else:
            item.product_sku_id=None
            if kind=='byproduct_curah':
                item.jenis_byproduct='bekatul';item.jumlah_karung=None
                db.add(BP(jenis_produk='bekatul',source_type='polishing',source_id=None,
                    berat_kg=1000,tanggal=now.date(),waktu=now,input_by=asal['uid'],warehouse_id=g2.id))
            else:
                item.jumlah_karung=10
                bahan=PackagingMaterial(kode='biasa' if kind=='gabah_langsung' else 'karung_pk',nama='Kemasan fixture',aktif=True)
                ukuran=PackageSize(ukuran_kg=50,aktif=True)
                db.add_all([bahan,ukuran]);await db.flush();material_id=bahan.id
                db.add(KemasanTara(packaging_material_id=bahan.id,package_size_id=ukuran.id,tara_per_karung_kg=D('.07')))
                if kind=='pk_g2':
                    db.add(PK(sumber_tipe='beli_luar',tujuan='ditumpuk',berat_kg=1000,
                        tanggal_masuk=now.date(),waktu_masuk=now,input_by=asal['uid'],warehouse_id=g2.id))
                else:
                    silo=Silo(nama_silo='Silo fixture retur',warehouse_id=g1.id,status='kosong');db.add(silo);await db.flush()
                    if kind=='pk_langsung':
                        proc=MillingProcess(kode_proses='LOT-RETUR-KOREKSI',silo_id=silo.id,waktu_mulai=now,created_by=asal['uid'],status='selesai')
                        db.add(proc);await db.flush();item.milling_process_id=proc.id
                        db.add(MillingProcessVerification(milling_process_id=proc.id,berat_output_final_kg=1000))
                    else:
                        supplier=Supplier(nama_supplier='Supplier fixture');db.add(supplier);await db.flush()
                        batch=PurchaseBatch(kode_batch='GB-RETUR-KOREKSI',supplier_id=supplier.id,berat_total_kg=1000,
                            kondisi_gabah='kering',tanggal_pembelian=now.date(),waktu_pembelian=now,input_by=asal['uid'])
                        db.add(batch);await db.flush()
                        storage=SiloStorage(silo_id=silo.id,purchase_batch_id=batch.id,tipe_masuk='langsung_kering',tanggal_masuk=now,input_by=asal['uid'])
                        db.add(storage);await db.flush()
                        lot=GabahKeringLot(kode_lot='GKR-RETUR-KOREKSI',silo_storage_id=storage.id,berat_timbang_kg=1000,
                            tanggal=now.date(),waktu_timbang=now,input_by=asal['uid'])
                        db.add(lot);await db.flush();item.gabah_kering_lot_id=lot.id
        await db.commit()
    await selesai(pg,asal,250 if kind=='finished_goods' else 100)
    options={} if kind in ('finished_goods','byproduct_curah') else dict(karung_item={asal['iid']:2},kemasan_item={asal['iid']:material_id})
    proposal=await propose(pg,asal,10 if kind=='finished_goods' else 100,**options)
    receipt=await terima(pg,proposal.id)
    assert receipt is not None
    async with pg() as db:
        item=await db.scalar(select(CustomerReturnItem).where(CustomerReturnItem.customer_return_id==receipt.id))
    return dict(asal,id=receipt.id,rid=proposal.id,item=item.id,kind=kind)


async def req_plan(pg,obj,*,number=None,action='ubah',note='Catatan fixture diperbaiki'):
    async with pg() as db:
        data=await s.data(db,obj['id'],await db.get(User,obj['uid']))
        req=dict(aksi=action,alasan='Koreksi fixture terisolasi',**data['values'])
        if number is not None:req['jumlah_'+str(obj['item'])]=str(number)
        req['catatan']=note
        plan=await s.rencana(db,obj['id'],await db.get(User,obj['uid']),req)
        return req,plan


async def save(pg,obj,req,plan,key):
    async with pg() as db:
        event=await s.simpan(db,obj['id'],await db.get(User,obj['uid']),req,dasar=cap(plan),kunci=key)
        await db.commit();return event.id


async def update_fixture_ticket(pg,obj,kg):
    # Authoritative TF fixture; application correction only reads this data.
    async with pg() as db:
        # Explicit numeric binding: the integer literal in 9000-:kg would
        # otherwise infer an int4 parameter and truncate a Decimal fixture.
        await db.execute(text('UPDATE timbangan_transaksi SET timbang2_kg=9000-CAST(:kg AS NUMERIC),berat_barang_kg=CAST(:kg AS NUMERIC) WHERE id=:id'),{'kg':D(kg),'id':obj['tiket'][0]})
        actual=await db.scalar(text('SELECT berat_barang_kg FROM timbangan_transaksi WHERE id=:id'),{'id':obj['tiket'][0]})
        assert D(actual)==D(kg)
        await db.execute(text("INSERT INTO timbangan_audit (aksi,entitas,entitas_id,akun_nama,ringkasan) VALUES ('KOREKSI','transaksi','RTP-UJI-A','Petugas fixture','Koreksi fixture timbang')"))
        await db.commit()


async def test_semua_jenis_dua_koreksi_batal_replay_dan_rebuild(pg,received):
    obj=received
    async with pg() as db:
        origin=await db.scalar(select(Peristiwa).where(Peristiwa.jenis==s.ASAL));initial=dict(origin.muatan)
        original_out=dict((await db.execute(select(OutgoingItem).where(OutgoingItem.id==obj['iid']))).scalar_one().__dict__)
    numbers=('9','8') if obj['kind']=='finished_goods' else ('90.25','80.01')
    for i,n in enumerate(numbers):
        kg=str(D(n)*25) if obj['kind']=='finished_goods' else n
        await update_fixture_ticket(pg,obj,kg)
        req,plan=await req_plan(pg,obj,number=n)
        eid=await save(pg,obj,req,plan,f'retur-edit-{i:020d}')
        assert await save(pg,obj,req,plan,f'retur-edit-{i:020d}')==eid
        async with pg() as db:
            receipt=await db.get(CustomerReturn,obj['id']);item=await db.get(CustomerReturnItem,obj['item'])
            assert D(receipt.berat_rincian_kg)==D(kg)==D(item.berat_total_kg)
            assert (await db.get(Peristiwa,origin.id)).muatan==initial
    req,plan=await req_plan(pg,obj,number='0',action='batal')
    eid=await save(pg,obj,req,plan,'retur-cancel-0000000000000000')
    assert await save(pg,obj,req,plan,'retur-cancel-0000000000000000')==eid
    async with pg() as db:
        item=await db.get(CustomerReturnItem,obj['item']);receipt=await db.get(CustomerReturn,obj['id'])
        assert item.berat_total_kg==0 and item.jumlah_karung==0 and receipt.berat_rincian_kg==0
        assert (await db.get(OutgoingItem,obj['iid'])).berat_kg==original_out['berat_kg']
        from app.services.retur_penerimaan import periksa_dan_terima
        assert (await periksa_dan_terima(db,obj['rid'])).id==obj['id']
        await db.commit()
        assert await db.scalar(select(func.count()).select_from(CustomerReturn))==1
        if obj['kind']=='pk_g2':
            from app.models import ProyeksiPkMasukG2
            projection=await db.scalar(select(ProyeksiPkMasukG2));before=dict(peristiwa=projection.peristiwa_id,status=projection.status,berat=projection.berat_kg)
            await peristiwa.bangun_ulang(db)
            projection=await db.scalar(select(ProyeksiPkMasukG2).where(ProyeksiPkMasukG2.peristiwa_id==before['peristiwa']))
            assert dict(peristiwa=projection.peristiwa_id,status=projection.status,berat=projection.berat_kg)==before


async def test_tiket_tidak_cocok_ditolak_tanpa_tulis(pg,received):
    obj=received;before=await _sidik(pg)
    with pytest.raises(ValueError,match='belum cocok'):
        await req_plan(pg,obj,number='9' if obj['kind']=='finished_goods' else '90')
    assert await _sidik(pg)==before


async def test_catatan_saja_tidak_menulis_stok_dan_atomic_fault(pg,received,monkeypatch):
    obj=received;req,plan=await req_plan(pg,obj)
    before=await _sidik(pg)
    from app.services import koreksi_persediaan_dasar as common
    monkeypatch.setattr(common,'log_activity',AsyncMock(side_effect=RuntimeError('fixture rollback')))
    with pytest.raises(RuntimeError):await save(pg,obj,req,plan,'retur-fault-00000000000000000')
    assert await _sidik(pg)==before


async def test_http_csrf_preview_receipt_replay(pg,received):
    obj=received;url=f'/koreksi-persediaan/retur-pelanggan/{obj["id"]}'
    async with await _klien(pg,obj['uid'],'retur-koreksi-http') as client:
        response=await client.get(url);assert response.status_code==200
        doc=BeautifulSoup(response.text,'html.parser')
        form={i['name']:i.get('value','') for i in doc.select('form[action$="/periksa"] input[name]')}
        form.update(aksi='batal',alasan='Pembatalan fixture melalui form native',catatan='Retur fixture dibatalkan')
        form['jumlah_'+str(obj['item'])]='0';form['_csrf']=csrf_cap(client)
        before=await _sidik(pg)
        assert (await client.post(url+'/periksa',data={k:v for k,v in form.items() if k!='_csrf'})).status_code==403
        preview=await client.post(url+'/periksa',data=form);assert preview.status_code==200,[x.get_text() for x in BeautifulSoup(preview.text,'html.parser').select('[role=alert]')]
        assert await _sidik(pg)==before
        form.update(dasar=BeautifulSoup(preview.text,'html.parser').select_one('[name=dasar]')['value'],konfirmasi='ya')
        saved=await client.post(url+'/simpan',data=form,follow_redirects=False);assert saved.status_code==303,saved.text[:200]
        assert (await client.get(saved.headers['location'])).status_code==200
        snapshot=await _sidik(pg)
        assert (await client.post(url+'/simpan',data=form,follow_redirects=False)).status_code==303
        assert await _sidik(pg)==snapshot
