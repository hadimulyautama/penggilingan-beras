"""Native quantity corrections, invariant balances, replay and fail-closed dependencies."""
import asyncio
from decimal import Decimal as D
from unittest.mock import AsyncMock
import pytest
from bs4 import BeautifulSoup
from sqlalchemy import select, func
from app.models import User, ProductSku, PackagingPurchase, FinishedGoodsStock as FG, KemasUlang, Peristiwa
from app.services import koreksi_pembelian_karung as p, koreksi_kemas_ulang as k
from app.services.koreksi_pengiriman import cap
from app.penggilingan.inventory.packaging import beli_kemasan, hitung_stok_kemasan
from tests.pg.test_stok_produk import sosoh
from tests.pg.test_stok_produk_jasa import sosoh_jasa
from tests.pg.test_kemas_ulang import awal
from tests.pg.test_halaman_bertahap import _sidik
from tests.pg.test_riwayat_giling import _klien
from tests.pg.test_koreksi_sesi_aman import cap as csrf_cap

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def purchase(pg, sosoh):
    async with pg() as db:
        user = await db.get(User, sosoh['user'])
        user.role = 'admin'
        result = await beli_kemasan(db, user=user, material_kode='biasa', ukuran=25, jumlah=100, brand_nama='polos')
        return dict(id=result.purchase.id, uid=user.id, kind='pembelian-karung')


async def make_repack(pg, sosoh_jasa, jasa=False):
    from app.services import kemas_ulang
    req, sku, std = await awal(pg, sosoh_jasa, jasa)
    async with pg() as db:
        user = await db.get(User,sosoh_jasa['user']); user.role='admin'; await db.commit()
        row = await kemas_ulang.simpan(db,user=user,**req)
        return dict(id=row.id, uid=user.id, source=row.sumber_id, kind='kemas-ulang', owner=row.jasa_id)


@pytest.fixture
async def repack(pg, sosoh_jasa):
    return await make_repack(pg, sosoh_jasa)


@pytest.fixture(params=['purchase','repack'])
def correction_case(request):
    name=request.param
    return (p if name=='purchase' else k, request.getfixturevalue(name), '80' if name=='purchase' else '1')


async def plan(pg, svc, obj, number='80', action='ubah'):
    req = dict(aksi=action, jumlah=number, alasan='Membetulkan input fixture terisolasi')
    async with pg() as db:
        r = await svc.rencana(db, obj['id'], await db.get(User,obj['uid']), req)
        return req,r


async def save(pg, svc, obj, req, r, key):
    async with pg() as db:
        event = await svc.simpan(db,obj['id'],await db.get(User,obj['uid']),req,dasar=cap(r),kunci=key)
        await db.commit(); return event.id


async def test_purchase_dua_koreksi_batal_replay(pg,purchase):
    obj=purchase
    for i,n in enumerate(('80','120','0')):
        req,r=await plan(pg,p,obj,n,'batal' if n=='0' else 'ubah')
        eid=await save(pg,p,obj,req,r,f'purchase-{i:020d}')
        assert await save(pg,p,obj,req,r,f'purchase-{i:020d}')==eid
        async with pg() as db:
            row=await db.get(PackagingPurchase,obj['id'])
            assert row.jumlah_lembar==int(n)
    with pytest.raises(ValueError,match='sudah dibatalkan'):await plan(pg,p,obj,'1')
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis==p.JENIS))==3


async def test_purchase_bukan_alokasi_dan_legacy_tanpa_bukti(pg,purchase):
    from app.models import Pelanggan
    async with pg() as db:
        row=await db.get(PackagingPurchase,purchase['id'])
        owner=Pelanggan(nama_pelanggan='Pelanggan fixture');db.add(owner);await db.flush()
        row.pelanggan_id=owner.id;await db.commit()
    before=await _sidik(pg)
    with pytest.raises(ValueError,match='alokasi'):await plan(pg,p,purchase)
    assert await _sidik(pg)==before


@pytest.mark.parametrize('jasa',[False,True])
async def test_repack_dua_koreksi_batal_neraca(pg,sosoh_jasa,jasa):
    obj=await make_repack(pg,sosoh_jasa,jasa)
    async with pg() as db:
        row=await db.get(FG,obj['source']); initial_kg=D(row.berat_total_kg)+100
        source_sku=await db.get(ProductSku,row.product_sku_id)
        old_bags=await hitung_stok_kemasan(db,source_sku.packaging_material_id,source_sku.package_size_id,pelanggan_id=None)
        origin=await db.scalar(select(Peristiwa).where(Peristiwa.jenis==k.ASAL));origin_muatan=dict(origin.muatan)
    for i,n in enumerate(('1','2','0')):
        req,r=await plan(pg,k,obj,n,'batal' if n=='0' else 'ubah')
        eid=await save(pg,k,obj,req,r,f'repack-{i:020d}')
        assert await save(pg,k,obj,req,r,f'repack-{i:020d}')==eid
        async with pg() as db:
            cat=await db.get(KemasUlang,obj['id'])
            assert cat.karung_baru==int(n)
            assert D(cat.berat_baru_kg)==D(n)*40
            assert D(await db.scalar(select(func.sum(FG.berat_total_kg))))==initial_kg
            assert all(row.jasa_id==obj['owner'] for row in (await db.scalars(select(FG))).all())
    async with pg() as db:
        assert D((await db.get(FG,obj['source'])).berat_total_kg)==initial_kg
        assert (await db.get(Peristiwa,origin.id)).muatan==origin_muatan
        # Old source bags remain consumed exactly once before/after cancellation.
        assert await hitung_stok_kemasan(db,source_sku.packaging_material_id,source_sku.package_size_id,pelanggan_id=None)==old_bags


