"""Barang Masuk memakai klaim: satu truk tetap satu catatan stok.

Bawaannya memakai TeraFlow tiruan. Dengan `UJI_TERAFLOW_URL` dan
`UJI_TERAFLOW_TOKEN`, uji yang sama berjalan terhadap TeraFlow sungguhan yang
memakai basis data uji ini.
"""
import asyncio
import json
import os

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import func, select, text, update

from app.config import settings
from app.models import PurchaseBatch, User
from app.models.klaim_tiket import KlaimTiket
from app.penggilingan.gudang1.services.purchase import create_purchase_batch_dari_timbang
from app.penggilingan.gudang2 import service as g2
from app.services import klaim_tiket, klien_timbangan, mode_timbang, undo
from tests.pg.test_masuk_detail_timbang import contoh  # noqa: F401

pytestmark = pytest.mark.asyncio


class Tiruan(httpx.AsyncBaseTransport):
    """Aturan klaim TeraFlow seperlunya: satu klaim hidup, kunci idempoten."""

    def __init__(self):
        self.klaim = {}

    async def handle_async_request(self, r):
        jalan, isi = r.url.path.split("/internal/v1/")[1].split("/"), json.loads(r.content or b"{}")
        if jalan == ["pemakaian"]:
            return self._pemakaian(r, isi)
        if r.method == "GET":
            return httpx.Response(200, json={"kontrak": 1, "versi": 1, "penjaga": "lama", "basis": "uji"})
        if jalan[0] == "tiket":
            k = self.klaim.get(isi["kunci"])
            lain = [x for x in self.klaim.values() if x["tiket_id"] == int(jalan[1]) and x["status"] != "dilepas"]
            if k and k["status"] == "dilepas":
                return self._tolak("KLAIM_DILEPAS")
            if not k and lain:
                return self._tolak("SUDAH_DIPAKAI", klaim=lain[0])
            k = self.klaim.setdefault(isi["kunci"], {"kunci": isi["kunci"], "tiket_id": int(jalan[1]),
                                                     "status": "dipegang", "acuan": None})
        return httpx.Response(200, json={"kontrak": 1, "versi": 1, "klaim": k})

    def _pemakaian(self, r, isi):
        if r.method == "GET":
            daftar = [k for k in self.klaim.values() if k["status"] != "dilepas" and k["kunci"] > r.url.params["sesudah"]]
            return httpx.Response(200, json={"kontrak": 1, "klaim": daftar})
        for b in isi["baris"]:
            self.klaim[b["kunci"]] = {**b, "status": b["keadaan"]}
        hidup = sum(k["status"] != "dilepas" for k in self.klaim.values())
        return httpx.Response(200, json={"kontrak": 1, "hasil": {b["kunci"]: "ok" for b in isi["baris"]},
                                         "hidup": hidup, "cocok": hidup == isi["hidup"]})

    @staticmethod
    def _tolak(kode, status=409, **lain):
        return httpx.Response(status, json={"kode": kode, "pesan": "Ditolak Pos Timbang.", **lain})


class Jaringan(httpx.AsyncBaseTransport):
    """Kabel di antaranya: bisa putus, atau memakan jawabannya saja."""

    def __init__(self, tujuan):
        self.tujuan, self.putus, self.telan, self.jumlah = tujuan, False, 0, 0

    async def handle_async_request(self, r):
        self.jumlah += 1
        if self.putus:
            raise httpx.ConnectError("putus")
        jawab = await self.tujuan.handle_async_request(r)
        if self.telan and r.method == "POST":
            await jawab.aread()
            self.telan -= 1
            raise httpx.ReadTimeout("jawaban hilang")
        return jawab


@pytest_asyncio.fixture
async def tf(pg, monkeypatch):
    alamat = os.environ.get("UJI_TERAFLOW_URL")
    kabel = Jaringan(httpx.AsyncHTTPTransport() if alamat else Tiruan())
    monkeypatch.setattr(settings, "teraflow_api_url", alamat or "http://teraflow.uji")
    monkeypatch.setattr(settings, "teraflow_internal_token", os.environ.get("UJI_TERAFLOW_TOKEN", "token-uji"))
    monkeypatch.setattr(settings, "klaim_masuk", "api")
    monkeypatch.setattr(klaim_tiket, "SEGERA", False)  # uji menghitung sendiri kapan dikirim
    monkeypatch.setattr(klien_timbangan, "_klien", lambda: httpx.AsyncClient(
        base_url=settings.teraflow_api_url, transport=kabel, timeout=8))
    if not alamat:
        async def terpadu(db):
            return False
        monkeypatch.setattr(mode_timbang, "mandiri", terpadu)
    return kabel


async def terima(pg, x, **lain):
    async with pg() as db:
        return (await create_purchase_batch_dari_timbang(
            db, user=await db.get(User, x["uid"]), timbangan_transaksi_id=x["tid"], kondisi_gabah="basah", **lain)).batch


