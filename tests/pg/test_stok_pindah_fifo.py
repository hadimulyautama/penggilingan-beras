"""Independent arithmetic for direct stock FIFO: bags, loose, provenance, retry."""
from decimal import Decimal as D
from uuid import uuid4
from datetime import timedelta
import pytest
from sqlalchemy import select,func
from app.models import (User,FinishedGoodsStock,ByproductStock,PolishingProcess,PolishingOutputLog,
                        Pelanggan,Jasa,Peristiwa,OutgoingItem,OutgoingRecord)
from app.database import now_local
from app.services import stok_pindah_fifo as s,kepemilikan as native,stok_fifo_baca as read
from tests.pg.test_kepemilikan_koreksi import world
from tests.pg.test_kemasan_hasil_samping_silo import setup,sosoh
pytestmark=pytest.mark.asyncio

async def request(db,u,selection,dest,n):
    ctx=await s.konteks(db,user=u,selection=selection)
    return dict(destination=dest,quantity=D(str(n)),bulk=0,bulk_key='',note='Kesepakatan sintetis',
                key=uuid4().hex,baseline=ctx['baseline'])

async def save(pg,uid,selection,dest,n):
    async with pg() as db:
        u=await db.get(User,uid);body=await request(db,u,selection,dest,n)
        checked=await s.periksa(db,user=u,selection=selection,req=body);await db.rollback()
    body.update(review=checked['review'],confirm=True)
    async with pg() as db:
        result=await s.simpan(db,user=await db.get(User,uid),selection=selection,req=body);await db.commit()
    return result,body,checked

async def customer(db):
    p=Pelanggan(nama_pelanggan='Pelanggan FIFO sintetis');db.add(p);await db.flush()
    j=Jasa(kode='JAS-FIFO-QA',pelanggan_id=p.id,status='berjalan');db.add(j);await db.flush();return j.id

@pytest.mark.parametrize('direction',['pabrik','pelanggan','antar_pelanggan'])
async def test_kemasan_utuh_tiga_arah_fifo_retry_tanpa_ubah_fisik(pg,world,direction):
    w=world
    async with pg() as db:
        u=await db.get(User,w['user']);origin=None if direction=='pelanggan' else w['owners'][0]
        dest=None if direction=='pabrik' else w['owners'][2]
        if direction=='pelanggan':
            for old in (await db.scalars(select(FinishedGoodsStock).where(FinishedGoodsStock.jasa_id.is_(None)))).all():
                old.jumlah_karung=0;old.berat_total_kg=0
        row=await db.get(FinishedGoodsStock,w['source']);row.jasa_id=origin;row.jumlah_karung=20;row.berat_total_kg=998
        row.waktu=now_local()-timedelta(days=1)
        extra=FinishedGoodsStock(product_sku_id=w['sku'],source_type='retur',jumlah_karung=20,berat_total_kg=1002,
            warehouse_id=w['wh'],waktu=now_local(),input_by=u.id,jasa_id=origin,kemasan_mengurangi_stok=False)
        db.add(extra);await db.commit()
        selection=s.token(u,'beras_putih',origin,sku=w['sku'],form='kemasan',wid=w['wh'])
        total=await native.physical(db,'barang',{'sku':w['sku'],'std':None})
    result,body,checked=await save(pg,w['user'],selection,'pabrik' if dest is None else 'jasa:'+str(dest),30)
    assert D(checked['plan']['parts'][0]['kg'])==1499
    async with pg() as db:
        assert await native.physical(db,'barang',{'sku':w['sku'],'std':None})==total
        event=await db.get(Peristiwa,result['events'][0]);assert [x['source_id'] for x in event.muatan['lines']]==[w['source'],extra.id]
        assert event.muatan['customer']==dest
        retry=await s.simpan(db,user=await db.get(User,w['user']),selection=selection,req=body);await db.commit()
        assert retry['retry'] and await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis==s.OP))==1

