"""Bundled reads use real PostgreSQL, native owner rules and isolated fixtures."""
import asyncio
import json
import os
from contextlib import contextmanager
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import event, select, text

from app import performa
from app.database import now_local
from app.models import Jasa, PurchaseBatch, Silo, SiloStorage, Supplier, User
from app.services import berjalan, pemilik_silo_baca as batch
from hmu_identitas.ruang_data import RuangData, RuangDataTidakCocok
from tests.pg.test_konsolidasi_pekerjaan import lengkap, stok_lengkap, sosoh_jasa
from tests.pg.test_ruang_perusahaan import siapkan, aktifkan, konfigurasi, B
from tests.pg.test_tiket_antrean_produksi import _klien, _tiket
from tests.pg.test_halaman_bertahap import _sidik

pytestmark = pytest.mark.asyncio


@contextmanager
def request_scope(allowed=True):
    token = performa._konteks.set(dict(memo={}, sql=0, boleh_memo=allowed))
    try:
        yield
    finally:
        performa._konteks.reset(token)


@contextmanager
def queries(pg):
    statements = []
    def before(conn, cursor, sql, params, ctx, many):
        statements.append(sql)
    engine = pg.kw['bind'].sync_engine
    event.listen(engine, 'before_cursor_execute', before)
    try:
        yield statements
    finally:
        event.remove(engine, 'before_cursor_execute', before)


def owner_counts(sql):
    return dict(total=len(sql), native=sum(s.startswith('SELECT DISTINCT silo_storage.jasa_id') for s in sql),
                bundle=sum(s.startswith('SELECT DISTINCT silo_storage.silo_id') for s in sql),
                probe=sum('pg_current_wal_insert_lsn' in s for s in sql),
                savepoint=sum(s.startswith(('SAVEPOINT ', 'RELEASE SAVEPOINT ')) for s in sql))


@pytest_asyncio.fixture
async def world(pg, lengkap, monkeypatch):
    async with pg() as db:
        uid = await db.scalar(select(User.id).order_by(User.id))
        sup = await db.scalar(select(Supplier.id).order_by(Supplier.id))
        if sup is None:
            row = Supplier(nama_supplier='Supplier bundel sintetis'); db.add(row); await db.flush(); sup = row.id
        same = Jasa(kode='JAS-BUNDLE-SAME', pelanggan_id=lengkap['pelanggan_id'])
        other = Jasa(kode='JAS-BUNDLE-OTHER', pelanggan_id=lengkap['lain'])
        db.add_all([same, other]); await db.flush()
        silos = []
        for i in range(5):
            row = Silo(nama_silo=f'OWNER-BUNDLE-{i}', warehouse_id=lengkap['gudang']['g1' if i < 4 else 'g2'])
            db.add(row); await db.flush(); silos.append(row.id)
        rows = []
        for i, (sid, owner) in enumerate([(silos[0], None), (silos[1], lengkap['jasa_id']), (silos[1], same.id), (silos[2], other.id), (silos[4], other.id)]):
            now = now_local()
            pb = PurchaseBatch(kode_batch=f'PB-OWNER-BUNDLE-{i}', supplier_id=sup if owner is None else None,
                jasa_id=owner, berat_total_kg=1000, kondisi_gabah='kering', tanggal_pembelian=now.date(),
                waktu_pembelian=now, input_by=uid, status_batch='di_silo', sumber_berat='timbangan',
                warehouse_id=lengkap['gudang']['g1' if sid != silos[4] else 'g2'])
            db.add(pb); await db.flush()
            row = SiloStorage(silo_id=sid, purchase_batch_id=pb.id, tipe_masuk='langsung_kering',
                jasa_id=owner, tanggal_masuk=now, input_by=uid, status='terisi')
            db.add(row); await db.flush(); rows.append(row.id)
        for i in range(10):
            await _tiket(db, f'BUNDLE-PENDING-{i}', 'GABAH_KERING')
        await db.commit()
        result = dict(lengkap, silos=silos, storage=rows, same=same.id, other=other.id)
    ruang = await siapkan(pg); await aktifkan(pg, ruang); konfigurasi(monkeypatch, ruang)
    performa.lupakan_cache()
    return dict(result, ruang=ruang)


