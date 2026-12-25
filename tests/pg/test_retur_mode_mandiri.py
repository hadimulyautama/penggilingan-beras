"""Sakelar integrasi mati: Retur pelanggan dan supplier selesai tanpa tiket."""
import os
import re
from decimal import Decimal as D
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text

from app.models import CustomerReturn, FinishedGoodsStock, KemasanTara, ProductSku, User
from app.models.retur_supplier import ReturSupplier, ReturSupplierItem, ReturSupplierKeluar
from app.penggilingan.inventory.models import ReturRincian
from app.services import retur_supplier as s, retur_supplier_selesai as f
from app.services.retur_supplier_detail import detail, kandidat
from tests.pg.test_keluar_mode_mandiri import sakelar
from tests.pg.test_retur_pengajuan import asal, simpan
from tests.pg.test_retur_supplier import (asal as asal_supplier, buat, skema_retur_timbang, tiket, user)
from tests.pg.test_wajib_tiket_keluar import _klien

pytestmark = [pytest.mark.asyncio, pytest.mark.skipif(
    not os.getenv('HMU_COMPANY_ID'), reason='Memerlukan ruang perusahaan uji')]


async def kirim(c, asal, jumlah='10', **lain):
    layar = await c.get(f'/barang-keluar/{asal["oid"]}/retur')
    assert layar.status_code == 200, layar.text[:300]
    token = re.search(r'name="formulir-sesi" content="([^"]+)"', layar.text).group(1)
    data = {'_csrf': token, 'item_id': str(asal['iid']), 'jumlah': jumlah, 'intent_id': str(uuid4()), **lain}
    hasil = await c.post(f'/barang-keluar/{asal["oid"]}/retur', data=data, headers={'accept': 'application/json'})
    return layar, data, hasil


async def stok_retur(pg):
    async with pg() as db:
        return (await db.scalars(select(FinishedGoodsStock).where(FinishedGoodsStock.source_type == 'retur'))).all()


async def test_retur_pelanggan_langsung_masuk_stok_sekali(pg, asal):
    async with await _klien(pg, asal['uid'], 'retur-mandiri') as c:
        layar, _, ditolak = await kirim(c, asal)
        assert ditolak.status_code == 400 and 'Tiket RTP wajib dipilih' in layar.text
        await sakelar(pg, False)
        layar, data, hasil = await kirim(c, asal)
        assert hasil.status_code == 200, hasil.text
        assert 'Terima retur ke stok' in layar.text and 'RTP-UJI-A' not in layar.text
        ulang = await c.post(f'/barang-keluar/{asal["oid"]}/retur', data=data, headers={'accept': 'application/json'})
        assert ulang.status_code == 200 and ulang.json()['pengajuan_id'] == hasil.json()['pengajuan_id']
        [stok] = await stok_retur(pg)
        assert stok.jumlah_karung == 10 and stok.berat_total_kg == 250
        # Tiket baru tidak dapat ditautkan, dan sisa kiriman tetap dibatasi.
        _, _, tertaut = await kirim(c, asal, '2', tiket_id=str(asal['tiket'][0]))
        assert tertaut.status_code == 400 and 'tidak dapat ditautkan' in tertaut.text
        _, _, lebih = await kirim(c, asal, '11')
        assert lebih.status_code == 400 and len(await stok_retur(pg)) == 1
        for alamat in ('/retur', hasil.json()['alamat']):
            assert (await c.get(alamat)).status_code == 200
    async with pg() as db:
        terima = await db.scalar(select(CustomerReturn))
        assert terima.timbangan_transaksi_id is None and terima.dasar_bobot_lokal
        assert await db.scalar(text("SELECT rule FROM ticket_process_policy_snapshot WHERE flow='return_in'")) == 'standalone'


async def test_koreksi_retur_mandiri_tetap_bisa_setelah_integrasi_menyala(pg, asal):
    from app.services import koreksi_retur_pelanggan as koreksi
    async with await _klien(pg, asal['uid'], 'retur-koreksi') as c:
        await sakelar(pg, False)
        _, _, hasil = await kirim(c, asal)
        assert hasil.status_code == 200, hasil.text
        await sakelar(pg, True)
        _, _, ditolak = await kirim(c, asal, '2')
        assert ditolak.status_code == 400
    async with pg() as db:
        orang = await db.get(User, asal['uid']); ident = await db.scalar(select(CustomerReturn.id))
        buka = await koreksi.data(db, ident, orang)
        isi = {**buka['values'], 'aksi': 'ubah', 'alasan': 'Dihitung ulang'}
        [nama] = [k for k in buka['request_fields'] if k.startswith('jumlah_')]; isi[nama] = '12'
        rencana = await koreksi.rencana(db, ident, orang, isi)
        assert D(rencana['sesudah']['penerimaan']['berat_rincian_kg']) == 300