@pytest.mark.parametrize('kind',['broken','menir','reject'])
@pytest.mark.parametrize('form,n,kg',[('kemasan',10,499),('otomatis',2,100),('curah','50.25','50.25')])
async def test_hasil_samping_satuan_dan_bobot_aktual_tetap(pg,sosoh,kind,form,n,kg):
    f=await setup(pg,sosoh,kind)
    async with pg() as db:
        u=await db.get(User,sosoh['user']);dest=await customer(db);await db.commit()
        selection=s.token(u,kind,None,form=form,sku=f['sku'] if form=='kemasan' else None,size=50 if form=='otomatis' else None,wid=f['wid'])
    result,body,checked=await save(pg,sosoh['user'],selection,'jasa:'+str(dest),n)
    assert D(checked['plan']['parts'][0]['kg'])==D(str(kg))
    async with pg() as db:
        sums=(await db.execute(select(func.sum(FinishedGoodsStock.jumlah_karung),func.sum(FinishedGoodsStock.berat_total_kg)))).one()
        assert sums==(20,998)
        before=await s.stock_totals(db,await db.get(User,sosoh['user']),s.unpack(await db.get(User,sosoh['user']),selection),[None,dest])
        assert before==[1200-D(str(kg)),D(str(kg))]
        retry=await s.simpan(db,user=await db.get(User,sosoh['user']),selection=selection,req=body);await db.commit();assert retry['retry']

async def test_curah_proses_terikat_dengan_sisa_keluar_tidak_dihitung_ganda(pg,sosoh):
    f=await setup(pg,sosoh,'menir')
    async with pg() as db:
        u=await db.get(User,sosoh['user']);dest=await customer(db);now=now_local()
        out=OutgoingRecord(kode='OUT-FIFO-BEFORE',tanggal=now.date(),waktu=now,input_by=u.id,status='selesai',warehouse_id=f['wid'])
        db.add(out);await db.flush();db.add(OutgoingItem(outgoing_record_id=out.id,item_type='byproduct_curah',jenis_byproduct='menir',berat_kg=150));await db.commit()
        selection=s.token(u,'menir',None,wid=f['wid'])
    result,body,checked=await save(pg,sosoh['user'],selection,'jasa:'+str(dest),50)
    assert D(checked['plan']['parts'][0]['available'])==52
    async with pg() as db:
        total=await read.summary(db,read.bulk(db,await db.get(User,sosoh['user']),'menir',[None],wid=f['wid']))
        assert total['quantity']==2

async def test_karung_pecahan_dan_saldo_berubah_tetap_tanpa_write(pg,world):
    w=world
    async with pg() as db:
        u=await db.get(User,w['user']);sel=s.token(u,'beras_putih',w['owners'][0],form='kemasan',sku=w['sku'],wid=w['wh'])
        body=await request(db,u,sel,'pabrik','0.5')
        with pytest.raises(native.InventoryError,match='bulat'):await s.periksa(db,user=u,selection=sel,req=body)
        body=await request(db,u,sel,'pabrik',10);proof=await s.periksa(db,user=u,selection=sel,req=body);await db.rollback()
        a=await db.get(FinishedGoodsStock,w['source']);a.jumlah_karung=99;await db.commit()
        body.update(review=proof['review'],confirm=True)
        with pytest.raises(native.InventoryError,match='berubah'):await s.simpan(db,user=await db.get(User,w['user']),selection=sel,req=body)
        await db.rollback();assert not await db.scalar(select(func.count()).select_from(Peristiwa))

async def test_beras_curah_kg_tanpa_mengarang_karung(pg,sosoh):
    async with pg() as db:
        u=await db.get(User,sosoh['user']);dest=await customer(db);await db.commit()
        selection=s.token(u,'medium',None,wid=u.default_warehouse_id)
    result,_,checked=await save(pg,sosoh['user'],selection,'jasa:'+str(dest),'1000.25')
    assert checked['plan']['parts'][0]['unit']=='kg'
    async with pg() as db:
        row=await db.get(Peristiwa,result['events'][0])
        assert row.muatan['kind']=='curah_barang' and D(row.muatan['kg'])==D('1000.25')
        assert await db.scalar(select(func.sum(FinishedGoodsStock.jumlah_karung)))==0

