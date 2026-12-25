"""Barang Keluar, Retur, dan laporan pemakaian tiket ke TeraFlow.

Seperti `test_klaim_tiket.py`: bawaannya TeraFlow tiruan, dan dengan
`UJI_TERAFLOW_URL` uji yang sama berjalan terhadap TeraFlow sungguhan.
"""
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text

from app.models import OutgoingRecord, User
from app.models.klaim_tiket import KlaimTiket
from app.models.retur_supplier import ReturSupplier
from app.services import barang_keluar as bk
from app.services import klaim_tiket, klien_timbangan, pelaku_kini, pemakaian_tiket, retur_supplier
from tests.pg import test_retur_pengajuan as pelanggan
from tests.pg import test_retur_supplier as supplier
from tests.pg.test_klaim_tiket import tf, tuakan  # noqa: F401
from tests.pg.test_retur_pengajuan import asal as asal_pelanggan  # noqa: F401
from tests.pg.test_retur_supplier import asal as asal_supplier  # noqa: F401
from tests.pg.test_retur_supplier import skema_retur_timbang  # noqa: F401

pytestmark = pytest.mark.asyncio


async def klaim(pg, tid):
    async with pg() as db:
        return [(k.pemakai, k.status) for k in (await db.scalars(select(KlaimTiket).where(KlaimTiket.tiket_id == tid)
                                                                .order_by(KlaimTiket.dibuat))).all()]


async def di_teraflow(tid):
    """Klaim hidup menurut TeraFlow: (pemakai, keadaan, acuan) atau None."""
    for k in await klien_timbangan.daftar_hidup():
        if k["tiket_id"] == tid:
            k = {**k, **((await klien_timbangan.baca(tid)).get("klaim") or {})}
            return k["pemakai"], k.get("status"), k.get("acuan")


@pytest.fixture
def putaran(monkeypatch):
    monkeypatch.setattr(klaim_tiket, "K", klaim_tiket.Keadaan())
    return klaim_tiket.putaran


async def perintah(pg, asal, kode="OUT-UJI-KLAIM"):
    async with pg() as db:
        lama = await db.get(OutgoingRecord, asal["oid"])
        rec = OutgoingRecord(kode=kode, pelanggan_id=lama.pelanggan_id, nama_pembeli="Pemilik pengiriman",
                             tanggal=lama.tanggal, waktu=lama.waktu, input_by=lama.input_by, status="perintah")
        db.add(rec)
        await db.flush()
        tid = await db.scalar(text("""INSERT INTO timbangan_transaksi (kode,tanggal,arah,jenis_kode,cara_timbang,
            nomor_polisi,timbang1_kg,timbang1_waktu,status_tiket,status_transaksi)
            VALUES (:k,CURRENT_DATE,'KELUAR','BERAS','DUA_KALI','B 9 UJI',5000,now(),'TERBUKA','AKTIF') RETURNING id"""),
            {"k": "KLR-" + uuid4().hex[:10]})
        await db.commit()
        return rec.id, tid


async def pilih(pg, asal, rec, tid):
    async with pg() as db:
        user = await db.get(User, asal["uid"])
        pelaku_kini.setel(user)
        await bk.pilih_tiket_armada(db, user=user, rec_id=rec, tiket_id=tid)


async def test_armada_diklaim_pelanggannya_dititipkan_lalu_dilepas(pg, asal_pelanggan, tf, putaran):  # noqa: F811
    rec, tid = await perintah(pg, asal_pelanggan)
    tf.putus = True
    with pytest.raises(bk.BarangKeluarError, match="BELUM disimpan"):
        await pilih(pg, asal_pelanggan, rec, tid)
    async with pg() as db:
        assert (await db.get(OutgoingRecord, rec)).timbangan_transaksi_id is None
    tf.putus = False
    await pilih(pg, asal_pelanggan, rec, tid)
    async with pg() as db:
        k = await db.scalar(select(KlaimTiket))
        assert k.perintah == {"pelanggan_id": asal_pelanggan["pid"], "pelanggan": "Pemilik pengiriman"}
        assert (k.pelaku_id, k.pelaku_nama) == (asal_pelanggan["uid"], "Pemeriksa retur")
    await putaran()
    assert await klaim(pg, tid) == [("pengiriman", "selesai")]
    assert await di_teraflow(tid) == ("pengiriman", "tercatat", "OUT-UJI-KLAIM")

    lain, _ = await perintah(pg, asal_pelanggan, "OUT-UJI-LAIN")
    with pytest.raises(bk.BarangKeluarError, match="pengiriman lain"):
        await pilih(pg, asal_pelanggan, lain, tid)
    async with pg() as db:
        await bk.lepas_tiket_armada(db, user=await db.get(User, asal_pelanggan["uid"]), rec_id=rec, tiket_id=tid,
                                    alasan="Salah truk")
    # Pengiriman lain tidak perlu menunggu pekerja latar.
    await pilih(pg, asal_pelanggan, lain, tid)
    await putaran()
    assert await klaim(pg, tid) == [("pengiriman", "dilepas"), ("pengiriman", "selesai")]
    assert await di_teraflow(tid) == ("pengiriman", "tercatat", "OUT-UJI-LAIN")


