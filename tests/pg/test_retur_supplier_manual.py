"""Retur ke Supplier untuk barang yang diterima TANPA tiket timbang.

Yang dijaga: tiap jenis barang bisa kembali ke pemasoknya, stoknya berkurang
tepat sekali, dan aturan tiket tetap berlaku selama integrasi menyala.
"""
import os
import re
from decimal import Decimal as D
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.models import (ActivityLog, KemasanTara, Peristiwa, ProductSku,
                        PurchaseBatch, User)
from app.models.retur_supplier import (AsalManual, ReturSupplier, ReturSupplierItem,
                                       ReturSupplierKeluar)
from app.penggilingan.inventory.finished_goods import (hitung_stok_byproduct_curah,
                                                       hitung_stok_byproduct_total)
from app.services import retur_supplier as s, retur_supplier_selesai as f
from app.services.retur_supplier_detail import kontrak
from hmu_identitas import peran as P
from tests.pg.formulir import cap_formulir
from tests.pg.test_keluar_mode_mandiri import sakelar
from tests.pg.test_retur_supplier import asal, skema_retur_timbang, tiket, user  # noqa: F401
from tests.pg.test_wajib_tiket_keluar import _klien

pytestmark = [pytest.mark.asyncio, pytest.mark.skipif(
    not os.getenv('HMU_COMPANY_ID'), reason='Memerlukan ruang perusahaan uji')]

KIRIM = {
    'gabah': ('gabah', dict(kondisi_gabah='kering', no_polisi_truk='W 1234 AB')),
    'pk': ('pk', dict(jenis_pk='ks', no_polisi='W 1234 AB')),
    'beras': ('produk', dict(no_polisi='W 1234 AB')),
    'broken': ('produk', dict(jenis='broken', no_polisi='W 1234 AB')),
    'bekatul': ('produk', dict(jenis='bekatul', no_polisi='W 1234 AB')),
    'menir': ('produk', dict(jenis='menir', no_polisi='W 1234 AB')),
}
SAMPING = ('broken', 'bekatul', 'menir')


async def terima(pg, c, uid, jenis, **lain):
    """Penerimaan manual lewat pintu aslinya; kembali id jejaknya."""
    pintu, isi = KIRIM[jenis]
    isi = dict(isi, nama_supplier='Pak Andi', berat_kg=998, kunci_kiriman='silo-web-' + uuid4().hex, **lain)
    if jenis == 'beras':
        menu = {a['id']: a for a in (await c.get('/api/actions/menu')).json()}
        isi['spesifikasi_beras'] = next(x for x in menu['catat_penerimaan_manual_beras']['fields']
                                        if x['name'] == 'spesifikasi_beras')['bawaan']
    r = await c.post('/api/actions/catat-penerimaan-manual-' + pintu, json=isi)
    assert r.status_code == 200, r.text
    async with pg() as db:
        return await db.scalar(select(func.max(ActivityLog.id)).where(ActivityLog.changed_by == uid))


async def masuk(pg, x, nama, *, integrasi=False):
    c = await _klien(pg, x['uid'], nama)
    c.headers['X-CSRF-Token'] = cap_formulir(c)
    await sakelar(pg, integrasi)
    return c


async def penerima_lain(pg):
    async with pg() as db:
        orang = User(nama='Admin Penerima', role=P.ADMIN, status='aktif')
        db.add(orang)
        await db.commit()
    c = await _klien(pg, orang.id, 'penerima-manual')
    c.headers['X-CSRF-Token'] = cap_formulir(c)
    return orang.id, c


async def nomor(pg):
    async with pg() as db:
        # PK menulis peristiwa kedua untuk penempatannya di tumpukan.
        return await db.scalar(select(func.max(Peristiwa.id)).where(
            Peristiwa.jenis.in_(('gabah_masuk', 'pk_luar_masuk', 'produk_masuk_manual'))))


async def ajukan(c, eid, jumlah, *, kunci=None):
    alamat = f'/barang-masuk/manual/{eid}/retur-supplier'
    layar = await c.get(alamat)
    assert layar.status_code == 200, layar.text[:400]
    assert f'data-alamat="{alamat}"' in layar.text and 'Penerimaan manual' in layar.text
    [sumber] = re.findall(r'data-rsp-item="([^"]+)"', layar.text)
    isi = dict(jumlah=[dict(kunci=sumber, jumlah=jumlah)], alasan='Mutu tidak sesuai', catatan='')
    cek = await c.post(alamat + '/periksa', json=isi)
    assert cek.status_code == 200, cek.text
    isi.update(kunci=kunci or uuid4().hex, dasar=cek.json()['dasar'])
    hasil = [await c.post(alamat + '/simpan', json=isi) for _ in range(2)]
    assert [r.status_code for r in hasil] == [200, 200], hasil[0].text
    assert hasil[0].json() == hasil[1].json()
    status = await c.get(f"{alamat}/status?kunci={isi['kunci']}")
    assert status.json()['alamat'] == hasil[0].json()['alamat']
    return int(hasil[0].json()['alamat'].rsplit('/', 1)[1])


