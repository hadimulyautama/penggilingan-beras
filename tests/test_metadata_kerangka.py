"""Snapshot struktur tidak boleh menjadi cache izin handler/transaksi."""
import asyncio
from types import SimpleNamespace

import pytest

from app.web import metadata_kerangka as m


@pytest.mark.asyncio
async def test_snapshot_hanya_satu_registry_dan_perubahan_aktor_dibaca_ulang():
    calls = []
    @m.baca_sekali
    async def predicate(user, kind):
        calls.append((user.id, user.role, user.default_warehouse_id, kind))
        return user.role == 'admin' or user.default_warehouse_id == 1
    user = SimpleNamespace(id=1, role='operator', default_warehouse_id=1)
    assert await predicate(user, 'giling') and await predicate(user, 'giling')
    assert len(calls) == 2  # Tidak aktif di luar pembentuk registry.
    scope = m.mulai()
    try:
        assert await predicate(user, 'giling') and await predicate(user, 'giling')
        assert len(calls) == 3
        user.default_warehouse_id = 2
        assert not await predicate(user, 'giling')
        user.role = 'admin'
        assert await predicate(user, 'giling')
        user.id = 2
        assert await predicate(user, 'giling')
        assert await predicate(user, 'sosoh')
        assert len(calls) == 7
    finally:
        m.selesai(scope)
    assert await predicate(user, 'sosoh') and await predicate(user, 'sosoh')
    assert len(calls) == 9


@pytest.mark.asyncio
async def test_gagal_tidak_disimpan_dan_task_tidak_membawa_snapshot_setelah_keluar():
    calls = 0
    @m.baca_sekali
    async def predicate(user):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError('fixture')
        return True
    user = SimpleNamespace(id=1, role='operator', default_warehouse_id=1)
    release = asyncio.Event()
    async def inherited():
        await release.wait()
        return await predicate(user), await predicate(user)
    scope = m.mulai()
    try:
        with pytest.raises(RuntimeError):
            await predicate(user)
        assert await predicate(user) and await predicate(user)
        assert calls == 2
        task = asyncio.create_task(inherited())
    finally:
        m.selesai(scope)
    release.set()
    assert await task == (True, True)
    assert calls == 4


@pytest.mark.asyncio
async def test_dua_registry_serentak_tidak_berbagi_dan_batal_membuang_snapshot():
    calls = 0
    entered = asyncio.Event()
    @m.baca_sekali
    async def predicate(user):
        nonlocal calls
        calls += 1
        return True
    user = SimpleNamespace(id=1, role='operator', default_warehouse_id=1)
    async def cancelled():
        scope = m.mulai()
        try:
            assert await predicate(user)
            entered.set()
            await asyncio.Event().wait()
        finally:
            m.selesai(scope)
    task = asyncio.create_task(cancelled())
    await entered.wait()
    scope = m.mulai()
    try:
        assert await predicate(user) and await predicate(user)
        assert calls == 2
    finally:
        m.selesai(scope)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await predicate(user)
    assert calls == 3
