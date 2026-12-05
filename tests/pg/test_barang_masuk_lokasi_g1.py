"""Gudang sumber G1: paritas native, MVCC dan entry point Operator."""
from sqlalchemy import select, text
import pytest
import pytest_asyncio

from app.models import Dryer, DryingLot, DryingLotBatch, PurchaseBatch, User
from app.services import barang_masuk_daftar as bm
from tests.test_barang_masuk_lokasi_g1 import SUMBER_NATIVE, LOKASI_NATIVE
from tests.pg.test_barang_masuk_identitas_awal import normal, user_for
from tests.pg.test_barang_masuk_pencarian import seed
from tests.pg.test_konsolidasi_pekerjaan import lengkap, stok_lengkap, sosoh_jasa
from tests.pg.test_halaman_bertahap import _sidik
from tests.pg.test_tiket_antrean_produksi import _klien

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def lokasi(pg, lengkap):
    ids = await seed(pg, 40)
    async with pg() as db:
        actor = await db.scalar(select(User.id).order_by(User.id))
        dryers = {}
        for key in ('g1', 'g2'):
            d = Dryer(nama='Lokasi ' + key, warehouse_id=lengkap['gudang'][key], kapasitas_kg=10000)
            db.add(d)
            await db.flush()
            dryers[key] = d.id
        await db.execute(text('UPDATE purchase_batches SET warehouse_id=:g WHERE timbangan_transaksi_id=ANY(:ids)'), dict(g=lengkap['gudang']['g1'], ids=ids))
        configurations = [
            (0, lengkap['gudang']['g1'], dryers['g2']),
            (1, lengkap['gudang']['g2'], dryers['g1']),
            (2, None, dryers['g1']), (3, None, dryers['g2']),
            (4, None, None), (5, None, None), (6, None, None),
            (7, None, dryers['g1']), (8, lengkap['gudang']['g1'], None),
            (9, None, None),
        ]
        for i, wh, dryer in configurations:
            await db.execute(text('UPDATE purchase_batches SET warehouse_id=:w,dryer_id=:d WHERE timbangan_transaksi_id=:t'), dict(w=wh, d=dryer, t=ids[i]))
        for i, wh in [(4, 'g1'), (5, 'g2'), (7, 'g2')]:
            batch = await db.scalar(select(PurchaseBatch).where(PurchaseBatch.timbangan_transaksi_id == ids[i]))
            lot = DryingLot(kode_lot='LOKASI-G1-' + str(i), dryer_id=dryers[wh], created_by=actor, status='selesai')
            db.add(lot)
            await db.flush()
            db.add(DryingLotBatch(drying_lot_id=lot.id, purchase_batch_id=batch.id))
        await db.execute(text('UPDATE purchase_batches SET dibatalkan_pada=now() WHERE timbangan_transaksi_id=ANY(:ids)'), dict(ids=[ids[8], ids[9]]))
        await db.execute(text("UPDATE timbangan_transaksi SET arah='KELUAR' WHERE id=:id"), dict(id=ids[10]))
        await db.execute(text('UPDATE purchase_batches SET supplier_id=NULL,jasa_id=:j WHERE timbangan_transaksi_id=:id'), dict(j=lengkap['jasa_id'], id=ids[11]))
        await db.execute(text('UPDATE timbangan_transaksi SET jasa=true,pelanggan_id=:p,jasa_id=:j WHERE id=:id'), dict(p=lengkap['pelanggan_id'], j=lengkap['jasa_id'], id=ids[11]))
        await db.commit()
    return dict(lengkap, ids=ids, dryers=dryers)


def canonical_source(real):
    def source(g1, g2, terbatas=False):
        if g1 and not g2 and terbatas:
            return SUMBER_NATIVE + ' AND ' + LOKASI_NATIVE + '=:lokasi_id'
        return real(g1, g2, terbatas)
    return source


async def test_full_reader_same_snapshot_filters_counts_names_pages_roles(pg, lokasi, monkeypatch):
    real = bm.sumber_diterima
    clients = []
    cases = [{}, dict(batas=10), dict(batas=50), dict(batas=100), dict(halaman=2), dict(halaman=999),
             dict(cari='TB-CARI'), dict(cari='100%_Uji'), dict(cari='tidak cocok'),
             dict(pid=lokasi['pelanggan_id']), dict(pid=lokasi['lain']), dict(pemilik='jasa'),
             dict(pemilik='pabrik'), dict(gudang='g1'), dict(gudang='g2'),
             dict(jenis='gabah_kering'), dict(pemasok='tidak cocok')]
    try:
        roles = [(None, True, True, True)]
        for wh in ('g1', 'g2'):
            c, user = await user_for(pg, lokasi['gudang'][wh])
            clients.append(c)
            roles.append((user, wh == 'g1', wh == 'g2', False))
        before = await _sidik(pg)
        for user, g1, g2, admin in roles:
            for kw in cases:
                async with pg() as db:
                    await db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
                    monkeypatch.setattr(bm, 'sumber_diterima', canonical_source(real))
                    old = await bm.daftar(db, g1=g1, g2=g2, admin=admin, status='diterima', user=user, **kw)
                    monkeypatch.setattr(bm, 'sumber_diterima', real)
                    new = await bm.daftar(db, g1=g1, g2=g2, admin=admin, status='diterima', user=user, **kw)
                assert normal(new) == normal(old), (g1, g2, kw)
                assert len({r['id'] for r in new['riwayat']}) == len(new['riwayat'])
        assert await _sidik(pg) == before
    finally:
        monkeypatch.setattr(bm, 'sumber_diterima', real)
        for c in clients:
            await c.aclose()


