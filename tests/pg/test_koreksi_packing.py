"""Native FG correction, origin/replay/locks and mass/packaging conservation."""
import asyncio
from decimal import Decimal as D
from unittest.mock import AsyncMock
import pytest
from sqlalchemy import select, func
from bs4 import BeautifulSoup
from app.models import (User, FinishedGoodsStock as FG, Peristiwa, ProductSku,
    ActivityLog, PackagingPurchase, PolishingProcess, ProduksiAkun)
from app.services import koreksi_packing as s
from app.services.koreksi_pengiriman import cap
from app.penggilingan.inventory import finished_goods as fg
from app.penggilingan.inventory.packaging import hitung_stok_kemasan
from tests.pg.test_stok_produk import sosoh
from tests.pg.test_riwayat_giling import _klien
from tests.pg.test_halaman_bertahap import _sidik
from tests.pg.test_koreksi_sesi_aman import cap as csrf_cap

pytestmark=pytest.mark.asyncio

@pytest.fixture
async def kasus(pg,sosoh):
    async with pg() as db:
        operator=await db.get(User,sosoh['user'])
        from app.penggilingan.inventory.packaging import beli_kemasan
        await beli_kemasan(db,user=operator,material_kode='biasa',ukuran=25,jumlah=100,brand_nama='polos')
        await fg.catat_packing(db,user=operator,kode_pol=sosoh['kode'],kategori='beras_putih',grade='medium',brand_nama='polos',material_kode='biasa',ukuran=25,jumlah_karung=10)
        row=await db.scalar(select(FG));sku=await db.get(ProductSku,row.product_sku_id)
        admin=User(nama='Admin koreksi packing',role='admin',status='aktif',default_warehouse_id=operator.default_warehouse_id)
        db.add(admin);await db.flush()
        await db.commit()
        return dict(id=row.id,uid=admin.id,pid=sosoh['proses_id'],sku=sku.id,warehouse=row.warehouse_id)

async def plan(pg,k,qty='8',aksi='ubah',alasan='Membetulkan salah input fixture'):
    req=dict(aksi=aksi,jumlah=qty,alasan=alasan)
    async with pg() as db:return req,await s.rencana(db,k['id'],await db.get(User,k['uid']),req)

async def save(pg,k,req,p,key):
    async with pg() as db:
        e=await s.simpan(db,k['id'],await db.get(User,k['uid']),req,dasar=cap(p),kunci=key)
        await db.commit();return e.id

async def test_dua_koreksi_batal_dan_replay_menjaga_neraca(pg,kasus):
    k=kasus
    async with pg() as db:
        row=await db.get(FG,k['id']);sku=await db.get(ProductSku,k['sku'])
        before=await hitung_stok_kemasan(db,sku.packaging_material_id,sku.package_size_id,sku.brand_id,warehouse_id=k['warehouse'])
        origin=await db.scalar(select(Peristiwa).where(Peristiwa.jenis==s.ASAL))
        original=dict(origin.muatan)
    for i,n in enumerate(('8','6','0')):
        req,p=await plan(pg,k,n,'batal' if n=='0' else 'ubah')
        e=await save(pg,k,req,p,f'packing-native-{i:016d}')
        assert await save(pg,k,req,p,f'packing-native-{i:016d}')==e
        async with pg() as db:
            row=await db.get(FG,k['id'])
            assert row.jumlah_karung==int(n) and D(row.berat_total_kg)==D(n)*25
            assert await hitung_stok_kemasan(db,sku.packaging_material_id,sku.package_size_id,sku.brand_id,warehouse_id=k['warehouse'])==before+10-int(n)
    async with pg() as db:
        assert (await db.get(Peristiwa,origin.id)).muatan==original
        assert await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis==s.KOREKSI))==3
        assert await db.scalar(select(func.count()).select_from(ActivityLog).where(ActivityLog.aksi==s.KOREKSI))==3
        row=await db.get(FG,k['id']);assert await s.batal_sah(db,[row])=={row.id}
        from app.penggilingan.gudang2.polishing import alasan_koreksi_hasil
        assert await alasan_koreksi_hasil(db,k['pid']) is None
        from app.services.penghalang_koreksi import daftar
        assert not await daftar(db,'sosoh',k['pid'])
    with pytest.raises(ValueError,match='sudah dibatalkan'):await plan(pg,k,'1')

@pytest.mark.parametrize('qty',['-1','0','1.5','NaN','Infinity','1e999','wat','8.001'])
async def test_angka_tidak_sah_tanpa_mutasi(pg,kasus,qty):
    before=await _sidik(pg)
    with pytest.raises(ValueError):await plan(pg,kasus,qty)
    assert await _sidik(pg)==before