@pytest.mark.parametrize('jenis', list(KIRIM))
async def test_semua_jenis_keluar_sekali_tanpa_tiket(pg, asal, jenis):
    async with await masuk(pg, asal, 'retur-manual') as c:
        # Dicatat Admin lain: tombol Batalkan miliknya masih menunjuk truk ini
        # walau returnya sudah diajukan orang lain.
        uid, pencatat = await penerima_lain(pg)
        log_id = await terima(pg, pencatat, uid, jenis)
        eid = await nomor(pg)
        daftar = await c.get('/barang-masuk/manual')
        assert daftar.status_code == 200 and f'/barang-masuk/manual/{eid}/retur-supplier' in daftar.text
        assert 'PAK ANDI' in daftar.text.upper()
        rid = await ajukan(c, eid, '5')

        # Selama diretur, penerimaannya tak boleh ditarik dari bawahnya.
        tolak = await pencatat.post('/api/actions/undo', json={'lingkup': f'saya:{log_id}'})
        assert tolak.status_code == 400 and 'Retur ke Supplier' in tolak.text, tolak.text

        async with pg() as db:
            rec = await db.get(ReturSupplier, rid)
            assert (rec.penerimaan_tiket_id, rec.penerimaan_peristiwa_id) == (None, eid)
            item = await db.scalar(select(ReturSupplierItem))
            assert item.kunci_sumber.split(':')[0] == ('broken' if jenis in SAMPING else jenis)
            if jenis == 'beras':
                sku = await db.get(ProductSku, item.product_sku_id)
                ada = await db.scalar(select(KemasanTara).where(
                    KemasanTara.packaging_material_id == sku.packaging_material_id,
                    KemasanTara.package_size_id == sku.package_size_id))
                if ada is None:
                    db.add(KemasanTara(packaging_material_id=sku.packaging_material_id,
                                       package_size_id=sku.package_size_id, tara_per_karung_kg=D('.1')))
                elif not ada.tara_per_karung_kg:
                    ada.tara_per_karung_kg = D('.1')
                await db.commit()

        alamat = f'/retur-supplier/{rid}'
        for url in (alamat, alamat + '/penyelesaian'):
            layar = await c.get(url)
            assert layar.status_code == 200, layar.text[:400]
            assert 'Hubungkan tiket' not in layar.text and '/None' not in layar.text
        cek = await c.post(alamat + '/penyelesaian/periksa',
                           json=dict(jumlah=[dict(item_id=item.id, jumlah='5')], alasan=''))
        assert cek.status_code == 200 and cek.json()['status'] == 'terverifikasi_lokal', cek.text
        for _ in range(2):
            keluar = await c.post(alamat + '/penyelesaian/keluar',
                                  json=dict(dasar=cek.json()['dasar'], konfirmasi=True))
            assert keluar.status_code == 200, keluar.text

        async with pg() as db:
            assert await db.scalar(select(func.count()).select_from(ReturSupplierKeluar)) == 1
            _, [sisa] = await s.siapkan(db, AsalManual(eid), user(asal))
            assert D(sisa['stok_kg']) == (D('748.5') if jenis == 'beras' else 993)
            if jenis in SAMPING:
                # Kartu stok dan pilihan barang keluar membaca rumus lain.
                assert await hitung_stok_byproduct_total(db, jenis) == 993
                assert await hitung_stok_byproduct_curah(db, jenis) == 993
        for url in ('/riwayat-retur-supplier', f'/riwayat-retur-supplier/{rid}',
                    f'/retur-supplier/{rid}/tindakan?jenis=jumlah', '/barang-masuk/manual?q=pak'):
            layar = await c.get(url)
            assert layar.status_code == 200, (url, layar.text[:400])
            assert '/barang-masuk/None' not in layar.text and '=None' not in layar.text, url
        assert rec.kode in layar.text
        tolak = await pencatat.post('/api/actions/undo', json={'lingkup': f'saya:{log_id}'})
        assert tolak.status_code == 400 and 'Retur ke Supplier' in tolak.text, tolak.text
        await pencatat.aclose()

        # Salah ketik jumlahnya masih bisa dibetulkan: yang tertulis selisihnya.
        async with pg() as db:
            from app.services import retur_supplier_koreksi as k
            isi = dict(identitas=rid, kunci=uuid4().hex, jenis='jumlah', alasan='Salah hitung',
                       jumlah=[dict(item_id=item.id, jumlah='3')], konfirmasi=True)
            snap = await k.periksa(db, user=user(asal), **isi)
            await k.simpan(db, user=user(asal), identitas=rid, kunci=isi['kunci'],
                           dasar=snap['dasar'], konfirmasi=True)
            await db.commit()
            _, [sisa] = await s.siapkan(db, AsalManual(eid), user(asal))
            assert D(sisa['stok_kg']) == (D('848.3') if jenis == 'beras' else 995)


