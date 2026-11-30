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


@pytest.mark.parametrize('bobot', [D('0.01'), D('0.03'), D('0.031')])
async def test_pecahan_dekat_ambang_mengikuti_oracle_native(pg, dunia, bobot):
    from sqlalchemy import select
    from app.models import PkPurchaseBatch, PkTumpukanToSilo
    from app.services.berjalan import _isian_silo, _isian_silo_banyak
    from tests.pg.test_halaman_bertahap import _sidik

    # Fixture asli dimulai di atas ambang. Nilai kecil dibaca terpisah agar
    # tidak memakai ekspektasi fixture lama yang mengabaikan titik kosong.
    await nilai.test_kg_dinamis_belum_ada_dan_batal_tidak_berubah(
        pg, dunia, 1, D('100'), None)
    async with pg() as db:
        batch = await db.scalar(select(PkPurchaseBatch).where(PkPurchaseBatch.kode_batch == 'PKB-KOLOM-01'))
        batch.berat_total_kg = bobot
        sid = await db.scalar(select(PkTumpukanToSilo.silo_id).where(PkTumpukanToSilo.kode_pindah == 'PTS-KOLOM-01'))
        await db.commit()
    before = await _sidik(pg)
    async with pg() as db:
        native = await _isian_silo(db, sid)
        actual = (await _isian_silo_banyak(db, [(sid, False, None)]))[(sid, False, None)]
        assert actual == native
        assert (actual.masuk_kg == 0) == (bobot <= D('0.03'))
    assert await _sidik(pg) == before
