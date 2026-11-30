"""Kesetaraan registry dan validasi native setelah snapshot selesai."""
import json

import pytest
from bs4 import BeautifulSoup
from sqlalchemy import event, select

from tests.pg.test_konsolidasi_pekerjaan import lengkap, stok_lengkap, sosoh_jasa
from tests.pg.test_halaman_bertahap import _sidik
from tests.pg.test_tiket_antrean_produksi import _klien

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize('role', ['admin', 'g1', 'g2'])
async def test_registry_sama_dengan_native_tanpa_snapshot_dan_SQL_berkurang(pg, lengkap, monkeypatch, role):
    from app.web import metadata_kerangka as m
    from app import performa
    async with await _klien(pg, role='admin' if role == 'admin' else 'operator',
                           gudang_id=lengkap['gudang'].get(role)) as client:
        fingerprint = await _sidik(pg)
        count = [0]
        def query(*args):
            count[0] += 1
        engine = pg.kw['bind'].sync_engine
        event.listen(engine, 'before_cursor_execute', query)
        def frames(response):
            soup = BeautifulSoup(response.text, 'html.parser')
            hosts = soup.select('script[type="application/json"][id*="kerangka"]')
            assert hosts
            return {host['id']: json.loads(host.string) for host in hosts}
        try:
            # Hanya mematikan snapshot presentasi; predicate asli tetap
            # berjalan, sumber/akun/cookie/data/cap sama pada kedua bacaan.
            original = m.mulai
            def off():
                scope = original()
                scope[0].aktif = False
                return scope
            performa.lupakan_cache()
            with monkeypatch.context() as patch:
                patch.setattr(m, 'mulai', off)
                old = await client.get('/pekerjaan', headers={'Sec-Fetch-Mode':'navigate', 'Sec-Fetch-Dest':'document'})
            old_count = count[0]
            performa.lupakan_cache()
            count[0] = 0
            new = await client.get('/pekerjaan', headers={'Sec-Fetch-Mode':'navigate', 'Sec-Fetch-Dest':'document'})
            assert new.status_code == old.status_code == 200
            assert frames(new) == frames(old)
            assert count[0] <= old_count
            if role != 'admin':
                assert count[0] < old_count - 20
            assert m._pembacaan.get() is None
        finally:
            event.remove(engine, 'before_cursor_execute', query)
        assert await _sidik(pg) == fingerprint


async def test_predicate_native_sesudah_registry_membaca_gudang_segar(pg, lengkap):
    from app.models import User, Warehouse
    from app.web import api, metadata_kerangka as m
    async with pg() as db:
        user = User(nama='Operator snapshot fixture', role='operator', status='aktif',
                    default_warehouse_id=lengkap['gudang']['g2'])
        db.add(user)
        await db.commit()
        uid = user.id
    async with pg() as db:
        user = await db.get(User, uid)
        scope = m.mulai()
        try:
            assert await api._is_g2_operator(user)
        finally:
            m.selesai(scope)
        row = await db.get(Warehouse, lengkap['gudang']['g2'])
        row.aktif = False
        await db.commit()
        # Pemanggil native (GET isi/POST) berada di luar lingkup registry.
        assert m._pembacaan.get() is None
        assert not await api._is_g2_operator(user)
        row.aktif = True
        await db.commit()
        assert await api._is_g2_operator(user)
