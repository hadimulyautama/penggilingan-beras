"""Tiga jenis, sumber kemasan eksplisit, kg nyata dan replay atomik."""
from decimal import Decimal
from uuid import uuid4
from html import unescape
import re
import pytest
from sqlalchemy import select, func
from app.database import now_local
from app.models import (User, PolishingOutputLog, FinishedGoodsStock, ByproductStock,
    PackagingPurchase, BrokenKeSilo, HasilSampingKeSilo, Peristiwa, Silo)
from app.penggilingan.inventory.packaging import find_or_create_sku, hitung_stok_kemasan
from app.penggilingan.gudang2 import service as g2
from tests.pg.test_masukkan_beras_silo import sosoh
from tests.pg.test_barang_keluar import _klien
from tests.pg.formulir import cap_formulir

pytestmark = pytest.mark.asyncio


async def setup(pg, world, kind):
    async with pg() as db:
        u = await db.get(User, world['user']); now = now_local()
        mat = 'bekas' if kind=='reject' else 'putih'
        sku = await find_or_create_sku(db,kategori=kind,material_kode=mat,ukuran=50)
        db.add(PolishingOutputLog(polishing_process_id=world['proc_id'],jenis=kind,
            berat_kg=1200,waktu_update=now,input_by=u.id))
        row = FinishedGoodsStock(product_sku_id=sku.id,source_type='polishing',source_id=world['proc_id'],
            warehouse_id=u.default_warehouse_id,warehouse_kemasan_id=u.default_warehouse_id,
            jumlah_karung=20,berat_total_kg=998,kemasan_mengurangi_stok=True,waktu=now,input_by=u.id)
        bulk = ByproductStock(jenis_produk=kind,source_type='polishing',source_id=world['proc_id'],
            berat_kg=100,warehouse_id=u.default_warehouse_id,tanggal=now.date(),waktu=now,input_by=u.id)
        dest = Silo(nama_silo='Silo Tujuan Uji',warehouse_id=u.default_warehouse_id,jenis_isi=kind)
        db.add_all([row,bulk,dest,PackagingPurchase(kode='KARUNG-SILO-'+kind,packaging_material_id=sku.packaging_material_id,
            package_size_id=sku.package_size_id,jumlah_lembar=100,tanggal=now.date(),waktu=now,input_by=u.id,
            warehouse_id=u.default_warehouse_id)])
        await db.commit()
        return dict(row=row.id,bulk=bulk.id,sku=sku.id,material=sku.packaging_material_id,size=sku.package_size_id,wid=u.default_warehouse_id,dest=dest.id)


def request(kind, s):
    return dict(jenis=kind+'|pabrik',sumber_stok=f"sku:{s['sku']}|pabrik",jumlah_karung=10,
                silo='Tujuan Uji',kunci_kiriman=uuid4().hex)


@pytest.mark.parametrize('kind',['broken','menir','reject'])
async def test_preview_simpan_retry_berat_dan_kemasan(pg,sosoh,kind):
    s = await setup(pg,sosoh,kind); req = request(kind,s)
    async with pg() as db:
        before = await hitung_stok_kemasan(db,s['material'],s['size'],warehouse_id=s['wid'])
        assert before == 80
    async with await _klien(pg,sosoh['user'],'samping-karung-'+kind,mode='admin') as c:
        page = await c.get('/stok-produk/detail',params={'jenis':kind,'gudang':'g2'})
        assert page.status_code == 200
        links = [unescape(h) for h in re.findall(r'href="([^"]+)" data-masuk-silo=',page.text)]
        assert any('buka=masukkan_kemasan_silo' in h and 'sumber_stok=sku' in h for h in links),links
        preview = await c.get('/api/actions/rincian-kemasan-silo',params=req)
        assert preview.status_code == 200,preview.text
        assert preview.json()['rencana']['kg']==499
        assert preview.json()['rencana']['sisa_kg']==499
        first = await c.post('/api/actions/masukkan-kemasan-silo',json=req,headers={'X-CSRF-Token':cap_formulir(c)})
        assert first.status_code == 200,first.text
        assert first.json()['rincian_beras']['kg']==499
        replay = await c.post('/api/actions/masukkan-kemasan-silo',json=req,headers={'X-CSRF-Token':cap_formulir(c)})
        assert replay.status_code == 200,replay.text
        assert replay.json()==first.json()
    async with pg() as db:
        row = await db.get(FinishedGoodsStock,s['row'])
        assert row.jumlah_karung==10 and row.berat_total_kg==Decimal('499')
        assert (await db.get(ByproductStock,s['bulk'])).berat_kg==100
        assert await hitung_stok_kemasan(db,s['material'],s['size'],warehouse_id=s['wid'])==before
        assert await g2.hitung_stok_silo(db,s['dest'])==499
        model = BrokenKeSilo if kind=='broken' else HasilSampingKeSilo
        assert await db.scalar(select(func.count()).select_from(model))==1
        assert await db.scalar(select(func.sum(model.berat_kg)))==499
        assert await db.scalar(select(func.count()).select_from(model).where(model.byproduct_stock_id==s['bulk']))==0
        assert await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis=='kiriman_hasil_samping_silo'))==1


