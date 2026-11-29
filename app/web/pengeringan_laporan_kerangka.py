"""Pembaca laporan pengeringan: struktur netral, tanpa membaca lot atau PDF."""
from functools import lru_cache
from pathlib import Path
from fastapi import Request

PROTOTYPE = '/riwayat-pengeringan/2147483647/laporan'


@lru_cache(maxsize=1)
def aset():
    root = Path(__file__).resolve().parent / 'static'
    codes = [(root / name).read_text() for name in
             ('laporan-pengeringan-kontrol.js', 'pengeringan-laporan-kerangka.js')]
    if any('</script' in code.lower() for code in codes) or sum(len(c.encode()) for c in codes) > 32768:
        raise ValueError('Aset pembaca laporan di luar batas')
    return codes


async def susun(request, akun, *, navigasi):
    from app.web.api import _is_jenis_operator
    from app.web.halaman_bertahap import penanda_konteks
    from app.web.security import NAMA_COOKIE, baca_token
    from app.web import csrf
    from app.web.tampilan import render
    from hmu_tampilan import CAP_ASET
    if not await _is_jenis_operator(akun.user, "pengeringan"):
        return None
    state = {**request.scope.get('state', {}), 'menyusun_kerangka_langsung': True,
             'frame_kerangka_langsung': True}
    native = Request({**request.scope, 'path': PROTOTYPE, 'raw_path': PROTOTYPE.encode(),
                      'query_string': b'', 'state': state})
    from app.web.laporan_navigasi import siapkan
    context = dict(navigasi)
    await siapkan(native, context)
    body = render(native, 'pengeringan_laporan_kerangka.html', **context,
                  dr_context=penanda_konteks(request, akun), dr_aset=aset()).body
    import re
    body = re.sub(rb'<button\b[^>]*\bdata-lk-cetak\b[^>]*>',
                  lambda m: m[0].replace(b'data-lk-cetak', b'disabled aria-describedby="dr-baca-status" data-lk-cetak'), body)
    if len(body) > 262144:
        return None
    nonce = request.cookies.get(csrf.NAMA_COOKIE) or getattr(request.state, 'csrf', None)
    return dict(versi=1, cap=CAP_ASET, konteks=penanda_konteks(request, akun),
                sesi=csrf.untuk_sesi(nonce, baca_token(request.cookies.get(NAMA_COOKIE)),
                                    request.cookies.get('produksi_lihat', '')),
                html=body.decode())