async def test_integrasi_menyala_tetap_menuntut_tiket_retur(pg, asal):
    async with await masuk(pg, asal, 'retur-manual-tiket', integrasi=True) as c:
        await terima(pg, c, asal['uid'], 'broken')
        eid = await nomor(pg)
        rid = await ajukan(c, eid, '100')
        layar = await c.get(f'/retur-supplier/{rid}')
        assert 'Hubungkan tiket' in layar.text
        async with pg() as db:
            pemasok = await db.scalar(select(ReturSupplier.supplier_id))
            item = await db.scalar(select(ReturSupplierItem.id))
            with pytest.raises(ValueError, match='Hubungkan tiket'):
                await f.periksa(db, identitas=rid, user=user(asal), jumlah=[dict(item_id=item, jumlah='100')])
            await db.rollback()
            lain = await tiket(db, asal['sid'], 'RETUR_SUPPLIER', 'RETUR_KELUAR')
            cocok = await tiket(db, pemasok, 'RETUR_SUPPLIER', 'RETUR_KELUAR')
            await db.commit()
        assert (await c.post(f'/retur-supplier/{rid}/tiket', json=dict(tiket_id=lain))).status_code == 409
        assert (await c.post(f'/retur-supplier/{rid}/tiket', json=dict(tiket_id=cocok))).status_code == 200
        async with pg() as db:
            # TeraFlow membaca kontrak ini di halaman tiketnya.
            isi = (await kontrak(db, cocok, user(asal)))['pengajuan']
            assert isi['penerimaan_tiket_id'] is None and isi['penerimaan'] == f'MANUAL-{eid}'


async def test_asal_yang_bukan_pembelian_manual_ditolak(pg, asal):
    from tests.pg.kontak import pelanggan_kledo
    async with await masuk(pg, asal, 'retur-manual-tolak') as c:
        async with pg() as db:
            p = pelanggan_kledo(nama_pelanggan='Pak Budi', status='aktif')
            db.add(p)
            await db.commit()
        r = await c.post('/api/actions/catat-penerimaan-manual-jasa', json=dict(
            pemilik=f'pelanggan:{p.id}', barang='samping:broken', berat_kg=500, no_polisi='W 1 A',
            kunci_kiriman='silo-web-' + uuid4().hex))
        assert r.status_code == 200, r.text
        titipan = await nomor(pg)
        jawab = await c.get(f'/barang-masuk/manual/{titipan}/retur-supplier')
        assert jawab.status_code == 409 and 'titipan' in jawab.text

        log_id = await terima(pg, c, asal['uid'], 'broken')
        batal = await nomor(pg)
        assert (await c.post('/api/actions/undo', json={'lingkup': f'saya:{log_id}'})).status_code == 200
        jawab = await c.get(f'/barang-masuk/manual/{batal}/retur-supplier')
        assert jawab.status_code == 409 and 'dibatalkan' in jawab.text

        # Batch bertiket juga lahir dari peristiwa; pintunya tetap tiketnya.
        await terima(pg, c, asal['uid'], 'gabah')
        gabah = await nomor(pg)
        async with pg() as db:
            b = await db.scalar(select(PurchaseBatch).where(PurchaseBatch.peristiwa_id == gabah))
            b.timbangan_transaksi_id = await tiket(db, b.supplier_id, 'GABAH_KERING')
            await db.commit()
        jawab = await c.get(f'/barang-masuk/manual/{gabah}/retur-supplier')
        assert jawab.status_code == 409 and 'memiliki tiket' in jawab.text
        assert (await c.get('/barang-masuk/manual/999999/retur-supplier')).status_code == 409
        daftar = (await c.get('/barang-masuk/manual')).text
        for eid in (titipan, batal, gabah):
            assert f'/barang-masuk/manual/{eid}/' not in daftar
