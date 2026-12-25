"""Sakelar integrasi mati: Pengiriman selesai di PadiFlow tanpa tiket."""
import os
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text, update

from app.models import ActivityLog, OutgoingRecord, User
from app.services import barang_keluar as bk
from hmu_core import IntegrasiProdukPerusahaan
from tests.pg.formulir import cap_formulir
from tests.pg.test_barang_keluar import _perintah, _stok, _tiket, gudang
from tests.pg.test_kiriman_pelanggan import _buat, _data, _muat
from tests.pg.test_wajib_tiket_keluar import _klien, loaded, post, projection, snapshot

pytestmark = [pytest.mark.asyncio, pytest.mark.skipif(
    not os.getenv('HMU_COMPANY_ID'), reason='Memerlukan ruang perusahaan uji')]


async def sakelar(pg, aktif):
    async with pg() as db:
        await db.execute(update(IntegrasiProdukPerusahaan).values(aktif=aktif))
        await db.commit()


async def aksi(c, nama, **isi):
    return await c.post('/api/actions/' + nama, json=isi, headers={'X-CSRF-Token': cap_formulir(c)})


async def test_perintah_lama_seton_selesai_tanpa_tiket_dan_stok_tetap(pg, gudang):
    # Perintah dibuat dengan aturan lama (wajib tiket), lalu integrasi mati.
    async with await _klien(pg, gudang['adm'], 'mandiri-admin') as c:
        r = await loaded(pg, gudang, '1000')
        ditolak = await post(c, r)
        assert ditolak.status_code == 400 and 'Tautkan tiket' in ditolak.text
        async with pg() as db:
            aturan = (await db.execute(text('SELECT * FROM ticket_process_policy_snapshot'))).all()
        await sakelar(pg, False)
        d = await projection(pg, r)
        assert d['boleh_manual'] and d['halangan'] is None
        assert 'tidak aktif' in d['catatan_otomatis'] and 'Tanpa tiket' in d['tahap_pengiriman']['timbang']

        detail = await c.get(f'/barang-keluar/{r.rec.id}?rincian_perintah=1')
        assert detail.status_code == 200
        assert 'Isi nomor polisi' in detail.text and 'Pilih tiket armada' not in detail.text
        plat = await aksi(c, 'koreksi-plat-pengiriman', perintah=str(r.rec.id),
                          no_polisi='B 1234 UJ', alasan='Armada datang')
        assert plat.status_code == 200, plat.text

        stok = await _stok(pg, gudang)
        tutup = await post(c, r)
        assert tutup.status_code == 200, tutup.text
        assert (await post(c, r)).status_code in (400, 409)
        assert await _stok(pg, gudang) == stok
    async with pg() as db:
        rec = await db.get(OutgoingRecord, r.rec.id)
        assert rec.status == 'selesai' and rec.timbangan_transaksi_id is None and rec.no_polisi == 'B 1234 UJ'
        jejak = (await db.scalars(select(ActivityLog).where(ActivityLog.aksi == 'barang_keluar_verifikasi'))).all()
        assert len(jejak) == 1 and 'tanpa tiket timbang' in jejak[0].new_value
        assert 'Integrasi Pos Timbang tidak aktif' in jejak[0].alasan_perubahan
        # Riwayat kebijakan proses tidak ditulis ulang.
        assert (await db.execute(text('SELECT * FROM ticket_process_policy_snapshot'))).all() == aturan


async def test_kiriman_bersama_selesai_sekaligus_tanpa_tiket(pg, gudang):
    async with await _klien(pg, gudang['adm'], 'bersama-admin') as c:
        rs = await _buat(pg, gudang, await _data(pg, gudang, (18, 18)))
        await _muat(pg, gudang, rs)
        assert (await post(c, rs[0])).status_code == 400
        await sakelar(pg, False)
        assert (await post(c, rs[0])).status_code == 200
    async with pg() as db:
        assert all(r.status == 'selesai' for r in await db.scalars(select(OutgoingRecord)))
        assert await db.scalar(select(func.count()).select_from(ActivityLog)
            .where(ActivityLog.aksi == 'barang_keluar_verifikasi')) == 2


