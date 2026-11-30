"""Kontrak awalan lama menjadi oracle sederhana bagi sapuan beberapa batas."""
import json
import random
from datetime import datetime, timedelta, timezone

from app.services.riwayat_asal_silo import masuk_sejak_nol_banyak

AWAL = datetime.min.replace(tzinfo=timezone.utc)
T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def satu_batas_lama(gerak_silo, sampai):
    # Oracle algoritme native sebelum optimasi. Sengaja tidak memakai
    # penjumlahan awalan atau pembagian pekerjaan implementasi baru.
    gerak = [g for g in gerak_silo if not sampai or (g[0] or AWAL) <= sampai]
    if not gerak:
        return [], 0.0, 0.0
    urut = sorted(gerak, key=lambda g: (g[0] or AWAL, 0 if g[1] < 0 else 1))
    saldo, batas = 0.0, -1
    for n, (_, delta, _) in enumerate(urut):
        saldo += delta
        if saldo <= .01:
            batas = n
    isian = urut[batas + 1:]
    masuk = [m for _, _, m in isian if m is not None]
    return masuk, sum(m[1] for m in masuk), -sum(d for _, d, _ in isian if d < 0)


def test_kosong_dan_tanpa_permintaan():
    assert masuk_sejak_nol_banyak([], [None, T0], epsilon=.01) == {
        T0: ([], 0.0, 0.0), None: ([], 0.0, 0.0)}
    assert masuk_sejak_nol_banyak([(T0, 1., ('asal', 1.))], [], epsilon=.01) == {}


def test_pembukaan_tidak_dipotong_atau_dianggap_nol():
    old = (T0, 100., ('lama', 100.))
    debt = (T0 + timedelta(seconds=1), -100.25, None)
    small = (T0 + timedelta(seconds=2), .25, ('pelengkap defisit', .25))
    new = (T0 + timedelta(seconds=3), 40.25, ('baru', 40.25))
    rows = [new, small, old, debt]
    result = masuk_sejak_nol_banyak(rows, [None, T0, small[0]], epsilon=.01)
    assert result[T0] == ([old[2]], 100., 0)
    # Defisit tidak direset ketika titik kosong dicatat. Masa depan di luar
    # batas baca juga tidak boleh memengaruhi hasil pada T0.
    assert result[small[0]] == ([], 0, 0)
    assert result[None] == ([new[2]], 40.25, 0)
    assert result[None] == satu_batas_lama(rows, None)


def test_ekuivalensi_awalan_acak_dan_tipe_jumlah():
    gen = random.Random(20261130)
    for _ in range(2000):
        rows = []
        for i in range(gen.randrange(100)):
            at = None if gen.randrange(15) == 0 else T0 + timedelta(seconds=gen.randrange(12))
            kg = gen.choice([0., .005, .009, .01, .02, .03, 33.333333333333336,
                             -.01, -.02, -.25, -50., 50., 100.01, -100.01])
            metadata = None if kg < 0 or gen.randrange(10) == 0 else ((at or T0).date(), kg, 'asal', i)
            rows.append((at, kg, metadata))
        gen.shuffle(rows)
        before = list(rows)
        bounds = [None, T0 - timedelta(seconds=1), T0, T0 + timedelta(seconds=gen.randrange(15)),
                  T0 + timedelta(seconds=5), None]
        actual = masuk_sejak_nol_banyak(rows, bounds, epsilon=.01)
        for bound in bounds:
            assert json.dumps(actual[bound], default=str) == json.dumps(satu_batas_lama(rows, bound), default=str)
        assert rows == before
