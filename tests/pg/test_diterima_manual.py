"""Penerimaan tanpa tiket di Barang Masuk → Diterima dan halaman detailnya.

Yang dijaga: setiap barang yang dicatat manual bisa ditemukan lagi, urutan
tiket tidak bergeser karenanya, yang dibatalkan hilang, dan operator tetap
hanya melihat gudangnya.
"""
import os
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import select, text, update

from app.models import (ByproductStock, FinishedGoodsStock, Jasa, Peristiwa, PkPurchaseBatch,
                        PurchaseBatch, User, Warehouse)
from app.services import penerimaan_manual_halaman as halaman
from app.services.barang_masuk_daftar import daftar
from hmu_identitas import peran as P
from tests.pg.test_retur_supplier import asal, skema_retur_timbang, tiket, user  # noqa: F401
from tests.pg.test_retur_supplier_manual import KIRIM, masuk, terima

pytestmark = [pytest.mark.asyncio, pytest.mark.skipif(
    not os.getenv('HMU_COMPANY_ID'), reason='Memerlukan ruang perusahaan uji')]


async def baca(pg, orang=None, *, g1=True, g2=True, **kw):
    async with pg() as db:
        return await daftar(db, g1=g1, g2=g2, admin=True, status='diterima', user=orang,
                            hitung_menunggu=False, **kw)


async def eid(pg, jenis):
    model = {'gabah': PurchaseBatch, 'pk': PkPurchaseBatch}.get(jenis)
    async with pg() as db:
        if model:
            return await db.scalar(select(model.peristiwa_id).where(model.timbangan_transaksi_id.is_(None)))
        return await db.scalar(select(Peristiwa.id).where(Peristiwa.muatan['jenis'].as_string() == jenis))


async def tiket_diterima(pg, asal, waktu):
    """Tiket beras kedua yang sudah diterima, ditimbang `waktu` jam dari sekarang."""
    async with pg() as db:
        lama = await db.scalar(select(FinishedGoodsStock).where(FinishedGoodsStock.source_type == 'timbangan'))
        tid = await tiket(db, asal['sid'])
        db.add(FinishedGoodsStock(product_sku_id=lama.product_sku_id, source_type='timbangan', source_id=tid,
                                  jumlah_karung=2, berat_total_kg=100, warehouse_id=lama.warehouse_id,
                                  input_by=lama.input_by, waktu=lama.waktu))
        await db.execute(text('UPDATE timbangan_transaksi SET timbang1_waktu=now()+make_interval(hours=>:w) WHERE id=:id'),
                         dict(w=waktu, id=tid))
        await db.commit()
        return tid


async def test_semua_jenis_tampil_bisa_dicari_dan_dibuka(pg, asal):
    async with await masuk(pg, asal, 'diterima-semua') as c:
        for jenis in KIRIM:
            await terima(pg, c, asal['uid'], jenis)
        ids = {j: await eid(pg, j) for j in KIRIM}
        d = await baca(pg)
        manual = {t['eid']: t for t in d['riwayat'] if t.get('manual')}
        assert set(manual) == set(ids.values()) and d['jumlah'] == len(ids) + 1
        for j, e in ids.items():
            t = manual[e]
            assert (t['id'], t['nama'], t['kepemilikan'], float(t['berat_diterima'])) == (-e, 'Pak Andi', 'pabrik', 998), j
            assert t['nomor_polisi'] == 'W 1234 AB' and t['status_tiket'] == 'Tanpa tiket'

        async def cocok(**kw):
            return {t.get('eid') for t in (await baca(pg, **kw))['riwayat'] if t.get('manual')}
        assert await cocok(jenis='gabah_kering') == {ids['gabah']}
        assert await cocok(jenis='beras') == {ids['beras']}
        assert await cocok(jenis='broken') == {ids[j] for j in ('broken', 'bekatul', 'menir')}
        assert await cocok(gudang='g1') == {ids['gabah']}
        assert await cocok(cari=f"MANUAL-{ids['menir']}") == {ids['menir']}
        assert await cocok(pemasok='Pak Andi') == set(ids.values())
        assert await cocok(pemilik='jasa') == set()

        r = await c.get('/barang-masuk')
        assert r.status_code == 200 and f"/barang-masuk/manual/{ids['gabah']}?" in r.text
        for j, e in ids.items():
            r = await c.get(f'/barang-masuk/manual/{e}')
            assert r.status_code == 200, (j, r.text[:300])
            assert '998 kg' in r.text and 'Pak Andi' in r.text and f'/barang-masuk/manual/{e}/retur-supplier' in r.text
        assert (await c.get('/barang-masuk/manual/999999')).status_code == 404

        # Barang yang stoknya sudah tak ada tetap tercatat pernah diterima.
        async with pg() as db:
            await db.execute(text("DELETE FROM byproduct_stock WHERE source_type='manual' AND source_id=:id"),
                             {'id': ids['bekatul']})
            await db.commit()
        assert ids['bekatul'] in await cocok()
        assert (await c.get(f"/barang-masuk/manual/{ids['bekatul']}")).status_code == 200