async def test_native_rules_28_cases_and_scope(pg, world):
    ids = world['silos'][:4]
    cases = [(None, None), (world['jasa_id'], None), (world['same'], None), (world['other'], None)]
    cases += [(None, dict(jasa=True, pelanggan_id=pid, jasa_id=None, pihak_nama='Bu Sri')) for pid in (world['pelanggan_id'], world['lain'], None)]
    async with pg() as db:
        expected = [await berjalan._pemilik_silo(db, sid, owner, tiket=ticket) for sid in ids for owner, ticket in cases]
        @batch.selama_penyusunan
        async def read(db):
            await batch.siapkan(db, ids)
            assert set(batch._aktif.get().owners[ids[0]]) == {None}
            assert batch._aktif.get().owners[ids[3]] == ()
            assert world['silos'][4] not in batch._aktif.get().loaded
            return [await berjalan._pemilik_silo(db, sid, owner, tiket=ticket) for sid in ids for owner, ticket in cases]
        with request_scope(), queries(pg) as sql:
            assert await read(db) == expected
        assert owner_counts(sql)['native'] == 0
        assert owner_counts(sql)['bundle'] == 1
        assert owner_counts(sql)['probe'] == 2
        assert batch._aktif.get() is None


async def test_actual_builder_and_http_parity(pg, world, monkeypatch):
    # Native baseline differs only by disabling the neutral bundle probe.
    real = batch._penanda
    async def native(db): return None
    async with await _klien(pg, role='operator', gudang_id=world['gudang']['g1']) as client:
        fingerprint = await _sidik(pg)
        outputs = []; counts = []
        for probe in (native, real):
            monkeypatch.setattr(batch, '_penanda', probe); performa.lupakan_cache()
            with queries(pg) as sql:
                response = await client.get('/barang-masuk?status=diterima', headers={'X-Barang-Masuk-Cari': '1'})
            assert response.status_code == 200
            outputs.append(response.content); counts.append(owner_counts(sql))
        assert outputs[0] == outputs[1]
        assert counts[1]['bundle'] == 1 and counts[1]['native'] < counts[0]['native']
        assert counts[1]['total'] < counts[0]['total']
        assert await _sidik(pg) == fingerprint
    Path(os.environ['DETAIL_OUT'], 'OWNER-BUNDLE-HTTP.json').write_text(json.dumps(dict(
        source=os.environ['RAILWAY_GIT_COMMIT_SHA'], baseline=counts[0], candidate=counts[1],
        html_identical=True, fingerprint_unchanged=True, synthetic=True), indent=2))


@pytest.mark.parametrize('change', ['empty', 'owner'])
async def test_external_commit_discards_bundle_and_request_memo(pg, world, change):
    sid = world['silos'][0]; calls = 0
    @performa.baca_sekali
    async def memo(db): return await batch.baca(db, sid)
    @batch.selama_penyusunan
    async def read(db):
        nonlocal calls
        calls += 1; await batch.siapkan(db, [sid]); values = await memo(db)
        if calls == 1:
            async with pg() as writer:
                if change == 'empty':
                    await writer.execute(text("UPDATE silo_storage SET status='kosong' WHERE id=:i"), {'i': world['storage'][0]})
                else:
                    # Synthetic race only: update both linked ownership rows
                    # in the same commit, retaining FK/ownership constraints.
                    params = {'i': world['storage'][0], 'j': world['other']}
                    await writer.execute(text('UPDATE purchase_batches SET supplier_id=NULL,jasa_id=:j '
                        'WHERE id=(SELECT purchase_batch_id FROM silo_storage WHERE id=:i)'), params)
                    await writer.execute(text('UPDATE silo_storage SET jasa_id=:j WHERE id=:i'), params)
                await writer.commit()
        return values
    async with pg() as db:
        assert await db.scalar(text('SHOW transaction_isolation')) == 'read committed'
        with request_scope(): assert await read(db) == ([] if change == 'empty' else [world['other']])
        assert calls == 2 and batch._aktif.get() is None


