"""Susunan kontak yang dikirim ke Console, dan pembanding yang menyatakan keduanya cocok."""
from app.services.kontak_console import Baris, Penyalin, dari_console, susun


def b(peran, nomor, nama, kledo=None, aktif=True, telepon=None):
    return Baris(peran, nomor, nama, telepon, None, aktif, kledo)


def jawaban(k, id_=1):
    """Kontak seperti yang dijawab Console."""
    return {"id": id_, "active": any(a for _, _, a in k.peran), "name": k.nama, "phone": k.telepon, "address": k.alamat, "roles": k.kiriman()["roles"],
            "links": [{"system": "kledo", "number": k.kledo}] if k.kledo else []}


def test_satu_kontak_kledo_dua_peran_dan_nama_sama_tidak_digabung():
    hasil, catatan = susun([b("supplier", 7, "Agus", 501), b("pelanggan", 3, "Agus", 501, telepon="0812"),
                            b("supplier", 9, "Budi"), b("pelanggan", 4, "Budi")])
    assert sorted(sorted(k.peran) for k in hasil) == [
        [("pelanggan", 3, True), ("supplier", 7, True)], [("pelanggan", 4, True)], [("supplier", 9, True)]]
    assert next(k for k in hasil if k.kledo).telepon == "0812"
    assert catatan == {"kledo_ganda": 0, "beda_nama": 0, "kembar": 0}


def test_nomor_kledo_dobel_dipegang_baris_yang_masih_dipakai():
    hasil, catatan = susun([b("supplier", 7, "Agus lama", 501, aktif=False), b("supplier", 12, "Agus", 501),
                            b("pelanggan", 3, "Pak Agus", 501), b("pelanggan", 5, "Citra"), b("pelanggan", 6, " citra ")])
    utama = next(k for k in hasil if k.kledo == 501)
    assert utama.peran == {("supplier", 12, True), ("pelanggan", 3, True)} and utama.nama == "Agus"
    assert next(k for k in hasil if ("supplier", 7, False) in k.peran).kledo is None
    assert catatan == {"kledo_ganda": 1, "beda_nama": 1, "kembar": 1}


def test_pembanding_menemukan_yang_beda_kurang_dan_lebih():
    lokal, _ = susun([b("supplier", 1, "Satu", 11), b("supplier", 2, "Dua"), b("pelanggan", 3, "Tiga")])
    p = Penyalin(1)
    p.di_console = {i: dari_console(jawaban(k, i)) for i, k in enumerate(lokal)}
    assert p.bandingkan(lokal) == ([], 0)
    berubah, _ = susun([b("supplier", 1, "Satu", 11, aktif=False), b("supplier", 2, "Dua"), b("pelanggan", 4, "Empat")])
    beda, lebih = p.bandingkan(berubah)
    assert sorted(k.nama for k in beda) == ["Empat", "Satu"] and lebih == 1