async def test_pengajuan_bertiket_lama_dibatalkan_lalu_diajukan_tanpa_tiket(pg, asal):
    async with await _klien(pg, asal['uid'], 'retur-lama') as c:
        lama = await simpan(pg, asal, 15)
        await sakelar(pg, False)
        layar = await c.get(f'/retur/pengajuan/{lama.id}')
        assert layar.status_code == 200 and 'ajukan ulang tanpa tiket' in layar.text
        assert 'RTP-UJI-A' in layar.text and 'RTP-UJI-B' not in layar.text
        token = re.search(r'name="formulir-sesi" content="([^"]+)"', layar.text).group(1)
        batal = await c.post(f'/retur/pengajuan/{lama.id}/batalkan', data={'_csrf': token, 'alasan': 'Tanpa tiket'},
                             headers={'accept': 'application/json'})
        assert batal.status_code == 200, batal.text
        _, _, hasil = await kirim(c, asal, '15')
        assert hasil.status_code == 200, hasil.text
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(ReturRincian)) == 2
    assert [x.jumlah_karung for x in await stok_retur(pg)] == [15]


async def siapkan_tara(db, x):
    sku = await db.get(ProductSku, x['sku'])
    if not await db.scalar(select(KemasanTara.id).where(KemasanTara.packaging_material_id == sku.packaging_material_id,
                                                        KemasanTara.package_size_id == sku.package_size_id)):
        db.add(KemasanTara(packaging_material_id=sku.packaging_material_id,
                           package_size_id=sku.package_size_id, tara_per_karung_kg=D('.1')))
    await db.commit()


async def test_retur_supplier_keluar_sekali_tanpa_tiket(pg, asal_supplier):
    x = asal_supplier
    async with await _klien(pg, x['uid'], 'supplier-mandiri') as c:
        await sakelar(pg, False)
        async with pg() as db:
            await siapkan_tara(db, x)
            rec = await buat(db, x); await db.commit()
            baru = await tiket(db, x['sid'], 'RETUR_SUPPLIER', 'RETUR_KELUAR'); await db.commit()
            assert (await detail(db, rec.id, user(x)))['pemeriksaan_lokal'] and await kandidat(db, rec) == []
            with pytest.raises(ValueError, match='tidak dapat ditautkan'):
                await s.hubungkan(db, user=user(x), identitas=rec.id, tiket_id=baru)
            await db.rollback()
            item = await db.scalar(select(ReturSupplierItem.id)); rid = await db.scalar(select(ReturSupplier.id))
        for alamat in (f'/barang-masuk/{x["tid"]}/retur-supplier', f'/retur-supplier/{rid}',
                       f'/retur-supplier/{rid}/penyelesaian'):
            halaman = await c.get(alamat)
            assert halaman.status_code == 200, halaman.text[:300]
            assert 'Hubungkan tiket' not in halaman.text
        # Dituntaskan sesudah integrasi menyala: aturan saat dibuat tetap berlaku.
        await sakelar(pg, True)
        async with pg() as db:
            snap = await f.periksa(db, identitas=rid, user=user(x), jumlah=[dict(item_id=item, jumlah='5')])
            await db.commit()
            assert snap['status'] == 'terverifikasi_lokal' and snap['selisih_kg'] is None
            for _ in range(2):
                await f.catat_keluar(db, identitas=rid, user=user(x), dasar=snap['dasar'], konfirmasi=True)
                await db.commit()
            from app.penggilingan.inventory.finished_goods import hitung_stok_finished_goods
            assert await db.scalar(select(func.count()).select_from(ReturSupplierKeluar)) == 1
            assert (await hitung_stok_finished_goods(db, x['sku'], None)) == dict(karung=15, kg=748.5)


async def test_retur_supplier_lama_tetap_wajib_tiket_atau_diajukan_ulang(pg, asal_supplier):
    x = asal_supplier
    async with await _klien(pg, x['uid'], 'supplier-lama') as c:
        async with pg() as db:
            await siapkan_tara(db, x)
            rec = await buat(db, x); await db.commit()
            item = await db.scalar(select(ReturSupplierItem.id)); rid = await db.scalar(select(ReturSupplier.id))
        await sakelar(pg, False)
        async with pg() as db:
            with pytest.raises(ValueError, match='Hubungkan tiket'):
                await f.periksa(db, identitas=rid, user=user(x), jumlah=[dict(item_id=item, jumlah='5')])
        layar = await c.get(f'/retur-supplier/{rid}')
        assert layar.status_code == 200 and 'ajukan ulang' in layar.text
        async with pg() as db:
            await s.batalkan(db, user=user(x), identitas=rid, alasan='Tanpa tiket')
            baru = await buat(db, x); await db.commit()
            assert (await detail(db, baru.id, user(x)))['pemeriksaan_lokal']
            assert await db.scalar(select(func.count()).select_from(ReturSupplier)) == 2
