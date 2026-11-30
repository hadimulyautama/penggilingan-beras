"""Saldo habis dibaca sekali per SKU/mutu/pemilik, bukan per riwayat packing."""
from collections import Counter
from decimal import Decimal
import functools

import pytest
from sqlalchemy import select

from app.services import stok
from app.penggilingan.inventory import finished_goods as fg
from app.penggilingan.inventory.models import FinishedGoodsStock, OutgoingItem
from tests.pg.test_stok_produk_jasa import sosoh_jasa, _packing
from tests.pg.test_stok_produk import _keluarkan

pytestmark = pytest.mark.asyncio


async def siapkan_habis(pg, data):
    for _ in range(4):
        await _packing(pg, data, kode_pol=data['kode_pabrik'], karung=1)
    await _packing(pg, data, kode_pol=data['kode_jasa'], karung=20)
    async with pg() as db:
        row = await db.scalar(select(FinishedGoodsStock).where(FinishedGoodsStock.jasa_id.is_(None)))
        sku, std = row.product_sku_id, row.rice_quality_standard_id
    rec = await _keluarkan(pg, data['user'], data['user'], sku_id=sku, std_id=std, karung=4)
    return sku, std, rec.id


@pytest.mark.parametrize('defisit', [False, True], ids=['nol', 'defisit-warisan'])
async def test_kelompok_habis_tidak_dihitung_ulang_dan_pemilik_lain_tetap_tampil(pg, sosoh_jasa, monkeypatch, defisit):
    sku, std, rec = await siapkan_habis(pg, sosoh_jasa)
    if defisit:
        # Snapshot warisan sintetis: jalur simpan baru tidak dilonggarkan.
        async with pg() as db:
            row = await db.scalar(select(OutgoingItem).where(OutgoingItem.outgoing_record_id==rec))
            row.berat_kg = Decimal(str(row.berat_kg)) + Decimal('.25')
            await db.commit()
    native = fg.hitung_stok_finished_goods
    calls = Counter()

    @functools.wraps(native)
    async def hitung(db, sku_id, standard_id, **kwargs):
        calls[(sku_id, standard_id, kwargs.get('jasa_id'))] += 1
        return await native(db, sku_id, standard_id, **kwargs)

    monkeypatch.setattr(fg, 'hitung_stok_finished_goods', hitung)
    async with pg() as db:
        a = await stok.barang_jadi_g2(db)
        assert len(a.produk)==1 and a.produk[0]['jasa_id']==sosoh_jasa['jasa_id']
        assert (a.produk[0]['kg'], a.produk[0]['karung']) == (500, 20)
        assert calls[(sku, std, None)] == 1
        assert calls[(sku, std, sosoh_jasa['jasa_id'])] == 1
        # Peta tidak hidup melewati panggilan, dan hasil bukan objek bersama.
        a.produk[0]['kg'] = -999
        b = await stok.barang_jadi_g2(db)
        assert b.produk[0]['kg'] == 500
        assert calls[(sku, std, None)] == 2
        assert calls[(sku, std, sosoh_jasa['jasa_id'])] == 2


async def test_baca_setelah_flush_rollback_dan_packing_baru_tetap_segar(pg, sosoh_jasa):
    sku, std, _ = await siapkan_habis(pg, sosoh_jasa)
    async with pg() as db:
        assert all(k['jasa_id'] is not None for k in (await stok.barang_jadi_g2(db)).produk)
        source = await db.scalar(select(FinishedGoodsStock).where(FinishedGoodsStock.jasa_id.is_(None)))
        extra = FinishedGoodsStock(product_sku_id=sku, rice_quality_standard_id=std,
            source_type=source.source_type, source_id=source.source_id,
            jumlah_karung=1, berat_total_kg=25, warehouse_id=source.warehouse_id,
            waktu=source.waktu, input_by=source.input_by, jasa_id=None)
        db.add(extra); await db.flush()
        assert next(k for k in (await stok.barang_jadi_g2(db)).produk if k['jasa_id'] is None)['kg'] == 25
        await db.rollback()
        assert all(k['jasa_id'] is not None for k in (await stok.barang_jadi_g2(db)).produk)
    await _packing(pg, sosoh_jasa, kode_pol=sosoh_jasa['kode_pabrik'], karung=1)
    async with pg() as db:
        assert next(k for k in (await stok.barang_jadi_g2(db)).produk if k['jasa_id'] is None)['kg'] == 25