async def test_committed_location_change_preserves_snapshot_then_refreshes(pg, lokasi):
    params = dict(lokasi_id=lokasi['gudang']['g1'])
    query = bm.sumber_diterima(True, False, True)
    tid = lokasi['ids'][0]
    async with pg() as reader:
        await reader.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
        before = (await reader.execute(text(query), params)).all()
        assert tid in {r.tid for r in before}
        async with pg() as writer:
            await writer.execute(text('UPDATE purchase_batches SET warehouse_id=NULL,dryer_id=:d WHERE timbangan_transaksi_id=:t'), dict(d=lokasi['dryers']['g2'], t=tid))
            await writer.commit()
        assert sorted((await reader.execute(text(query), params)).all()) == sorted(before)
    async with pg() as fresh:
        assert await fresh.scalar(text('SHOW transaction_isolation')) == 'read committed'
        for wh in ('g1', 'g2'):
            params = dict(lokasi_id=lokasi['gudang'][wh])
            actual = (await fresh.execute(text(query), params)).all()
            canonical = (await fresh.execute(text(SUMBER_NATIVE + ' AND ' + LOKASI_NATIVE + '=:lokasi_id'), params)).all()
            assert sorted(actual) == sorted(canonical)
            assert (tid in {r.tid for r in actual}) == (wh == 'g2')


@pytest.mark.parametrize('width', [390, 1280])
async def test_operator_browser_known_and_historical_rows(pg, lokasi, width):
    from playwright.async_api import expect
    from tests.pg import test_barang_masuk_bertahap_browser as browser
    async with await _klien(pg, role='operator', gudang_id=lokasi['gudang']['g1']) as c:
        async with pg() as db:
            user = await db.scalar(select(User).where(User.nama == 'Uji operator').order_by(User.id.desc()))
            expected = await bm.daftar(db, g1=True, g2=False, admin=False, status='diterima', user=user)
        before = await _sidik(pg)
        async with browser.peramban(c, width) as (page, transport):
            await page.goto(browser.BASE + '/kabar')
            if width < 900:
                await page.locator('#buka-laci').click()
            await page.locator('#laci a[href="/barang-masuk"]').click()
            root = page.locator('[data-bm-page]')
            await expect(root.locator('[data-bm-read-status]')).to_have_text('Daftar penerimaan selesai dibaca.')
            await page.locator('nav[aria-label="Bagian Barang Masuk"] a[href*="status=diterima"]').click()
            await expect(root).to_have_attribute('data-bm-status', 'diterima')
            await expect(root).to_have_attribute('data-bm-total', str(expected['jumlah']))
            await expect(root.locator('.masuk-baris')).to_have_count(20)
            assert await root.locator('.masuk-baris').evaluate_all('(rows)=>rows.map(r=>r.href)')
            await root.locator('[data-bm-size-form] select').select_option('10')
            await expect(root).to_have_attribute('data-bm-size', '10')
            await expect(root.locator('.masuk-baris')).to_have_count(10)
            if width > 650:
                await root.locator('[data-bm-next]').click()
                await expect(root).to_have_attribute('data-bm-page-number', '2')
                await expect(root.locator('.masuk-baris')).to_have_count(10)
            else:
                await root.locator('[data-bm-pagination]').scroll_into_view_if_needed()
                await expect(root.locator('.masuk-baris').nth(10)).to_be_visible()
            hrefs = await root.locator('.masuk-baris').evaluate_all('(rows)=>rows.map(r=>r.href)')
            assert len(hrefs) == len(set(hrefs))
            search = root.locator('[data-bm-search] input[name=cari]')
            await search.fill('TB-CARI-0000')
            await search.press('Enter')
            # Native menahan pemasangan saat isian masih difokuskan.
            await expect(root.locator('[data-bm-read-status]')).to_contain_text('Isian pilihan tetap dipertahankan')
            await expect(search).to_be_focused()
            await expect(search).to_have_value('TB-CARI-0000')
            await search.press('Tab')
            await expect(root).to_have_attribute('data-bm-total', '1')
            await expect(root.locator('.masuk-baris')).to_have_count(1)
            await page.go_back()
            await expect(root).to_have_attribute('data-bm-total', str(expected['jumlah']))
            await page.reload()
            await expect(root).to_have_attribute('data-bm-total', str(expected['jumlah']))
            assert not transport['posts'] and not transport['errors'], transport
        assert await _sidik(pg) == before
