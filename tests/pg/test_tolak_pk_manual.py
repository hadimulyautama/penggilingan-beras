"""PK luar ditolak TANPA tiket timbang, lewat HTTP.

Yang dijaga: penolakan tercatat sekali, tidak pernah jadi stok atau tagihan
mutu, terbaca lagi di Barang Masuk, dan formulir yang sama tidak bisa dipakai
untuk menerima sekaligus menolak.
"""
import asyncio
import os

import pytest
from bs4 import BeautifulSoup
from sqlalchemy import func, select

from app.models import (Jasa, Notification, Peristiwa, PkGudang2Intake, PkPurchaseBatch, PkRejection,
                        Supplier, User, Warehouse)
from hmu_identitas import peran as P
from tests.pg.test_diterima_manual import baca
from tests.pg.test_retur_supplier import asal, skema_retur_timbang, user  # noqa: F401
from tests.pg.test_retur_supplier_manual import _klien, cap_formulir, masuk

pytestmark = [pytest.mark.asyncio, pytest.mark.skipif(
    not os.getenv('HMU_COMPANY_ID'), reason='Memerlukan ruang perusahaan uji')]
TOLAK = '/api/actions/tolak-pk-manual'
TERIMA = '/api/actions/catat-penerimaan-manual-pk'


def _isi(huruf, **k):
    return {'nama_supplier': 'Pak Andi', 'no_polisi': 'W 1234 AB', 'alasan': 'Kadar air terlalu tinggi',
            'kunci_kiriman': 'silo-web-' + huruf * 32, **k}


async def jumlah(pg, *model):
    async with pg() as db:
        return [await db.scalar(select(func.count()).select_from(m)) for m in model]


@pytest.mark.parametrize('integrasi', [False, True])
async def test_ditolak_sekali_tanpa_stok_dan_terbaca_lagi(pg, asal, integrasi):
    async with await masuk(pg, asal, f'tolak-{integrasi}', integrasi=integrasi) as c:
        kembar = await asyncio.gather(*(c.post(TOLAK, json=_isi('a')) for _ in range(3)))
        assert [r.status_code for r in kembar] == [200] * 3, [r.text for r in kembar]
        assert len({r.json()['pesan'] for r in kembar}) == 1 and 'Pak Andi' in kembar[0].text
        assert await jumlah(pg, PkRejection, PkPurchaseBatch, PkGudang2Intake) == [1, 1, 0]
        async with pg() as db:
            b = (await db.scalars(select(PkPurchaseBatch))).one()
            t = (await db.scalars(select(PkRejection))).one()
            assert (b.status_batch, b.berat_total_kg, b.timbangan_transaksi_id, b.jenis_pk) == ('ditolak', None, None, None)
            assert b.warehouse_id and t.alasan == 'Kadar air terlalu tinggi'
            e = await db.get(Peristiwa, b.peristiwa_id)
            assert e.jenis == 'pk_luar_ditolak' and e.muatan['alasan'] == t.alasan
            n = (await db.scalars(select(Notification).where(Notification.tipe == 'pk_luar_ditolak'))).one()
            from app.services.kabar import tujuan
            assert await tujuan(db, await db.get(User, asal['uid']), n) == f'/barang-masuk/manual/{e.id}'

        # Formulir yang sama tidak boleh menerima yang sudah ditolak, dan sebaliknya.
        terima = await c.post(TERIMA, json={**_isi('a'), 'berat_kg': 900, 'jenis_pk': 'ks'})
        assert terima.status_code == 400 and 'menolak PK' in terima.text
        ok = await c.post(TERIMA, json={**_isi('b'), 'berat_kg': 900, 'jenis_pk': 'ks'})
        assert ok.status_code == 200, ok.text
        balik = await c.post(TOLAK, json=_isi('b'))
        assert balik.status_code == 400 and 'menerima PK' in balik.text
        assert await jumlah(pg, PkRejection, PkPurchaseBatch, PkGudang2Intake) == [1, 2, 1]

        baris = next(x for x in (await baca(pg, jenis='pk'))['riwayat'] if x.get('eid') == e.id)
        assert baris['berat_diterima'] is None and baris['keterangan_berat'] == 'Tidak diterima'
        r = await c.get('/barang-masuk?jenis=pk')
        assert r.status_code == 200 and 'Ditolak · Tanpa tiket' in r.text
        r = await c.get(f'/barang-masuk/manual/{e.id}')
        assert r.status_code == 200, r.text[:300]
        for kata in ('Penolakan tercatat', t.kode, t.alasan, 'Detail penolakan', 'Tidak ditimbang', 'tidak masuk stok'):
            assert kata in r.text, kata
        isi = BeautifulSoup(r.text, 'html.parser').select_one('main.penerimaan-detail').get_text()
        assert 'Milik pabrik' not in isi and 'Pemilik' not in isi
        assert f'/manual/{e.id}/retur-supplier' not in r.text and 'QC penerimaan' not in r.text
        assert (await c.get(f'/barang-masuk/manual/{e.id}/retur-supplier')).status_code != 200
        assert b.kode_batch not in (await c.get('/barang-masuk/manual')).text
        assert b.kode_batch not in (await c.get('/api/actions/pk-luar-qc')).text