async def test_urutan_tiket_tetap_dan_halaman_tidak_menggandakan(pg, asal):
    async with await masuk(pg, asal, 'diterima-urut', integrasi=True) as c:
        lama = [await tiket_diterima(pg, asal, -24) for _ in range(6)]
        for jenis in KIRIM:
            await terima(pg, c, asal['uid'], jenis)
        baru = [await tiket_diterima(pg, asal, 1) for _ in range(3)]
        semua = (await baca(pg, batas=100))['riwayat']
        nomor = [t['id'] for t in semua]
        tiketnya = [n for n in nomor if n > 0]
        assert tiketnya == sorted(tiketnya, reverse=True)
        # Dicatat sesudah tiket lama, sebelum tiket baru.
        assert nomor[:3] == sorted(baru, reverse=True) and nomor[9:15] == sorted(lama, reverse=True)
        assert all(n < 0 for n in nomor[3:9])
        assert [t['urut'] for t in semua] == sorted((t['urut'] for t in semua), reverse=True)
        potong = [t['id'] for h in (1, 2) for t in (await baca(pg, batas=10, halaman=h))['riwayat']]
        assert potong == nomor


async def test_halaman_pertama_g1_memuat_manual_sama_dengan_pembaca_biasa(pg, asal):
    """Halaman pertama Gudang 1 memakai pembaca yang membatasi tiket lebih dulu."""
    async with await masuk(pg, asal, 'diterima-g1', integrasi=True) as c:
        async with pg() as db:
            for i in range(12):
                tid = await tiket(db, asal['sid'], 'GABAH_KERING')
                await db.execute(text("UPDATE timbangan_transaksi SET timbang1_waktu=now()-interval '1 day' WHERE id=:id"),
                                 {'id': tid})
                db.add(PurchaseBatch(kode_batch=f'GB-UJI-{i}', supplier_id=asal['sid'], berat_total_kg=1000,
                                     kondisi_gabah='kering', timbangan_transaksi_id=tid, input_by=asal['uid'],
                                     tanggal_pembelian=date.today(), waktu_pembelian=datetime.now(timezone.utc)))
            await db.commit()
        for _ in range(3):
            await terima(pg, c, asal['uid'], 'gabah')
        semua = [t['id'] for t in (await baca(pg, g2=False, batas=100))['riwayat']]
        assert len(semua) == 15 and all(n < 0 for n in semua[:3]) and all(n > 0 for n in semua[3:])
        potong = [t['id'] for h in (1, 2) for t in (await baca(pg, g2=False, batas=10, halaman=h))['riwayat']]
        assert potong == semua


async def test_batal_hilang_dan_operator_hanya_gudangnya(pg, asal):
    async with await masuk(pg, asal, 'diterima-lokasi') as c:
        for jenis in ('gabah', 'pk', 'beras'):
            await terima(pg, c, asal['uid'], jenis)
        ids = {j: await eid(pg, j) for j in ('gabah', 'pk', 'beras')}
        async with pg() as db:
            wh = {w.kode_fungsi: w.id for w in (await db.scalars(select(Warehouse))).all()}
            orang = {g: User(nama='Operator ' + g, role=P.OPERATOR, status='aktif', default_warehouse_id=wh[g])
                     for g in ('g1', 'g2')}
            db.add_all(orang.values())
            await db.commit()
            for g, punya in (('g1', {'gabah'}), ('g2', {'pk', 'beras'})):
                hak = dict(g1=g == 'g1', g2=g == 'g2')
                d = await baca(pg, orang[g], **hak)
                assert {t['eid'] for t in d['riwayat'] if t.get('manual')} == {ids[j] for j in punya}
                for j, e in ids.items():
                    t = await halaman.satu(db, e, user=orang[g], **hak)
                    assert (t is not None) == (j in punya), (g, j)
            # Gudang yang sama fungsinya tetapi lain tempatnya tetap tertutup.
            await db.execute(update(PkPurchaseBatch).values(warehouse_id=wh['g1']))
            await db.commit()
            assert await halaman.satu(db, ids['pk'], g1=False, g2=True, user=orang['g2']) is None

        r = await c.post('/api/actions/catat-penerimaan-manual-gabah', json=dict(
            nama_supplier='Pak Andi', berat_kg=500, kondisi_gabah='basah', kunci_kiriman='silo-web-batal-' + '1' * 20))
        assert r.status_code == 200, r.text
        assert (await baca(pg, jenis='gabah_basah'))['jumlah'] == 1
        batal = await c.post('/api/actions/undo', json={'lingkup': f"saya:{r.json()['log_id']}"})
        assert batal.status_code == 200, batal.text
        assert (await baca(pg, jenis='gabah_basah'))['jumlah'] == 0


async def test_titipan_terbaca_milik_pelanggan(pg, asal):
    from tests.pg.kontak import pelanggan_kledo
    async with pg() as db:
        p = pelanggan_kledo(nama_pelanggan='Bu Sari', status='aktif')
        db.add(p)
        await db.commit()
        pid = p.id
    async with await masuk(pg, asal, 'diterima-titipan') as c:
        for i, barang in enumerate(('gabah:kering', 'samping:broken')):
            r = await c.post('/api/actions/catat-penerimaan-manual-jasa', json=dict(
                pemilik=f'pelanggan:{pid}', barang=barang, berat_kg=700, no_polisi='W 9 XY',
                kunci_kiriman=f'silo-web-titip-{i}-' + '2' * 20))
            assert r.status_code == 200, r.text
        d = await baca(pg, pid=pid)
        assert d['jumlah'] == 2 and {t['nama'] for t in d['riwayat']} == {'Bu Sari'}
        assert {t['kepemilikan'] for t in d['riwayat']} == {'jasa'}
        async with pg() as db:
            kode = set(await db.scalars(select(Jasa.kode)))
        for t in d['riwayat']:
            r = await c.get(f"/barang-masuk/manual/{t['eid']}")
            assert r.status_code == 200 and any(k in r.text for k in kode)
            assert f"/manual/{t['eid']}/retur-supplier" not in r.text