async def test_retur_pelanggan_diajukan_dibatalkan(pg, asal_pelanggan, tf, putaran):  # noqa: F811
    x, tid = asal_pelanggan, asal_pelanggan["tiket"][0]
    tf.putus = True
    with pytest.raises(ValueError, match="BELUM disimpan"):
        await pelanggan.simpan(pg, x, 5)
    tf.putus = False
    r = await pelanggan.simpan(pg, x, 5)
    await putaran()
    assert await klaim(pg, tid) == [("retur_pelanggan", "selesai")]
    assert await di_teraflow(tid) == ("retur_pelanggan", "dipegang", f"Pengajuan retur #{r.id}")
    async with pg() as db:
        p = await pemakaian_tiket.baca(db, tid)
        assert p.rincian["curah"] is False and p.rincian["pelanggan_id"] == x["pid"]
        await pelanggan.layanan.batalkan(db, identitas=r.id, pelaku=await db.get(User, x["uid"]), alasan="Tidak jadi")
        await db.commit()
    await putaran()
    assert await klaim(pg, tid) == [("retur_pelanggan", "dilepas")] and await di_teraflow(tid) is None


async def test_retur_supplier_dipegang_tercatat_dan_batal(pg, asal_supplier, tf, putaran):  # noqa: F811
    x, user = asal_supplier, supplier.user(asal_supplier)
    async with pg() as db:
        rec = (await supplier.buat(db, x)).id
        tid = await supplier.tiket(db, x["sid"], "RETUR_SUPPLIER", "RETUR_KELUAR")
        lain = await supplier.tiket(db, x["sid"], "RETUR_SUPPLIER", "RETUR_KELUAR")
        await db.commit()
    tf.putus = True
    async with pg() as db:
        with pytest.raises(ValueError, match="BELUM disimpan"):
            await retur_supplier.hubungkan(db, user=user, identitas=rec, tiket_id=tid)
    tf.putus = False
    async with pg() as db:
        await retur_supplier.hubungkan(db, user=user, identitas=rec, tiket_id=tid)
        await db.commit()
    await putaran()
    # Tiket penerimaan asalnya ikut dilaporkan, sebagai stok beras.
    assert await klaim(pg, x["tid"]) == [("penerimaan", "selesai")]
    assert (await di_teraflow(tid))[:2] == ("retur_supplier", "dipegang")
    async with pg() as db:  # barang keluar gudang
        (await db.get(ReturSupplier, rec)).status = "selesai_gudang"
        await db.commit()
    await putaran()
    assert (await di_teraflow(tid))[:2] == ("retur_supplier", "tercatat")
    async with pg() as db:
        kedua = (await supplier.buat(db, x, "2")).id
        await retur_supplier.hubungkan(db, user=user, identitas=kedua, tiket_id=lain)
        await db.commit()
        await retur_supplier.batalkan(db, user=user, identitas=kedua, alasan="Tidak jadi")
        await db.commit()
    await putaran()
    assert await klaim(pg, lain) == [("retur_supplier", "dilepas")] and await di_teraflow(lain) is None


async def test_catatan_lama_dilaporkan_sekali_dan_klaim_yatim_dilepas(pg, asal_supplier, tf, putaran, monkeypatch):  # noqa: F811
    x = asal_supplier
    yatim = str(uuid4())
    async with pg() as db:
        tid = await supplier.tiket(db, x["sid"])
        await db.commit()
    await klien_timbangan.laporkan([{"kunci": yatim, "tiket_id": tid, "pemakai": "penerimaan", "keadaan": "dipegang"}])
    await putaran()
    await putaran()
    assert await di_teraflow(tid) is None
    assert await di_teraflow(x["tid"]) == ("penerimaan", "tercatat", f"stok beras #{x['fid']}")
    async with pg() as db:
        await db.execute(text("DELETE FROM finished_goods_stock"))  # habis terjual; penerimaannya tetap terjadi
        kode = await db.scalar(text("SELECT kode FROM timbangan_transaksi WHERE id=:i"), {"i": x["tid"]})
        await db.execute(text("""INSERT INTO activity_logs (table_name,record_id,action,new_value,changed_by,waktu_perubahan)
            VALUES ('finished_goods_stock',1,'INSERT',:v,:u,now())"""), {"v": f"{kode} · 998 kg · x", "u": x["uid"]})
        await db.commit()
    await putaran()
    jumlah = tf.jumlah
    await putaran()
    assert tf.jumlah - jumlah == 2  # hanya memeriksa sambungan dan mencocokkan jumlah
    assert await klaim(pg, x["tid"]) == [("penerimaan", "selesai")]
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(KlaimTiket)) == 1
    assert "sambungan=ok" in await klaim_tiket.ringkasan()


async def test_kesehatan_menyebut_nama_pengaturan_yang_kosong_tanpa_nilainya(pg, monkeypatch):
    monkeypatch.setattr(klien_timbangan.settings, "teraflow_api_url", "")
    monkeypatch.setattr(klien_timbangan.settings, "teraflow_internal_token", "rahasia-uji")
    teks = await klaim_tiket.ringkasan()
    assert teks.endswith("sambungan=belum-disetel-TERAFLOW_API_URL") and "rahasia-uji" not in teks