async def test_unrelated_commit_checks_owners_without_rebuilding_cards(pg, world):
    sid=world['silos'][0];calls=0
    @batch.selama_penyusunan
    async def read(db):
        nonlocal calls
        calls+=1
        await batch.siapkan(db,[sid])
        value=await batch.baca(db,sid)
        async with pg() as writer:
            await writer.execute(text("INSERT INTO setelan_pabrik(kunci,nilai) VALUES ('fixture_owner_noise',:v) "
                "ON CONFLICT(kunci) DO UPDATE SET nilai=excluded.nilai"),{'v':str(calls)})
            await writer.commit()
        return value
    async with pg() as db:
        with request_scope(),queries(pg) as sql:
            assert await read(db)==[None]
        assert calls==1
        assert owner_counts(sql)['native']==0
        assert owner_counts(sql)['bundle']==2  # initial bundle + fresh verification
    assert batch._aktif.get() is None


async def test_failed_owner_verification_falls_back_without_poisoning_transaction(pg,world,monkeypatch):
    sid=world['silos'][0];calls=0
    async with pg() as db:
        conn=await db.connection();original=type(conn).execute;fail=[False]
        async def execute(self,stmt,*a,**kw):
            if self is conn and fail[0] and str(stmt).startswith('SELECT DISTINCT silo_storage.silo_id'):
                fail[0]=False
                return await original(self,text('SELECT missing_owner_verification_column'))
            return await original(self,stmt,*a,**kw)
        monkeypatch.setattr(type(conn),'execute',execute)
        @batch.selama_penyusunan
        async def read(db):
            nonlocal calls
            calls+=1;await batch.siapkan(db,[sid]);value=await batch.baca(db,sid)
            if calls==1:
                async with pg() as writer:
                    await writer.execute(text("INSERT INTO setelan_pabrik(kunci,nilai) VALUES ('fixture_owner_failed_probe','x')"))
                    await writer.commit()
                fail[0]=True
            return value
        with request_scope():assert await read(db)==[None]
        assert calls==2 and batch._aktif.get() is None
        assert await db.scalar(text('SELECT 42'))==42


async def test_next_request_and_other_session_do_not_reuse(pg, world):
    sid = world['silos'][0]
    @batch.selama_penyusunan
    async def read(db):
        await batch.siapkan(db, [sid]); return await batch.baca(db, sid)
    async with pg() as db:
        with request_scope(): assert await read(db) == [None]
    async with pg() as db:
        await db.execute(text("UPDATE silo_storage SET status='kosong' WHERE id=:i"), {'i': world['storage'][0]}); await db.commit()
    async with pg() as db:
        with request_scope(): assert await read(db) == []
    # Same tenant + colliding session identity still requires a native read.
    @batch.selama_penyusunan
    async def other_session(db):
        await batch.siapkan(db, [sid])
        async with pg() as other:
            with queries(pg) as sql: result = await batch.baca(other, sid)
            assert owner_counts(sql)['native'] == 1
        return result
    async with pg() as db:
        with request_scope(): assert await other_session(db) == []


@pytest.mark.parametrize('mode', ['post', 'worker', 'dirty', 'unknown'])
async def test_fallback_never_reuses_bundle(pg, world, monkeypatch, mode):
    sid = world['silos'][0]
    if mode == 'unknown':
        async def unavailable(db): return None
        monkeypatch.setattr(batch, '_penanda', unavailable)
    @batch.selama_penyusunan
    async def read(db):
        await batch.siapkan(db, [sid]); return await batch.baca(db, sid)
    async with pg() as db:
        if mode == 'dirty':
            obj = await db.get(Silo, sid); obj.nama_silo += ' belum disimpan'
        with request_scope(mode != 'post'):
            token = performa._konteks.set(None) if mode == 'worker' else None
            try:
                with db.no_autoflush, queries(pg) as sql: assert await read(db) == [None]
            finally:
                if token is not None: performa._konteks.reset(token)
        assert owner_counts(sql)['native'] == 1 and owner_counts(sql)['bundle'] == 0
        await db.rollback()


