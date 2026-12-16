"""Synthetic incident: full ownership move, old detail Back, no replay."""
from decimal import Decimal as D
from uuid import uuid4
import pytest
from sqlalchemy import select,func
from fastapi.encoders import jsonable_encoder
from app.models import User,FinishedGoodsStock,ByproductStock,Peristiwa
from app.services import stok_pindah_fifo as fifo,kepemilikan as native
from tests.pg.test_kepemilikan_koreksi import world
from tests.pg.test_stok_pindah_fifo import request as payload
from tests.pg.test_barang_keluar import _klien
from tests.pg.formulir import cap_formulir
from app.web import csrf
pytestmark=pytest.mark.asyncio

@pytest.mark.parametrize('amount,empty_owner',[(40,False),(100,False),(100,True)],ids=['partial','full-category','full-owner'])
async def test_simpan_status_retry_dan_kembali_tanpa_json(pg,world,amount,empty_owner):
    w=world;identity={'sku':w['sku'],'std':None}
    if empty_owner:
        async with pg() as db:
            for row in await db.scalars(select(ByproductStock).where(ByproductStock.jasa_id.in_(w['owners'][:2]))):row.berat_kg=0
            await db.commit()
    url=f"/stok-produk-jasa/detail?jenis=beras_putih&pelanggan_id={w['customers'][0]}&gudang=g2"
    async with pg() as db:
        user=await db.get(User,w['user']);selection=fifo.token(user,'beras_putih',w['owners'][0],form='kemasan',sku=w['sku'],wid=w['wh'])
        body=await payload(db,user,selection,'pabrik',amount)
        physical=await native.physical(db,'barang',identity)
    async with await _klien(pg,w['user'],'incident-full-move') as c:
        first=await c.get(url);assert first.status_code==200,first.text[:200]
        headers={csrf.NAMA_HEADER:cap_formulir(c)}
        checked=await c.post('/api/stok-pindah/'+selection+'/periksa',json=jsonable_encoder(body),headers=headers)
        assert checked.status_code==200,checked.text
        body.update(review=checked.json()['review'],confirm=True)
        saved=await c.post('/api/stok-pindah/'+selection+'/simpan',json=jsonable_encoder(body),headers=headers)
        assert saved.status_code==200,saved.text
        result=saved.json();assert result['recorded'] and not result['retry']
        assert 'dipindahkan secara FIFO' in result['message']
        async with pg() as db:
            assert (await native.balance(db,'barang',identity,w['owners'][0]))['karung']==100-amount
            assert (await native.balance(db,'barang',identity,None))['karung']==20+amount
            assert await native.physical(db,'barang',identity)==physical
            event=await db.get(Peristiwa,result['events'][0]);line=event.muatan['lines'][0]
            source=await db.get(FinishedGoodsStock,line['source_id']);target=await db.get(FinishedGoodsStock,line['target_id'])
            assert line['source_owner']==w['owners'][0] and line['source_before']['jasa_id']==w['owners'][0]
            assert D(line['quantity'])==amount and D(line['kg'])==amount*50
            assert target.jasa_id is None and target.jumlah_karung==amount
            if amount==100:
                assert source.id==target.id and D(target.berat_total_kg)==5000
            else:
                assert source.id!=target.id and source.jasa_id==w['owners'][0]
                assert source.jumlah_karung==100-amount
                assert D(source.berat_total_kg)+D(target.berat_total_kg)==5000
            assert source.warehouse_id==target.warehouse_id==w['wh']
        status=await c.get('/api/stok-pindah/'+selection+'/status/'+body['key'])
        assert status.status_code==200 and status.json()['recorded'] and status.json()['events']==result['events']
        retry=await c.post('/api/stok-pindah/'+selection+'/simpan',json=jsonable_encoder(body),headers=headers)
        assert retry.status_code==200 and retry.json()['retry'] and retry.json()['events']==result['events']
        async with pg() as db:
            assert await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis==fifo.OP))==1
            assert (await native.balance(db,'barang',identity,None))['karung']==20+amount
        back=await c.get(url,follow_redirects=False)
        assert back.status_code==(303 if amount==100 else 200),back.text
        if amount==100:
            assert back.headers['location'].startswith('/stok?')
            assert back.headers['cache-control']=='no-store'
            final=await c.get(back.headers['location']);assert final.status_code==200
            assert final.headers['content-type'].startswith('text/html')
            assert 'Kategori stok produk ini tidak ditemukan' not in final.text
        final=await c.get('/stok-produk/detail?jenis=beras_putih&gudang=g2')
        assert final.status_code==200

async def test_detail_kembali_tetap_memeriksa_gudang_dan_pelanggan(pg,world):
    w=world
    async with await _klien(pg,w['user'],'incident-unknown-customer') as c:
        assert (await c.get('/stok-produk-jasa/detail?jenis=beras_putih&pelanggan_id=2147483647')).status_code==404
    async with pg() as db:
        user=User(nama='Operator sintetis tanpa gudang',role='operator',status='aktif',default_warehouse_id=None)
        db.add(user);await db.flush();uid=user.id;await db.commit()
    async with await _klien(pg,uid,'incident-no-warehouse',mode='operator') as c:
        assert (await c.get('/stok-produk/detail?jenis=beras_putih')).status_code==403


@pytest.mark.parametrize('back,expected',[
    ('/stok?tab=produk&pemilik=jasa&gudang=g2','/stok?tab=produk&pemilik=jasa&gudang=g2'),
    ('https://evil.invalid/stok?tab=produk','/stok?tab=produk&pemilik=semua'),
])
async def test_kategori_kosong_kembali_hanya_ke_stok_aman(pg,world,back,expected):
    from urllib.parse import urlencode
    async with await _klien(pg,world['user'],'incident-safe-back') as c:
        response=await c.get('/stok-produk/detail?'+urlencode({'jenis':'kategori_yang_tidak_tersedia','kembali_stok':back}),follow_redirects=False)
        assert response.status_code==303
        assert response.headers['location']==expected
        final=await c.get(response.headers['location']);assert final.status_code==200
        assert final.headers['content-type'].startswith('text/html')