@pytest.mark.parametrize('kind',['broken','menir','reject'])
async def test_unbooked_sudah_keluar_sisa_dipindahkan_tanpa_ulang_pengeluaran(pg,sosoh,kind):
    async with pg() as db:
        u=await db.get(User,sosoh['user']);dest=await customer(db);now=now_local()
        db.add(PolishingOutputLog(polishing_process_id=sosoh['proc_id'],jenis=kind,berat_kg=110,waktu_update=now,input_by=u.id))
        out=OutgoingRecord(kode='OUT-UNBOOKED-'+kind,tanggal=now.date(),waktu=now,input_by=u.id,status='selesai',warehouse_id=u.default_warehouse_id)
        db.add(out);await db.flush();db.add(OutgoingItem(outgoing_record_id=out.id,item_type='byproduct_curah',jenis_byproduct=kind,berat_kg=100))
        await db.commit();selection=s.token(u,kind,None,wid=u.default_warehouse_id)
    result,body,checked=await save(pg,sosoh['user'],selection,'jasa:'+str(dest),10)
    assert D(checked['plan']['parts'][0]['available'])==10
    async with pg() as db:
        assert await db.scalar(select(func.sum(ByproductStock.berat_kg)))==110
        assert await db.scalar(select(func.sum(OutgoingItem.berat_kg)))==100
        assert (await db.get(Peristiwa,result['events'][0])).muatan['kind']=='curah'

async def test_kemasan_kosong_tetap_dan_status_bisa_dibaca_setelah_replay(pg,sosoh):
    from tests.pg.test_barang_keluar import _klien
    from tests.pg.formulir import cap_formulir
    from app.penggilingan.inventory.packaging import hitung_stok_kemasan
    f=await setup(pg,sosoh,'menir')
    async with pg() as db:
        u=await db.get(User,sosoh['user']);dest=await customer(db);await db.commit()
        selection=s.token(u,'menir',None,form='kemasan',sku=f['sku'],wid=f['wid'])
        before=await hitung_stok_kemasan(db,f['material'],f['size'],warehouse_id=f['wid'])
    async with await _klien(pg,sosoh['user'],'fifo-status-api',mode='admin') as c:
        endpoint='/api/stok-pindah/'+selection
        ctx=(await c.get(endpoint)).json()
        body=dict(destination='jasa:'+str(dest),quantity='10',baseline=ctx['baseline'],key=uuid4().hex,note='Uji retry biasa')
        checked=await c.post(endpoint+'/periksa',json=body,headers={'X-CSRF-Token':cap_formulir(c)});assert checked.status_code==200,checked.text
        body.update(review=checked.json()['review'],confirm=True)
        first=await c.post(endpoint+'/simpan',json=body,headers={'X-CSRF-Token':cap_formulir(c)});assert first.status_code==200,first.text
        status=await c.get(endpoint+'/status/'+body['key']);assert status.status_code==200 and status.json()['recorded']
        again=await c.post(endpoint+'/simpan',json=body,headers={'X-CSRF-Token':cap_formulir(c)});assert again.status_code==200 and again.json()['retry']
        assert first.json()['events']==again.json()['events']==status.json()['events']
    async with pg() as db:
        assert await hitung_stok_kemasan(db,f['material'],f['size'],warehouse_id=f['wid'])==before

