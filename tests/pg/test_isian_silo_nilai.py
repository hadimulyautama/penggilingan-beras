"""Pembacaan kolom tetap menghormati bobot dinamis dan cermin batal."""
from datetime import datetime,timezone,timedelta
from decimal import Decimal as D
import pytest
from sqlalchemy import select
from app.models import User,Silo,PkPurchaseBatch,PkGudang2Intake,PkTumpukanToSilo
from app.services.berjalan import _isian_silo
from tests.pg.test_pk_karung import dunia
from tests.pg.test_halaman_bertahap import _sidik

pytestmark=pytest.mark.asyncio


@pytest.mark.parametrize('karung,bobot,batal',[
    (None,D('25.01'),None),(1,D('100'),None),(2,D('100'),None),
    (1,None,None),(1,D('100'),'batch'),(1,D('100'),'intake'),
    (1,D('100'),'pindah'),(None,D('25.01'),'batch'),
])
async def test_kg_dinamis_belum_ada_dan_batal_tidak_berubah(pg,dunia,karung,bobot,batal):
    at=datetime(2026,11,20,8,tzinfo=timezone.utc)
    async with pg()as db:
        actor=await db.get(User,dunia[0])
        sid=await db.scalar(select(Silo.id).where(Silo.warehouse_id==actor.default_warehouse_id).order_by(Silo.id))
        # Catatan legacy sintetis, bukan menandai batal event yang sudah sah.
        batch=PkPurchaseBatch(kode_batch='PKB-KOLOM-01',supplier_id=dunia[1],
            berat_total_kg=bobot,jumlah_karung=3 if karung is not None else None,
            tanggal_pembelian=at.date(),waktu_pembelian=at,input_by=actor.id,
            sumber_berat='manual',warehouse_id=actor.default_warehouse_id,
            dibatalkan_pada=at if batal=='batch' else None)
        db.add(batch);await db.flush()
        intake=PkGudang2Intake(sumber_tipe='beli_luar',pk_purchase_batch_id=batch.id,
            tujuan='ditumpuk',berat_kg=bobot,tanggal_masuk=at.date(),waktu_masuk=at,
            input_by=actor.id,warehouse_id=actor.default_warehouse_id,
            dibatalkan_pada=at if batal=='intake' else None)
        db.add(intake);await db.flush()
        db.add(PkTumpukanToSilo(kode_pindah='PTS-KOLOM-01',pk_gudang2_intake_id=intake.id,
            silo_id=sid,berat_kg=D('25.01')if karung is None else None,
            jumlah_karung=karung,tanggal=at.date(),waktu=at,input_by=actor.id,
            dibatalkan_pada=at if batal=='pindah' else None))
        await db.commit()
    before=await _sidik(pg)
    async with pg()as db:
        current=await _isian_silo(db,sid)
        early=await _isian_silo(db,sid,sampai=at-timedelta(seconds=1))
    expected=(0.0 if batal in ('intake','pindah')else
              25.01 if karung is None else
              float(bobot*karung/D(3))if bobot is not None and batal!='batch' else 0.0)
    assert current.masuk_kg==expected
    assert current.disosoh_kg==0 and early.masuk_kg==0 and early.baris==[]
    assert await _sidik(pg)==before
