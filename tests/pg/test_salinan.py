"""TeraFlow di basis data sendiri: apa yang dikirim PadiFlow dan bagaimana."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import text

from app.services.salinan import inti, layanan
from app.services.salinan.aturan import AWALAN, KIRIM

pytestmark = pytest.mark.asyncio


async def pisahkan(pg):
    async with pg() as db:
        await db.execute(text("INSERT INTO salinan_sumber (nama, basis, terpisah) VALUES ('teraflow', 'lain', true)"))
        await db.commit()


async def test_perubahan_terkirim_tanpa_harga_dan_kursor_tidak_melewati_transaksi_berjalan(pg):
    async with pg() as db:
        await db.execute(text("INSERT INTO suppliers (nama_supplier, status) VALUES ('Selesai', 'aktif')"))
        await db.commit()
    async with pg() as berjalan, pg() as sesudah:
        await berjalan.execute(text("INSERT INTO suppliers (nama_supplier, status) VALUES ('Belum', 'aktif')"))
        nomor = await berjalan.scalar(text("SELECT txid_current()"))
        await sesudah.execute(text("INSERT INTO suppliers (nama_supplier, status) VALUES ('Belakangan', 'aktif')"))
        await sesudah.commit()
        async with pg() as db:
            isi = await inti.perubahan(db, AWALAN, KIRIM, inti.AWAL)
        await berjalan.commit()
    teks = str(isi["tabel"]["suppliers"]["baris"])
    assert "Selesai" in teks and "Belakangan" in teks and "Belum" not in teks
    assert isi["aman"] <= nomor
    assert {"harga_per_kg", "total_harga"} <= set(KIRIM["outgoing_items"].lewati)


async def test_perintah_akun_selalu_dititipkan_tabel_akunnya_tidak_disentuh(pg, monkeypatch):
    kirim = []
    async def _kirim():
        kirim.append(1)
    monkeypatch.setattr(layanan, "kirim_perintah", _kirim)
    async def putus():
        async with pg() as db:
            await layanan.titip_akun(db, "profil", 1, putus_sesi=True)
            await db.commit()
            return (await db.execute(text("SELECT (SELECT token_version FROM timbangan_akun), "
                                          "(SELECT count(*) FROM perintah_teraflow)"))).one()
    async with pg() as db:
        await db.execute(text("INSERT INTO timbangan_akun (id, username, nama, role, password_hash, status, perangkat_kode, "
                              "token_version) VALUES (1, 'pos', 'Pos', 'PETUGAS', 'x', 'aktif', 'US', 1)"))
        await db.commit()
    assert tuple(await putus()) == (1, 0) and not kirim  # belum ada TeraFlow yang tersambung
    await pisahkan(pg)
    assert tuple(await putus()) == (1, 1)
    await asyncio.sleep(0)
    assert kirim


async def test_mencatat_stok_ditahan_bila_tiket_terbaru_tak_terbaca_membaca_tetap_boleh(pg, monkeypatch):
    from app.web import internal
    await pisahkan(pg)
    async def putus():
        raise RuntimeError("TeraFlow mati")
    async def boleh(*_):
        return None
    monkeypatch.setattr(layanan, "segarkan", putus)
    monkeypatch.setattr(internal, "integrasi_sah", lambda _: True)
    monkeypatch.setattr("hmu_identitas.produk.integrasi_lokal", boleh)
    minta = lambda cara: SimpleNamespace(headers={}, method=cara, url=SimpleNamespace(path="/internal/pk/pengiriman/1"))  # noqa: E731
    await internal.perusahaan_integrasi(minta("GET"))
    with pytest.raises(HTTPException) as e:
        await internal.perusahaan_integrasi(minta("POST"))
    assert e.value.status_code == 503
