"""Barang Masuk ketika integrasi Pos Timbang dimatikan.

Tiket yang tersisa di basis data PadiFlow tidak lagi mengikuti Pos Timbang.
Yang dijaga: tiket itu tak ditawarkan dan tak bisa diterima, sebab truk yang
sama sudah dicatat lewat penerimaan manual — satu truk, satu kali masuk stok.
"""
import os

import pytest
from sqlalchemy import func, select, text

from app.models import FinishedGoodsStock, PkPurchaseBatch, PurchaseBatch
from tests.pg.test_retur_supplier import asal, skema_retur_timbang, tiket, user  # noqa: F401
from tests.pg.test_retur_supplier_manual import masuk, terima

pytestmark = [pytest.mark.asyncio, pytest.mark.skipif(
    not os.getenv('HMU_COMPANY_ID'), reason='Memerlukan ruang perusahaan uji')]

DAFTAR = {'GABAH_KERING': 'timbang-masuk-aktif', 'BERAS_PK': 'timbang-pk-aktif',
          'BERAS_MASUK': 'produk-timbang-masuk-aktif?jenis=BERAS_MASUK'}


async def siapkan(pg, asal):
    async with pg() as db:
        ids = {j: await tiket(db, asal['sid'], j) for j in DAFTAR}
        await db.execute(text('UPDATE timbangan_transaksi SET netto_timbangan_kg=1000,berat_barang_kg=998'))
        await db.commit()
    return ids


async def jumlah(pg):
    async with pg() as db:
        return [await db.scalar(select(func.count()).select_from(m))
                for m in (PurchaseBatch, PkPurchaseBatch, FinishedGoodsStock)]


async def ditawarkan(c, jenis):
    r = await c.get('/api/actions/' + DAFTAR[jenis])
    assert r.status_code == 200, r.text
    return [x['value'] for x in r.json()]


KIRIM = [
    ('GABAH_KERING', 'gabah-masuk', dict(tujuan='tumpuk')),
    ('BERAS_PK', 'catat-pk-luar', dict(jenis_pk='ks', no_polisi='B UJI')),
    ('BERAS_MASUK', 'catat-produk-timbang-masuk', {}),
]


async def test_integrasi_mati_tiket_tidak_ditawarkan_dan_ditolak(pg, asal):
    ids = await siapkan(pg, asal)
    async with await masuk(pg, asal, 'masuk-mandiri') as c:
        for j in DAFTAR:
            assert ids[j] not in await ditawarkan(c, j)
        awal = await jumlah(pg)
        for j, pintu, isi in KIRIM:
            r = await c.post('/api/actions/' + pintu, json=dict(isi, timbangan_transaksi_id=ids[j]))
            assert 400 <= r.status_code < 500, (pintu, r.status_code, r.text)
            assert 'Penerimaan manual' in r.text, (pintu, r.text)
        assert await jumlah(pg) == awal
        async with pg() as db:
            assert set(await db.scalars(text('SELECT status_tiket FROM timbangan_transaksi'))) == {'TERBUKA'}
        menu = {a['id']: a for a in (await c.get('/api/actions/menu')).json()}
        for aksi in ('gabah_masuk', 'catat_pk_luar', 'catat_beras_timbang_masuk'):
            isian = next(f for f in menu[aksi]['fields'] if f['name'] == 'timbangan_transaksi_id')
            assert 'Penerimaan manual' in isian['kosong']
        # Halaman tiketnya tetap terbaca, hanya tidak bisa diterima lagi.
        assert (await c.get(f"/barang-masuk/{ids['BERAS_MASUK']}")).status_code == 200
        await terima(pg, c, asal['uid'], 'gabah')
        assert (await jumlah(pg))[0] == awal[0] + 1


async def test_integrasi_menyala_tiket_tetap_diterima(pg, asal):
    ids = await siapkan(pg, asal)
    async with await masuk(pg, asal, 'masuk-terhubung', integrasi=True) as c:
        for j in DAFTAR:
            assert ids[j] in await ditawarkan(c, j)
        awal = await jumlah(pg)
        r = await c.post('/api/actions/catat-produk-timbang-masuk',
                         json=dict(timbangan_transaksi_id=ids['BERAS_MASUK']))
        assert r.status_code == 200, r.text
        assert (await jumlah(pg))[2] == awal[2] + 1
        # Kiriman ulang sesudah integrasi mati: tetap "sudah diterima",
        # bukan disuruh mencatatnya sekali lagi secara manual.
        from tests.pg.test_keluar_mode_mandiri import sakelar
        await sakelar(pg, False)
        r = await c.post('/api/actions/catat-produk-timbang-masuk',
                         json=dict(timbangan_transaksi_id=ids['BERAS_MASUK']))
        assert r.status_code == 409 and 'sudah pernah diterima' in r.text
