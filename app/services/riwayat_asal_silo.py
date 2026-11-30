"""Awalan garis waktu asal silo untuk beberapa batas baca dalam satu panggilan."""
from datetime import datetime, timezone
from bisect import bisect_right


def masuk_sejak_nol_banyak(gerak_silo: list[tuple], sampai: list[datetime | None],
                          *, epsilon: float) -> dict:
    """Urutan dan penjumlahan sama dengan pembaca satu batas, tanpa cache silang.

    Jangan memotong histori pembukaan atau mereset saldo ketika melewati nol.
    Setiap batas memakai awalan dari urutan yang sama; saldo dan titik kosong
    dapat diteruskan ke batas berikutnya tanpa menjumlah ulang awalan itu.
    Jumlah isi tetap dihitung dari irisannya sendiri, bukan pengurangan dua
    jumlah awalan yang dapat mengubah pembulatan float di dekat ambang.
    """
    awal = datetime.min.replace(tzinfo=timezone.utc)
    batas_baca = sorted(set(sampai), key=lambda nilai: (nilai is None, nilai or awal))
    if not batas_baca:
        return {}
    terakhir = batas_baca[-1]
    # Ini hanya membuang masa depan terhadap SEMUA batas yang diminta.
    # Seluruh gerak sebelum pembukaan tetap ikut, termasuk defisit warisan.
    gerak = (g for g in gerak_silo if terakhir is None or (g[0] or awal) <= terakhir)
    urut = sorted(gerak, key=lambda g: (g[0] or awal, 0 if g[1] < 0 else 1))
    posisi, titik_nol, saldo = 0, -1, 0.0
    hasil = {}
    for batas in batas_baca:
        ujung = len(urut) if batas is None or batas == terakhir else bisect_right(
            urut, batas, key=lambda g: g[0] or awal)
        for indeks in range(posisi, ujung):
            saldo += urut[indeks][1]
            if saldo <= epsilon:
                titik_nol = indeks
        posisi = ujung
        if posisi == 0:
            hasil[batas] = ([], 0.0, 0.0)
            continue
        isian = urut[titik_nol + 1:posisi]
        masuk = [m for _, _, m in isian if m is not None]
        hasil[batas] = (masuk, sum(m[1] for m in masuk),
                       -sum(delta for _, delta, _ in isian if delta < 0))
    return hasil
