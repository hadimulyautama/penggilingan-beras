"""Operator memilih karung; kg mengikuti berat FIFO, bukan label nominal."""
from decimal import Decimal

import pytest
from sqlalchemy import select, func, update
from app.models import User, FinishedGoodsStock, PolishingOutputLog, BerasKeSilo
from app.penggilingan.gudang2 import service as g2
from app.services.rencana_beras_silo import rincian
from tests.pg.test_beras_silo_berat_nyata import pembelian, sosoh
from tests.pg.test_barang_keluar import _klien
from tests.pg.formulir import cap_formulir

pytestmark = pytest.mark.asyncio


async def stock(pg, sosoh):
    async with pg() as db:
        await db.execute(update(PolishingOutputLog).where(
            PolishingOutputLog.jenis == 'medium').values(berat_kg=15000))
        await db.commit()
    return await pembelian(pg, sosoh, berat=9977.9, karung=200)


@pytest.mark.parametrize('jumlah,kg,sisa', [(60, '2993.37', '6984.53'), (200, '9977.90', '0.00')])
async def test_preview_dan_simpan_jumlah_bukan_nominal(pg, sosoh, jumlah, kg, sisa):
    s = await stock(pg, sosoh)
    req = dict(jenis='medium|pabrik', sumber_stok=f"sku:{s['sku']}|pabrik",
               jumlah_karung=jumlah, silo='C')
    async with await _klien(pg, sosoh['user'], 'beras-karung', mode='admin') as c:
        preview = await c.get('/api/actions/rincian-beras-silo', params=req)
        assert preview.status_code == 200, preview.text
        p = preview.json()['rencana']
        assert Decimal(str(p['kg'])) == Decimal(kg)
        assert p['karung'] == jumlah and p['sisa_karung'] == 200-jumlah
        async with pg() as db:
            r = await db.get(FinishedGoodsStock, s['id'])
            assert r.jumlah_karung == 200 and r.berat_total_kg == Decimal('9977.90')
            assert await db.scalar(select(func.count()).select_from(BerasKeSilo)) == 0
        actual = await c.post('/api/actions/masukkan-beras-silo', json=req,
                              headers={'X-CSRF-Token': cap_formulir(c)})
        assert actual.status_code == 200, actual.text
        assert Decimal(str(actual.json()['rincian_beras']['kg'])) == Decimal(kg)
        assert actual.json()['rincian_beras']['karung'] == jumlah
    async with pg() as db:
        r = await db.get(FinishedGoodsStock, s['id'])
        if jumlah == 200:
            assert r is None  # Writer existing menghapus baris kemasan yang habis.
        else:
            assert r.jumlah_karung == 200-jumlah and r.berat_total_kg == Decimal(sisa)
        assert await db.scalar(select(func.sum(BerasKeSilo.berat_kg))) == Decimal(kg)
        assert Decimal(str(await g2.hitung_stok_silo(db, sosoh['silo_beras']))) == Decimal(kg)


async def test_semua_sisa_menutup_pembulatan(pg, sosoh):
    s = await stock(pg, sosoh)
    async with pg() as db:
        user = await db.get(User, sosoh['user'])
        args = dict(user=user, jenis='medium', sumber_stok=f"sku:{s['sku']}", nama_silo='C')
        first = await g2.masukkan_beras_ke_silo(db, **args, jumlah_karung=60)
        assert first.moved_kg == 2993.37
        last = await g2.masukkan_beras_ke_silo(db, **args, jumlah_karung=140)
        assert last.moved_kg == 6984.53
        assert await db.scalar(select(func.sum(BerasKeSilo.berat_kg))) == Decimal('9977.90')
        row = await db.get(FinishedGoodsStock, s['id'])
        assert row is None


@pytest.mark.parametrize('jumlah', [0, -1, 0.4, 201])
async def test_jumlah_tidak_sah_tidak_mengubah_stok(pg, sosoh, jumlah):
    s = await stock(pg, sosoh)
    async with await _klien(pg, sosoh['user'], 'beras-karung-salah', mode='admin') as c:
        r = await c.post('/api/actions/masukkan-beras-silo',
                         json=dict(jenis='medium|pabrik', sumber_stok=f"sku:{s['sku']}|pabrik",
                                   jumlah_karung=jumlah, silo='C'),
                         headers={'X-CSRF-Token': cap_formulir(c)})
        assert r.status_code in (400, 422), r.text
    async with pg() as db:
        row = await db.get(FinishedGoodsStock, s['id'])
        assert row.jumlah_karung == 200 and row.berat_total_kg == Decimal('9977.90')
        assert await db.scalar(select(func.count()).select_from(BerasKeSilo)) == 0


async def test_satuan_ganda_dan_karung_pada_curah_ditolak(pg, sosoh):
    s = await stock(pg, sosoh)
    async with pg() as db:
        for source, kg in [(f"sku:{s['sku']}", 3000), ('curah', None)]:
            with pytest.raises(g2.Gudang2Error):
                await g2.masukkan_beras_ke_silo(db, user=await db.get(User, sosoh['user']),
                    jenis='medium', sumber_stok=source, nama_silo='C',
                    berat_kg=kg, jumlah_karung=60)
            await db.rollback()
        assert await db.scalar(select(func.count()).select_from(BerasKeSilo)) == 0