async def test_failed_probe_savepoint_preserves_transaction(pg, world, monkeypatch):
    # A query failure occurs inside the real probe savepoint, then native read works.
    async with pg() as db:
        conn = await db.connection(); original = type(conn).execute
        async def execute(self, stmt, *a, **kw):
            if self is conn and 'pg_current_wal_insert_lsn' in str(stmt):
                return await original(self, text('SELECT missing_column_bundle_fixture'))
            return await original(self, stmt, *a, **kw)
        monkeypatch.setattr(type(conn), 'execute', execute)
        with request_scope():
            assert await batch._penanda(db) is None
            assert await batch.baca(db, world['silos'][0]) == [None]
        assert await db.scalar(text('SELECT 42')) == 42


async def test_changed_namespace_fails_closed(pg, world, monkeypatch):
    @batch.selama_penyusunan
    async def read(db):
        await batch.siapkan(db, [world['silos'][0]])
        konfigurasi(monkeypatch, RuangData(world['ruang'].company_id + 1, B))
        return await batch.baca(db, world['silos'][0])
    async with pg() as db:
        with request_scope(), pytest.raises(RuangDataTidakCocok): await read(db)
    assert batch._aktif.get() is None


async def test_two_tenant_databases_with_colliding_silo_ids(monkeypatch):
    from uuid import uuid4
    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from hmu_identitas.ruang_data import pasang_pagar
    from tests.pg.conftest import _url
    # Existing conftest rejects non-loopback and non-uji_ database URLs.
    url = make_url(_url())
    admin = create_async_engine(url, isolation_level='AUTOCOMMIT')
    names = ['uji_owner_bundle_' + uuid4().hex[:12] for _ in range(2)]
    engines = []
    try:
        async with admin.connect() as conn:
            for name in names: await conn.execute(text('CREATE DATABASE ' + name))
        for i, name in enumerate(names):
            engine = create_async_engine(url.set(database=name), pool_size=1, max_overflow=0)
            engines.append(engine)
            ruang = RuangData(71 + i, 'd1d1241a-a329-464a-919e-4f2a65601bc8' if i == 0 else B)
            async with engine.begin() as conn:
                await conn.execute(text('CREATE TABLE setelan_pabrik(kunci text PRIMARY KEY, nilai text NOT NULL)'))
                await conn.execute(text('CREATE TABLE silo_storage(silo_id int, jasa_id int, status text)'))
                await conn.execute(text("INSERT INTO setelan_pabrik VALUES ('ruang_data_perusahaan',:v)"),
                                   {'v': json.dumps(dict(ruang.klaim(), sesi_lama_sampai=0))})
                await conn.execute(text("INSERT INTO silo_storage VALUES (1,:o,'terisi')"), {'o': 700 + i})
            konfigurasi(monkeypatch, ruang); pasang_pagar(engine, wajib=True)
        for _ in range(2):
            for i, engine in enumerate(engines):
                konfigurasi(monkeypatch, RuangData(71 + i, 'd1d1241a-a329-464a-919e-4f2a65601bc8' if i == 0 else B))
                @batch.selama_penyusunan
                async def read(db):
                    await batch.siapkan(db, [1]); return await batch.baca(db, 1)
                async with async_sessionmaker(engine)() as db:
                    with request_scope(): assert await read(db) == [700 + i]
        # Wrong configured tenant on the first database fails at the probe;
        # no ID-keyed cache may bypass this even after pooled connections reuse.
        konfigurasi(monkeypatch, RuangData(72, B))
        async with async_sessionmaker(engines[0])() as db:
            with request_scope(), pytest.raises(RuangDataTidakCocok): await read(db)
    finally:
        for engine in engines: await engine.dispose()
        async with admin.connect() as conn:
            for name in names: await conn.execute(text('DROP DATABASE IF EXISTS ' + name + ' WITH (FORCE)'))
        await admin.dispose()


