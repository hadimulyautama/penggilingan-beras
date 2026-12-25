"""Penerimaan gabah & PK tanpa tiket timbang, lewat HTTP.

Yang dijaga: catatannya jadi stok yang bisa dikerjakan, satu truk tak tercatat
dua kali saat simpan terulang, dan pintunya tertutup bagi operator.
"""
import asyncio

import pytest
from sqlalchemy import func, select

from app.models import (Peristiwa, PkGudang2Intake, PkPurchaseBatch, ProyeksiGabahMasuk,
                        PurchaseBatch)
from tests.pg.formulir import cap_formulir
from tests.pg.test_bobot_belum_final import pabrik  # noqa: F401
from tests.pg.test_tiket_antrean_produksi import _klien

pytestmark = pytest.mark.asyncio

GABAH = "/api/actions/catat-penerimaan-manual-gabah"
PK = "/api/actions/catat-penerimaan-manual-pk"


def _isi(**k):
    return {"nama_supplier": "Pak Andi", "berat_kg": 5000, "no_polisi_truk": "W 1234 AB",
            "kondisi_gabah": "kering", "kunci_kiriman": "silo-web-" + "a" * 32, **k}


async def _admin(pg):
    c = await _klien(pg, role="admin")
    c.headers["X-CSRF-Token"] = cap_formulir(c)
    return c


async def test_gabah_jadi_stok_sekali_lalu_bisa_ditempatkan_dan_dibatalkan(pg, pabrik):
    async with await _admin(pg) as c:
        kembar = await asyncio.gather(*(c.post(GABAH, json=_isi()) for _ in range(3)))
        assert [r.status_code for r in kembar] == [200] * 3, [r.text for r in kembar]
        async with pg() as db:
            b = (await db.scalars(select(PurchaseBatch))).one()
            assert (b.status_batch, float(b.berat_total_kg), b.sumber_berat) == (
                "baru", 5000, "manual")
            assert b.timbangan_transaksi_id is None and b.warehouse_id is not None
            p = (await db.scalars(select(ProyeksiGabahMasuk))).one()
            assert (p.peristiwa_id, p.purchase_batch_id) == (b.peristiwa_id, b.id)
        menunggu = (await c.get("/api/actions/tumpukan")).text
        assert b.kode_batch in menunggu

        log_id = kembar[0].json()["log_id"]
        batal = await c.post("/api/actions/undo", json={"lingkup": f"saya:{log_id}"})
        assert batal.status_code == 200, batal.text
        # Kunci formulir lama tak boleh menghidupkan lagi yang sudah dibatalkan.
        ulang = await c.post(GABAH, json=_isi())
        assert ulang.status_code == 400 and "dibatalkan" in ulang.text


async def test_pk_langsung_tertumpuk_di_gudang_yang_dipilih(pg, pabrik):
    isi = {"nama_supplier": "Pak Andi", "berat_kg": 7000, "jenis_pk": "ks",
           "no_polisi": "W 1234 AB", "kunci_kiriman": "silo-web-" + "b" * 32}
    async with await _admin(pg) as c:
        for _ in range(2):
            r = await c.post(PK, json=isi)
            assert r.status_code == 200 and "Sudah masuk tumpukan" in r.text, r.text
    async with pg() as db:
        b = (await db.scalars(select(PkPurchaseBatch))).one()
        i = (await db.scalars(select(PkGudang2Intake))).one()
        assert (b.status_batch, b.warehouse_id is not None) == ("ditumpuk", True)
        assert (i.pk_purchase_batch_id, float(i.berat_kg), i.tujuan) == (b.id, 7000, "ditumpuk")


async def test_pintu_dan_isian(pg, pabrik):
    async with await _klien(pg, role="operator", gudang_id=pabrik["g1"]) as c:
        c.headers["X-CSRF-Token"] = cap_formulir(c)
        assert (await c.post(GABAH, json=_isi())).status_code == 403
        menu = {a["id"]: a for a in (await c.get("/api/actions/menu")).json()}
        assert not menu["catat_penerimaan_manual_gabah"]["boleh"]
    async with await _admin(pg) as c:
        for salah in ({"kondisi_gabah": ""}, {"nama_supplier": "  "}, {"berat_kg": 0},
                      {"kunci_kiriman": None}):
            assert (await c.post(GABAH, json=_isi(**salah))).status_code in (400, 422), salah
    async with pg() as db:
        assert await db.scalar(select(func.count(Peristiwa.id))) == 0