async def test_titipan_ditolak_tidak_jadi_barang_dibawa(pg, asal):
    from app.services.jasa import rekap_barang_jasa
    from tests.pg.kontak import pelanggan_kledo
    async with pg() as db:
        p = pelanggan_kledo(nama_pelanggan='Bu Sari', status='aktif')
        db.add(p)
        await db.commit()
        pid = p.id
    pemasok, = await jumlah(pg, Supplier)
    async with await masuk(pg, asal, 'tolak-titip') as c:
        isi = _isi('c', pemilik=f'pelanggan:{pid}', berat_kg=700)
        del isi['nama_supplier']
        for _ in range(2):
            r = await c.post(TOLAK, json=isi)
            assert r.status_code == 200, r.text
        async with pg() as db:
            j = (await db.scalars(select(Jasa))).one()
            assert (await rekap_barang_jasa(db, j.id))['masuk_kg'] == 0
        assert await jumlah(pg, Supplier, PkRejection, PkGudang2Intake) == [pemasok, 1, 0]
        r = await c.post(TOLAK, json={**isi, 'pemilik': f'jasa:{j.id}', 'kunci_kiriman': 'silo-web-' + 'd' * 32})
        assert r.status_code == 200 and j.kode in r.text, r.text
        assert await jumlah(pg, Jasa, PkRejection) == [1, 2]


async def test_isian_salah_dan_operator_ditolak(pg, asal):
    async with await masuk(pg, asal, 'tolak-salah') as c:
        for salah in ({'alasan': ' '}, {'no_polisi': ' '}, {'nama_supplier': ' '}, {'nama_supplier': None},
                      {'pemilik': 'pelanggan:1'}, {'berat_kg': 0}, {'alasan': 'x' * 256},
                      {'nama_supplier': None, 'pemilik': 'jasa:999999'}, {'kunci_kiriman': 'pendek'}):
            r = await c.post(TOLAK, json={**_isi('e'), **salah})
            assert r.status_code in (400, 422), (salah, r.text)
        assert (await c.post(TOLAK, json={**_isi('e'), 'warehouse_id': 999999})).status_code == 403
        assert await jumlah(pg, PkRejection, PkPurchaseBatch) == [0, 0]
        async with pg() as db:
            op = User(nama='Operator Uji', role=P.OPERATOR, status='aktif',
                      default_warehouse_id=await db.scalar(select(Warehouse.id).where(Warehouse.kode_fungsi == 'g2')))
            db.add(op)
            await db.commit()
        async with await _klien(pg, op.id, 'tolak-operator', mode='operator') as o:
            o.headers['X-CSRF-Token'] = cap_formulir(o)
            assert (await o.post(TOLAK, json=_isi('f'))).status_code == 403
    assert await jumlah(pg, PkRejection) == [0]