async def test_dua_pemindahan_memperebutkan_karung_tidak_minus(pg,world):
    import asyncio
    w=world
    async with pg() as db:
        u=await db.get(User,w['user']);sel=s.token(u,'beras_putih',w['owners'][0],form='kemasan',sku=w['sku'],wid=w['wh'])
        requests=[]
        for _ in range(2):
            body=await request(db,u,sel,'pabrik',60);checked=await s.periksa(db,user=u,selection=sel,req=body)
            body.update(review=checked['review'],confirm=True);requests.append(body)
    async def commit(body):
        async with pg() as db:
            try:
                await s.simpan(db,user=await db.get(User,w['user']),selection=sel,req=body);await db.commit();return 'saved'
            except native.InventoryError:
                await db.rollback();return 'changed'
    assert sorted(await asyncio.gather(*(commit(r) for r in requests)))==['changed','saved']
    async with pg() as db:
        assert (await db.get(FinishedGoodsStock,w['source'])).jumlah_karung==40
        assert await db.scalar(select(func.sum(FinishedGoodsStock.jumlah_karung)))==200

async def test_sisa_curah_melewati_ukuran_otomatis_di_tujuan_tetap_jelas(pg,sosoh):
    f=await setup(pg,sosoh,'menir')
    async with pg() as db:
        u=await db.get(User,sosoh['user']);dest=await customer(db);now=now_local()
        db.add(ByproductStock(jenis_produk='menir',source_type='retur',berat_kg=D('49.80'),jasa_id=dest,
            warehouse_id=f['wid'],tanggal=now.date(),waktu=now,input_by=u.id));await db.commit()
        auto=s.token(u,'menir',None,form='otomatis',size=50,wid=f['wid'])
        ctx=await s.konteks(db,user=u,selection=auto)
        assert D(ctx['parts'][0]['available'])==4 and D(ctx['parts'][0]['available_weight'])==200
        sel=s.token(u,'menir',None,form='curah',size=50,wid=f['wid'])
    result,_,checked=await save(pg,sosoh['user'],sel,'jasa:'+str(dest),'0.55')
    p=checked['plan']['parts'][0]
    assert D(p['available'])==2 and p['destination_pool'] and D(p['destination_before']['kg'])==D('49.80')
    async with pg() as db:
        u=await db.get(User,sosoh['user'])
        target=s.token(u,'menir',dest,form='curah',size=50,wid=f['wid'])
        assert D((await s.konteks(db,user=u,selection=target))['parts'][0]['available'])==D('0.35')

async def test_gudang_pada_detail_membatasi_fifo_dan_tidak_memindah_lokasi_lain(pg,world):
    from app.models import Warehouse
    from tests.pg.test_barang_keluar import _klien
    from bs4 import BeautifulSoup
    w=world
    async with pg() as db:
        u=await db.get(User,w['user']);u.role='superadmin'
        another=Warehouse(nama_gudang='Gudang tambahan FIFO',aktif=True);db.add(another);await db.flush()
        db.add(FinishedGoodsStock(product_sku_id=w['sku'],source_type='retur',jumlah_karung=7,berat_total_kg=350,
            warehouse_id=another.id,waktu=now_local()-timedelta(days=2),input_by=u.id,kemasan_mengurangi_stok=False))
        await db.commit();other_id=another.id
    async with await _klien(pg,w['user'],'fifo-location',mode='admin') as c:
        page=await c.get('/stok-produk/detail?jenis=beras_putih&gudang=g2');assert page.status_code==200,page.text
        link=BeautifulSoup(page.text,'html.parser').select_one('[data-pindah-kepemilikan]')['href']
        selection=link.split('/stok/pindah/')[1].split('?')[0]
        ctx=(await c.get('/api/stok-pindah/'+selection)).json()
        assert D(ctx['parts'][0]['available'])==20
        async with pg() as db:
            u=await db.get(User,w['user']);assert s.unpack(u,selection)['wid']==w['wh']
    result,_,_=await save(pg,w['user'],selection,'jasa:'+str(w['owners'][0]),20)
    async with pg() as db:
        assert await db.scalar(select(func.sum(FinishedGoodsStock.jumlah_karung)).where(FinishedGoodsStock.warehouse_id==other_id))==7