async def test_tiket_tidak_ditawarkan_atau_ditulis_saat_integrasi_mati(pg, gudang):
    async with await _klien(pg, gudang['adm'], 'tautan-admin') as c:
        r = await loaded(pg, gudang, '1000')
        tid = await _tiket(pg, 'KLR-MANDIRI', barang=1000, pembeli='Pembeli uji ambang')
        daftar = ['/api/actions/tiket-armada', '/api/actions/timbang-keluar-aktif']
        for url in daftar:
            assert str(tid) in [x['value'] for x in (await c.get(url, params={'induk': str(r.rec.id)})).json()]
        await sakelar(pg, False)
        for url in daftar:
            assert (await c.get(url, params={'induk': str(r.rec.id)})).json() == []
        async with pg() as db:
            tiket = (await db.execute(text('SELECT * FROM timbangan_transaksi'))).all()
        sebelum = await snapshot(pg)
        pilih = await aksi(c, 'pilih-tiket-armada', perintah=str(r.rec.id), tiket_armada=str(tid))
        assert pilih.status_code == 400 and 'tidak dapat ditautkan' in pilih.text
        assert (await post(c, r, tiket=str(tid))).status_code == 400
        assert await snapshot(pg) == sebelum
        async with pg() as db:
            assert (await db.execute(text('SELECT * FROM timbangan_transaksi'))).all() == tiket


async def test_tiket_terpasang_yang_belum_selesai_dapat_dilepas(pg, gudang):
    async with await _klien(pg, gudang['adm'], 'lepas-admin') as c:
        r = await loaded(pg, gudang, '1000')
        tid = await _tiket(pg, 'KLR-TERBUKA', barang=1000, pembeli='Pembeli uji ambang')
        async with pg() as db:
            await db.execute(text("UPDATE timbangan_transaksi SET status_tiket='TERBUKA' WHERE id=:i"), {'i': tid})
            (await db.get(OutgoingRecord, r.rec.id)).timbangan_transaksi_id = tid
            await db.commit()
        await sakelar(pg, False)
        assert 'lepas tiket armada' in (await projection(pg, r))['halangan']
        assert (await post(c, r)).status_code == 400
        async with pg() as db:
            dasar = (await bk.ringkasan_muat(db, await db.get(OutgoingRecord, r.rec.id)))['dasar']
        lepas = await aksi(c, 'lepas-tiket-armada', perintah=f'{r.rec.id}|{tid}|{dasar}', alasan='Integrasi mati')
        assert lepas.status_code == 200, lepas.text
        assert (await post(c, r)).status_code == 200


async def test_siklus_terikat_tiket_tidak_ditutup_tanpa_tiket(pg, gudang):
    from app.models.siklus_timbang import SiklusTimbang
    from app.services.siklus_timbang import company
    async with await _klien(pg, gudang['adm'], 'siklus-admin') as c:
        r = await loaded(pg, gudang, '1000')
        tid = await _tiket(pg, 'KLR-SIKLUS', barang=1000)
        async with pg() as db:
            db.add(SiklusTimbang(id=uuid4(), company_id=company(), perintah_id=r.rec.id, urutan=1,
                                 dibuat_oleh=gudang['op'], tiket_id=tid))
            await db.commit()
        await sakelar(pg, False)
        sebelum = await snapshot(pg)
        jawab = await post(c, r)
        assert jawab.status_code == 400 and 'siklus muat resmi' in jawab.text
        assert await snapshot(pg) == sebelum


async def test_teraflow_nonaktif_bukan_mode_mandiri(pg, gudang):
    """Gangguan produk saat sakelar masih aktif tidak melonggarkan tiket."""
    async with await _klien(pg, gudang['adm'], 'gangguan-admin') as c:
        r = await loaded(pg, gudang, '1000')
        async with pg() as db:
            await db.execute(text("UPDATE hmu_company_products SET aktif=false WHERE produk='teraflow'"))
            await db.commit()
        assert (await post(c, r)).status_code == 400
        assert not (await projection(pg, r))['boleh_manual']
