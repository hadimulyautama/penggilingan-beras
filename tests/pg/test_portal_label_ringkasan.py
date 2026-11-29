"""Satu label Ringkasan Pengeringan pelanggan, angka/source tetap native."""
from decimal import Decimal
from copy import deepcopy
from types import SimpleNamespace
from bs4 import BeautifulSoup
import pytest
from sqlalchemy import select
from app.database import now_local
from app.models import PurchaseBatch,DryingLot,DryingLotBatch
from tests.pg.test_portal_pelanggan import portal,client
from tests.pg.test_riwayat_qc_detail import qc
from tests.pg.test_halaman_bertahap import _sidik

pytestmark=pytest.mark.asyncio

async def prepare_label(pg,portal):
    async with pg() as db:
        lot=await db.get(DryingLot,portal.process[0]['pengeringan'])
        batch=await db.scalar(select(PurchaseBatch).where(PurchaseBatch.kode_batch=='GB-QC-BASAH'))
        batch.berat_total_kg=Decimal('501.25')
        lot.waktu_selesai_pengeringan=now_local()
        db.add(DryingLotBatch(drying_lot_id=lot.id,purchase_batch_id=batch.id))
        await db.commit();return lot.id

def read_label(html):
    main=BeautifulSoup(html,'html.parser').select_one('#isi-pelanggan')
    for div in main.select('#panel-ringkasan .rhs-mass>div'):
        label=div.find('span',recursive=False)
        if label and label.get_text(strip=True)=='Bahan basah masuk':
            return div.find('strong').get_text(strip=True)
    raise AssertionError('Native Ringkasan weight missing')

async def test_native_portal_history_label_no_mutation(pg,portal):
    lid=await prepare_label(pg,portal);before=await _sidik(pg)
    async with client(portal.accounts[0]) as c:
        response=await c.get(f'/pelanggan/riwayat-pengeringan/{lid}')
        assert response.status_code==200
        assert read_label(response.text)=='501,25 kg'
        assert 'Rahasia Pelanggan B' not in response.text
    async with client(portal.accounts[1]) as c:
        assert (await c.get(f'/pelanggan/riwayat-pengeringan/{lid}')).status_code==404
    assert await _sidik(pg)==before

async def test_tanpa_batch_asal_bukan_bukti_timbang_nol(pg,portal):
    lid=portal.process[0]['pengeringan'];before=await _sidik(pg)
    async with client(portal.accounts[0]) as c:
        response=await c.get(f'/pelanggan/riwayat-pengeringan/{lid}')
        assert response.status_code==200
        assert read_label(response.text)=='Belum tercatat'
    assert await _sidik(pg)==before

@pytest.mark.parametrize('raw,text,expected',[
    ('0','0 kg','0,00 kg'),('0.005','0 kg','0,00 kg'),
    ('0.009','0 kg','0,00 kg'),('0.01','0 kg','0,01 kg'),
    ('501.25','501 kg','501,25 kg'),('0.015','0 kg','0,02 kg'),
    ('-0.009','-0 kg','-0,00 kg'),
    ('501.25','± 501 kg','± 501,25 kg'),
    ('501.25','501 kg · tiket belum ditutup','501,25 kg · tiket belum ditutup'),
    ('501.25','≥ 501 kg · 2 truk belum ditimbang','≥ 501,25 kg · 2 truk belum ditimbang'),
    ('0','menunggu timbang','menunggu timbang'),
    (None,'menunggu timbang · 2 truk','menunggu timbang · 2 truk'),
])
async def test_raw_view_label_retains_provenance_without_mutating_dto(raw,text,expected):
    from app.web.portal.label_bobot import bahan_pengeringan
    k=SimpleNamespace(bahan_kg=raw)
    d={'statistik':[('Bahan dalam lot',text)],'batch_jumlah':1}
    before=deepcopy(d)
    assert bahan_pengeringan(k,d)==expected
    assert d==before and k.bahan_kg==raw