async def test_stale_replay_payload_fault_concurrent(pg,monkeypatch,correction_case):
    svc,obj,n=correction_case
    req,r=await plan(pg,svc,obj,n)
    next_n='90' if svc is p else '2'
    stale,old_plan=await plan(pg,svc,obj,'90' if svc is p else '0','ubah' if svc is p else 'batal')
    result=await asyncio.gather(*(save(pg,svc,obj,req,r,'correction-concurrent-0000000') for _ in range(2)))
    assert result[0]==result[1]
    with pytest.raises(ValueError,match='isian berbeda'):
        await save(pg,svc,obj,dict(req,alasan='Payload berbeda fixture'),r,'correction-concurrent-0000000')
    next_n='90' if svc is p else '2'
    req2,r2=await plan(pg,svc,obj,next_n)
    with pytest.raises(ValueError,match='berubah'):
        await save(pg,svc,obj,stale,old_plan,'correction-stale-000000000000')
    from app.services import koreksi_persediaan_dasar as d
    before=await _sidik(pg)
    monkeypatch.setattr(d,'log_activity',AsyncMock(side_effect=RuntimeError('fixture fault')))
    with pytest.raises(RuntimeError,match='fixture fault'):
        await save(pg,svc,obj,req2,r2,'correction-fault-000000000000')
    assert await _sidik(pg)==before


@pytest.mark.parametrize('qty',['-1','1.5','NaN','Infinity','1e999','1.001','bad'])
async def test_purchase_reject_invalid(pg,purchase,qty):
    before=await _sidik(pg)
    with pytest.raises(ValueError):await plan(pg,p,purchase,qty)
    assert await _sidik(pg)==before


async def test_repack_capacity(pg,repack):
    with pytest.raises(ValueError,match='melebihi'):await plan(pg,k,repack,'3')


async def test_repack_creates_bound_remainder_then_preserves_zero_identity(pg,sosoh_jasa):
    from app.services import kemas_ulang
    req,sku,std=await awal(pg,sosoh_jasa)
    async with pg() as db:
        user=await db.get(User,sosoh_jasa['user']);user.role='admin';await db.commit()
        cat=await kemas_ulang.simpan(db,user=user,**dict(req,ukuran=5,jumlah_baru=20))
        obj=dict(id=cat.id,uid=user.id,source=cat.sumber_id)
        origin=await db.scalar(select(Peristiwa).where(Peristiwa.jenis==k.ASAL))
        assert origin.muatan['awal']['sisa'] is None
    remainder_id=None
    for i,n in enumerate(('10','20','0')):
        body,r=await plan(pg,k,obj,n,'batal' if n=='0' else 'ubah')
        eid=await save(pg,k,obj,body,r,f'remainder-{i:020d}')
        async with pg() as db:
            event=await db.get(Peristiwa,eid);ident=event.muatan['sesudah']['sisa']['id']
            if remainder_id is None:remainder_id=ident
            assert ident==remainder_id
            assert D(await db.scalar(select(func.sum(FG.berat_total_kg))))==200


async def test_purchase_packing_menahan_setelah_preview(pg,purchase,sosoh):
    from app.penggilingan.inventory.finished_goods import catat_packing
    req,r=await plan(pg,p,purchase)
    async with pg() as db:
        await catat_packing(db,user=await db.get(User,purchase['uid']),kode_pol=sosoh['kode'],
            kategori='beras_putih',grade='medium',material_kode='biasa',ukuran=25,
            brand_nama='polos',jumlah_karung=2)
    before=await _sidik(pg)
    with pytest.raises(ValueError,match='packing'):await save(pg,p,purchase,req,r,'purchase-hilir-000000000000')
    assert await _sidik(pg)==before


async def test_native_http_preview_confirm_prg_and_scope(pg,correction_case):
    svc,obj,number=correction_case
    url=f'/koreksi-persediaan/{obj["kind"]}/{obj["id"]}'
    async with await _klien(pg,peran='admin') as c:
        before=await _sidik(pg)
        response=await c.get(url);assert response.status_code==200
        doc=BeautifulSoup(response.text,'html.parser');assert doc.select_one('form[action$="/periksa"]')
        req=dict(aksi='ubah',jumlah=number,alasan='Koreksi melalui form native fixture',
            kunci=doc.select_one('[name=kunci]')['value'],_csrf=csrf_cap(c))
        assert (await c.post(url+'/periksa',data={x:y for x,y in req.items() if x!='_csrf'})).status_code==403
        preview=await c.post(url+'/periksa',data=req);assert preview.status_code==200,preview.text[:400]
        assert await _sidik(pg)==before
        req.update(dasar=BeautifulSoup(preview.text,'html.parser').select_one('[name=dasar]')['value'],konfirmasi='ya')
        saved=await c.post(url+'/simpan',data=req,follow_redirects=False);assert saved.status_code==303,saved.text[:400]
        assert (await c.get(saved.headers['location'])).status_code==200
        fingerprint=await _sidik(pg)
        assert (await c.post(url+'/simpan',data=req,follow_redirects=False)).status_code==303
        assert await _sidik(pg)==fingerprint
        assert (await c.get(url+'?tersimpan=2147483647')).status_code==404
    async with await _klien(pg,peran='operator',gudang='Gudang 2') as c:
        assert (await c.get(url)).status_code==403
        assert (await c.post(url+'/simpan',data=dict(req,_csrf=csrf_cap(c)))).status_code==403
