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
PRODUK = "/api/actions/catat-penerimaan-manual-produk"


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


async def test_beras_dan_samping_jadi_stok_yang_bisa_keluar_dan_dibatalkan(pg, pabrik):
    """Tiga jenis lewat satu pintu: tercatat sekali, terbaca di stok pabrik dan
    di pilihan barang keluar, lalu bisa ditarik selama masih utuh."""
    from app.models import ActivityLog, ByproductStock, FinishedGoodsStock
    from app.penggilingan.inventory.finished_goods import hitung_stok_byproduct_total
    from app.services.stok import barang_jadi_g2

    def isi(huruf, **k):
        return {"nama_supplier": "Pak Andi", "berat_kg": 998, "no_polisi": "W 1234 AB",
                "kunci_kiriman": "silo-web-" + huruf * 32, **k}

    async with await _admin(pg) as c:
        menu = {a["id"]: a for a in (await c.get("/api/actions/menu")).json()}
        jenis = next(f for f in menu["catat_penerimaan_manual_samping"]["fields"]
                     if f["name"] == "jenis")
        assert {"broken", "menir", "bekatul", "reject"} <= {o[0] for o in jenis["options"]}
        spek = next(f for f in menu["catat_penerimaan_manual_beras"]["fields"]
                    if f["name"] == "spesifikasi_beras")["bawaan"]

        beras = isi("c", spesifikasi_beras=spek)
        kembar = await asyncio.gather(*(c.post(PRODUK, json=beras) for _ in range(2)))
        assert [r.status_code for r in kembar] == [200] * 2, [r.text for r in kembar]
        assert kembar[0].json() == kembar[1].json()
        log = {}
        for huruf, kode in (("d", "broken"), ("e", "bekatul"), ("f", "menir")):
            r = await c.post(PRODUK, json=isi(huruf, jenis=kode))
            assert r.status_code == 200, r.text
            log[kode] = r.json()["log_id"]
        for salah in ({"jenis": "beras"}, {"jenis": "gabah"}):
            assert (await c.post(PRODUK, json=isi("9", **salah))).status_code == 400

        async with pg() as db:
            fg = (await db.scalars(select(FinishedGoodsStock))).one()
            assert (fg.jumlah_karung, float(fg.berat_total_kg), fg.kemasan_mengurangi_stok,
                    fg.source_type, fg.jasa_id) == (20, 998, False, "manual", None)
            for kode in log:
                assert await hitung_stok_byproduct_total(db, kode) == 998, kode
            kartu = (await barang_jadi_g2(db)).produk
            assert [k["asal"][0][0] for k in kartu] == ["Pak Andi · W 1234 AB"]
            assert await db.scalar(select(func.count(ActivityLog.id)).where(
                ActivityLog.aksi == "produk_timbang_masuk")) == 0
        assert (await c.get("/stok-produk")).status_code == 200

        # Yang terakhir masih utuh → bisa ditarik; kuncinya tak hidup lagi.
        batal = await c.post("/api/actions/undo", json={"lingkup": f"saya:{log['menir']}"})
        assert batal.status_code == 200, batal.text
        assert (await c.post(PRODUK, json=isi("f", jenis="menir"))).status_code == 400
        async with pg() as db:
            assert await hitung_stok_byproduct_total(db, "menir") == 0

            # Sudah dijanjikan ke truk lain → pembatalannya ditolak.
            from app.database import now_local
            from app.models import OutgoingItem, OutgoingRecord
            bk = (await db.scalars(select(ByproductStock).where(
                ByproductStock.jenis_produk == "bekatul"))).one()
            keluar = OutgoingRecord(kode="OUT-UJI-1", status="perintah", warehouse_id=bk.warehouse_id,
                                    waktu=now_local(), tanggal=now_local().date(),
                                    input_by=bk.input_by)
            db.add(keluar)
            await db.flush()
            db.add(OutgoingItem(outgoing_record_id=keluar.id, item_type="byproduct_curah",
                                jenis_byproduct="bekatul", berat_perintah_kg=100, berat_kg=0))
            await db.commit()
        tolak = await c.post("/api/actions/undo", json={"lingkup": f"saya:{log['bekatul']}"})
        assert tolak.status_code == 400 and "dipesan" in tolak.text, tolak.text