@pytest.mark.parametrize('kind',['broken','menir','reject'])
async def test_gagal_audit_rollback_seluruh_rantai(pg,sosoh,kind,monkeypatch):
    s=await setup(pg,sosoh,kind);req=request(kind,s)
    from app.services import activity_log
    async def fail(*a,**kw):raise RuntimeError('synthetic-audit-failure')
    monkeypatch.setattr(activity_log,'log_activity',fail)
    from app.services.kiriman_samping_silo import simpan
    from app.services.kemasan_silo import pindahkan
    async with pg() as db:
        user=await db.get(User,sosoh['user'])
        data=dict(jenis=req['jenis'],source=req['sumber_stok'],jumlah=10,silo='Tujuan Uji')
        with pytest.raises(RuntimeError,match='synthetic-audit-failure'):
            await simpan(db,user=user,kunci=req['kunci_kiriman'],aksi='kemasan-silo',isian=data,
                         kerjakan=lambda:pindahkan(db,user=user,**data))
        await db.rollback()
    async with pg() as db:
        r=await db.get(FinishedGoodsStock,s['row'])
        assert r.jumlah_karung==20 and r.berat_total_kg==998
        assert await db.scalar(select(func.count()).select_from(ByproductStock))==1
        assert await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis=='kiriman_hasil_samping_silo'))==0


@pytest.mark.parametrize('kind',['broken','menir','reject'])
async def test_packing_otomatis_memakai_raw_tanpa_membongkar_sku_lain(pg,sosoh,kind):
    s=await setup(pg,sosoh,kind);req=request(kind,s)
    req.update(sumber_stok='otomatis|pabrik',jumlah_karung=2)
    async with await _klien(pg,sosoh['user'],'samping-auto-'+kind,mode='admin') as c:
        p=await c.get('/api/actions/rincian-kemasan-silo',params=req)
        assert p.status_code==200,p.text
        assert p.json()['otomatis'] is True
        assert p.json()['rencana']['kg']==100
        first=await c.post('/api/actions/masukkan-kemasan-silo',json=req,headers={'X-CSRF-Token':cap_formulir(c)})
        assert first.status_code==200,first.text
        replay=await c.post('/api/actions/masukkan-kemasan-silo',json=req,headers={'X-CSRF-Token':cap_formulir(c)})
        assert replay.status_code==200 and replay.json()==first.json()
    async with pg() as db:
        r=await db.get(FinishedGoodsStock,s['row'])
        assert r.jumlah_karung==20 and r.berat_total_kg==998
        assert await g2.hitung_stok_silo(db,s['dest'])==100
        assert await hitung_stok_kemasan(db,s['material'],s['size'],warehouse_id=s['wid'])==80


@pytest.mark.parametrize('kind',['broken','menir','reject'])
async def test_dua_kiriman_tidak_memakai_karung_yang_sama(pg,sosoh,kind):
    import asyncio
    s=await setup(pg,sosoh,kind)
    async with await _klien(pg,sosoh['user'],'samping-paralel-'+kind,mode='admin') as c:
        requests=[request(kind,s)|{'jumlah_karung':12} for _ in range(2)]
        results=await asyncio.gather(*(c.post('/api/actions/masukkan-kemasan-silo',json=req,
                       headers={'X-CSRF-Token':cap_formulir(c)}) for req in requests))
        assert sorted(r.status_code for r in results)==[200,400],[r.text for r in results]
    async with pg() as db:
        row=await db.get(FinishedGoodsStock,s['row'])
        assert row.jumlah_karung==8 and row.berat_total_kg==Decimal('399.20')
        assert await g2.hitung_stok_silo(db,s['dest'])==598.8
