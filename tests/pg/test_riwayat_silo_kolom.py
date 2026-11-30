"""Pembaca borongan mempertahankan nilai, pembatalan dan batas waktu native."""
from decimal import Decimal as D

import pytest
from tests.pg import test_isian_silo_nilai as nilai
from tests.pg.test_pk_karung import dunia

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize('karung,bobot,batal', [
    (None, D('25.01'), None), (1, D('100'), None), (2, D('100'), None),
    (1, None, None), (1, D('100'), 'batch'), (1, D('100'), 'intake'),
    (1, D('100'), 'pindah'), (None, D('25.01'), 'batch'),
    (1, D('0.01'), None), (None, D('0.01'), None),
])
async def test_borongan_sama_dengan_oracle_kg_dinamis_dan_batal(pg, dunia, monkeypatch, karung, bobot, batal):
    from app.services.berjalan import _isian_silo, _isian_silo_banyak

    async def bandingkan(db, sid, *, sampai=None):
        key = (sid, False, sampai)
        before = await _isian_silo(db, sid, sampai=sampai)
        actual = (await _isian_silo_banyak(db, [key]))[key]
        assert actual == before
        return actual

    # Jalankan fixture dan assertion asli, termasuk sidik seluruh tabel;
    # adapter menambah pembaca borongan tanpa melemahkan oracle satuan.
    monkeypatch.setattr(nilai, '_isian_silo', bandingkan)
    await nilai.test_kg_dinamis_belum_ada_dan_batal_tidak_berubah(
        pg, dunia, karung, bobot, batal)