@pytest.mark.parametrize('width', [390, 1280])
async def test_operator_browser(pg, world, monkeypatch, width):
    from playwright.async_api import expect
    from sqlalchemy.exc import SQLAlchemyError
    from tests.pg import test_barang_masuk_bertahap_browser as browser_driver
    from app.services import barang_masuk_daftar
    real = barang_masuk_daftar.daftar
    fail = [False]
    async def reader(*a, **kw):
        if fail[0]:
            fail[0] = False; raise SQLAlchemyError('fixture unavailable')
        return await real(*a, **kw)
    monkeypatch.setattr(barang_masuk_daftar, 'daftar', reader)
    entered, release = asyncio.Event(), asyncio.Event()
    async with await _klien(pg, role='operator', gudang_id=world['gudang']['g1']) as client:
        before = await _sidik(pg)
        with queries(pg) as sql:
            async with browser_driver.peramban(client, width) as (page, transport):
                try:
                    transport['gates']['/api/halaman-bertahap/barang-masuk'] = entered, release
                    await page.goto(browser_driver.BASE + '/kabar')
                    await page.locator('#laci').evaluate('(n)=>window.__ownerSidebar=n')
                    if width < 900: await page.locator('#buka-laci').click()
                    await page.locator('#laci a[href="/barang-masuk"]').click()
                    await asyncio.wait_for(entered.wait(), 15)
                    root = page.locator('[data-bm-page]')
                    await expect(root.locator('[data-bm-results] th')).to_have_count(6)
                    await expect(root.locator('[data-bm-results]')).to_have_attribute('aria-busy', 'true')
                    assert await page.evaluate("window.__ownerSidebar===document.querySelector('#laci')")
                    release.set()
                    await expect(root.locator('[data-bm-read-status]')).to_contain_text('Daftar penerimaan selesai dibaca.')
                    search = root.locator('[data-bm-search] input[name=cari]')
                    await search.fill('Tidak ditemukan bundel'); await search.press('Enter')
                    # Native read-state guard deliberately defers replacement
                    # while an operator is still editing/focused in the input.
                    await search.press('Tab')
                    await expect(root.locator('[data-bm-state-message]')).to_contain_text('Tidak ada penerimaan yang cocok')
                    await search.fill(''); await search.press('Enter')
                    await search.press('Tab')
                    await expect(root.locator('[data-bm-read-status]')).to_have_text('Daftar penerimaan selesai dibaca.')
                    back_url = page.url
                    fail[0] = True
                    await page.locator('nav[aria-label="Bagian Barang Masuk"] a[href*="status=diterima"]').click()
                    await expect(root.locator('[data-bm-error]')).to_be_visible()
                    await root.locator('[data-bm-retry]').click()
                    await expect(root.locator('[data-bm-error]')).to_be_hidden()
                    await page.go_back()
                    await expect(page).to_have_url(back_url)
                    await page.reload()
                    await expect(page.locator('[data-bm-page] [data-bm-read-status]')).not_to_contain_text('Memuat daftar')
                    # Real telemetry is expected with a configured tenant. It
                    # remains recorded; no business POST is allowed or hidden.
                    assert set(transport['posts']) <= {'/monitoring/aktivitas'}
                    assert not transport['errors']
                finally:
                    release.set()
        assert await _sidik(pg) == before
        assert owner_counts(sql)['bundle'] > 0
    Path(os.environ['DETAIL_OUT'], f'OWNER-BUNDLE-BROWSER-{width}.json').write_text(json.dumps(dict(
        source=os.environ['RAILWAY_GIT_COMMIT_SHA'], browser=os.environ['OWNER_BROWSER'], width=width,
        sidebar_persistent=True, structure_before_delayed_data=True, retry_filter_back_reload=True,
        business_posts=0, observed_metadata_posts=transport['posts'], fingerprint_unchanged=True,
        bundle_queries=owner_counts(sql)['bundle']), indent=2))