async def test_kenaikan_bahan_dan_karung_diperiksa_lagi(pg,kasus):
    with pytest.raises(ValueError,match='sisa hasil'):await plan(pg,kasus,'1000')
    req,p=await plan(pg,kasus,'11')
    async with pg() as db:
        sku=await db.get(ProductSku,kasus['sku'])
        # Existing purchases are reduced only in this disposable fixture.
        for r in await db.scalars(select(PackagingPurchase).where(PackagingPurchase.package_size_id==sku.package_size_id,PackagingPurchase.packaging_material_id==sku.packaging_material_id)):
            r.jumlah_lembar=0
        await db.commit()
    before=await _sidik(pg)
    with pytest.raises(ValueError,match='Karung kosong'):await save(pg,kasus,req,p,'packing-change-0000000000000000')
    assert await _sidik(pg)==before

async def test_stale_dua_tab_dan_kunci_beda_payload(pg,kasus):
    a,p=await plan(pg,kasus,'8');b,q=await plan(pg,kasus,'7')
    await save(pg,kasus,a,p,'packing-tab-a-0000000000000000')
    with pytest.raises(ValueError,match='berubah'):await save(pg,kasus,b,q,'packing-tab-b-0000000000000000')
    with pytest.raises(ValueError,match='isian berbeda'):await save(pg,kasus,b,q,'packing-tab-a-0000000000000000')

async def test_konkurensi_kiriman_identik_satu_event(pg,kasus):
    req,p=await plan(pg,kasus,'8')
    results=await asyncio.gather(*(save(pg,kasus,req,p,'packing-concurrent-000000000000') for _ in range(2)))
    assert len(set(results))==1

async def test_fault_setelah_event_rollback_seluruhnya(pg,kasus,monkeypatch):
    req,p=await plan(pg,kasus,'8');before=await _sidik(pg)
    monkeypatch.setattr(s,'log_activity',AsyncMock(side_effect=RuntimeError('fixture fault')))
    with pytest.raises(RuntimeError,match='fixture fault'):await save(pg,kasus,req,p,'packing-fault-0000000000000000')
    assert await _sidik(pg)==before

async def test_zero_tanpa_event_batal_tidak_membuka_guard(pg,kasus):
    async with pg() as db:
        row=await db.get(FG,kasus['id']);row.jumlah_karung=0;row.berat_total_kg=0;await db.commit()
        assert not await s.batal_sah(db,[row])
        from app.penggilingan.gudang2.polishing import alasan_koreksi_hasil
        assert await alasan_koreksi_hasil(db,kasus['pid'])
    with pytest.raises(ValueError,match='berubah'):await plan(pg,kasus,'8')

async def test_http_preview_csrf_simpan_prg_dan_role(pg,kasus):
    async with await _klien(pg,peran='admin') as c:
        url=f'/koreksi-catatan/packing/{kasus["id"]}'
        before=await _sidik(pg)
        r=await c.get(url+'/koreksi');assert r.status_code==200
        soup=BeautifulSoup(r.text,'html.parser');key=soup.select_one('[name=kunci]')['value']
        assert await _sidik(pg)==before
        data=dict(aksi='ubah',jumlah='8',alasan='Koreksi lewat form native',kunci=key,_csrf=csrf_cap(c))
        assert (await c.post(url+'/periksa',data={k:v for k,v in data.items() if k!='_csrf'})).status_code==403
        p=await c.post(url+'/periksa',data=data);assert p.status_code==200,p.text[:200]
        assert await _sidik(pg)==before
        doc=BeautifulSoup(p.text,'html.parser');data['dasar']=doc.select_one('[name=dasar]')['value'];data['konfirmasi']='ya'
        ok=await c.post(url+'/simpan',data=data,follow_redirects=False);assert ok.status_code==303,ok.text[:200]
        assert (await c.get(ok.headers['location'])).status_code==200
        after=await _sidik(pg)
        assert (await c.post(url+'/simpan',data=data,follow_redirects=False)).status_code==303
        assert await _sidik(pg)==after
    async with await _klien(pg,peran='operator',gudang='Gudang 2') as c:
        assert (await c.get(url+'/koreksi')).status_code==403
        assert (await c.post(url+'/periksa',data=dict(data,_csrf=csrf_cap(c)))).status_code==403

async def test_log_aksi_null_menahan_aba(pg,kasus):
    from app.services.activity_log import log_activity
    async with pg() as db:
        await log_activity(db,table_name=FG.__tablename__,record_id=kasus['id'],action='UPDATE',changed_by=kasus['uid'],new_value='dipakai lalu dipulihkan')
        await db.commit()
    with pytest.raises(ValueError,match='perubahan lain'):await plan(pg,kasus,'8')

async def test_post_missing_receipt_dan_noop(pg,kasus):
    async with await _klien(pg,peran='admin') as c:
        for action in ('periksa','simpan'):
            r=await c.post('/koreksi-catatan/packing/2147483647/'+action,data=dict(aksi='ubah',jumlah='8',alasan='Koreksi fixture',kunci='packing-missing-00000000000000',konfirmasi='ya',_csrf=csrf_cap(c)))
            assert r.status_code==404
        assert (await c.get(f'/koreksi-catatan/packing/{kasus["id"]}/koreksi?tersimpan=1234567')).status_code==404
    with pytest.raises(ValueError,match='Tidak ada perubahan'):await plan(pg,kasus,'10')
