"""Beberapa waktu pembukaan dan silo harus sama dengan pembaca native satuan."""
from datetime import timedelta
import pytest
from app.models import Silo
from app.services.berjalan import _isian_silo, _isian_silo_banyak
from tests.pg.test_isian_silo_berjalan import silo, _masuk, _sosoh, T0
from tests.pg.test_halaman_bertahap import _sidik

pytestmark = pytest.mark.asyncio


async def test_awalan_beberapa_silo_dan_waktu_tetap_native(pg, silo, pemakai, pemasok):
    async with pg() as db:
        original = await db.get(Silo, silo)
        second = Silo(nama_silo='Silo B awalan', warehouse_id=original.warehouse_id)
        db.add(second)
        await db.commit()
        sid2 = second.id
    await _masuk(pg, silo, pemakai, pemasok, kode_batch='ASAL-AWAL-1', kg=100, jam=0)
    await _sosoh(pg, silo, pemakai, kg=100, jam=1)
    await _masuk(pg, silo, pemakai, pemasok, kode_batch='ASAL-AWAL-2', kg=40, jam=2)
    await _masuk(pg, silo, pemakai, pemasok, kode_batch='ASAL-AWAL-3', kg=10, jam=3)
    await _sosoh(pg, silo, pemakai, kg=40, jam=4)
    await _masuk(pg, sid2, pemakai, pemasok, kode_batch='ASAL-SILO-B', kg=75, jam=0)
    requests = [(silo, False, None), (sid2, False, T0 + timedelta(hours=3)),
                (silo, False, T0 - timedelta(seconds=1)), (silo, False, T0),
                (silo, False, T0 + timedelta(hours=1, minutes=30)),
                (silo, False, T0 + timedelta(hours=2, minutes=30)),
                (silo, False, None)]
    before = await _sidik(pg)
    async with pg() as db:
        native = {key: await _isian_silo(db, key[0], sampai=key[2]) for key in requests}
        actual = await _isian_silo_banyak(db, requests)
        assert list(actual) == list(native)
        assert actual == native
    assert await _sidik(pg) == before