async def keadaan(pg, x):
    async with pg() as db:
        batch = await db.scalar(select(func.count()).select_from(PurchaseBatch).where(
            PurchaseBatch.timbangan_transaksi_id == x["tid"], PurchaseBatch.dibatalkan_pada.is_(None)))
        return batch, sorted((await db.scalars(select(KlaimTiket.status).where(KlaimTiket.tiket_id == x["tid"]))).all())


async def tuakan(pg):
    """Lewati masa tenggang tanpa menunggu."""
    async with pg() as db:
        await db.execute(update(KlaimTiket).values(diubah=text("now()-interval '1 hour'"), coba_lagi=text("now()")))
        await db.commit()


async def test_dua_petugas_bersamaan_satu_stok(pg, contoh, tf):  # noqa: F811
    hasil = await asyncio.gather(terima(pg, contoh), terima(pg, contoh), return_exceptions=True)
    gagal = [h for h in hasil if isinstance(h, Exception)]
    assert len(gagal) == 1 and isinstance(gagal[0], ValueError), hasil
    assert await keadaan(pg, contoh) == (1, ["mencatat"])
    await klaim_tiket.sekali()
    assert await keadaan(pg, contoh) == (1, ["selesai"])


async def test_teraflow_putus_tidak_ada_stok_lalu_bisa_diulang(pg, contoh, tf):  # noqa: F811
    tf.putus = True
    with pytest.raises(ValueError, match="BELUM dicatat"):
        await terima(pg, contoh)
    assert await keadaan(pg, contoh) == (0, ["diminta"])
    tf.putus = False
    await terima(pg, contoh)
    assert await keadaan(pg, contoh) == (1, ["mencatat"])


async def test_jawaban_hilang_memakai_klaim_yang_sama(pg, contoh, tf):  # noqa: F811
    tf.telan = 1
    with pytest.raises(ValueError, match="BELUM dicatat"):
        await terima(pg, contoh)
    await terima(pg, contoh)
    tf.telan = 1  # jawaban "tercatat" juga hilang; diulang tanpa akibat
    await klaim_tiket.sekali()
    assert await keadaan(pg, contoh) == (1, ["mencatat"])
    await tuakan(pg)
    await klaim_tiket.sekali()
    assert await keadaan(pg, contoh) == (1, ["selesai"])


async def test_gagal_sesudah_klaim_dilepas_lalu_bisa_ditolak(pg, contoh, tf):  # noqa: F811
    x = contoh
    async with pg() as db:
        await db.execute(text("UPDATE timbangan_transaksi SET jenis_kode='BERAS_PK',berat_acuan_kg=10000 WHERE id=:i"),
                         {"i": x["tid"]})
        await db.commit()
    with pytest.raises(ValueError, match="bukan gabah"):
        await terima(pg, x)
    assert await keadaan(pg, x) == (0, ["dipegang"])
    async with pg() as db:  # langsung ditolak: klaim terima diganti klaim tolak
        await g2.create_pk_rejection_dari_timbang(db, user=await db.get(User, x["uid"]),
                                                  timbangan_transaksi_id=x["tid"], alasan="Basah")
    assert await keadaan(pg, x) == (0, ["dilepas", "mencatat"])
    await klaim_tiket.sekali()
    assert await keadaan(pg, x) == (0, ["dilepas", "selesai"])


async def test_ditinggal_lalu_dilepas_pekerja_dan_batal_lalu_terima_lagi(pg, contoh, tf):  # noqa: F811
    tf.telan = 1
    with pytest.raises(ValueError):
        await terima(pg, contoh)
    await klaim_tiket.sekali()
    assert await keadaan(pg, contoh) == (0, ["diminta"])  # masih dalam masa tenggang
    await tuakan(pg)
    await klaim_tiket.sekali()
    assert await keadaan(pg, contoh) == (0, ["dilepas"])

    b = await terima(pg, contoh)
    await klaim_tiket.sekali()
    async with pg() as db:
        await undo._undo_purchase(db, b.id)
        await db.commit()
    assert await keadaan(pg, contoh) == (0, ["dilepas", "melepas"])
    await terima(pg, contoh)  # tanpa menunggu pekerja latar
    assert await keadaan(pg, contoh) == (1, ["dilepas", "dilepas", "mencatat"])


@pytest.mark.parametrize("cara,panggil,status", [("langsung", 0, []), ("berdampingan", 1, ["diminta"])])
async def test_selain_api_tidak_pernah_menahan_petugas(pg, contoh, tf, monkeypatch, cara, panggil, status):  # noqa: F811
    monkeypatch.setattr(settings, "klaim_masuk", cara)
    tf.putus = True
    await terima(pg, contoh)
    assert (tf.jumlah, await keadaan(pg, contoh)) == (panggil, (1, status))
    if status:
        tf.putus = False
        await tuakan(pg)
        await klaim_tiket.sekali()
        assert await keadaan(pg, contoh) == (1, ["selesai"])
