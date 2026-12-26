"""Kuki wajib `Secure` di belakang proxy Railway, dan http lokal tetap bisa masuk.

TLS diakhiri di proxy: aplikasi menerima http dari alamat proxy, bukan dari
127.0.0.1, dan skema aslinya hanya ada di `X-Forwarded-Proto`. Diuji lewat
`app` utuh karena yang rusak dulu adalah sambungannya, bukan rutenya.
"""
from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.main import app
from app.web import auth, csrf, masuk_console
from app.web.security import NAMA_COOKIE

PROXY = "100.64.0.7"
HTTPS = {"X-Forwarded-Proto": "https"}


def klien(**header):
    transport = httpx.ASGITransport(app=app, client=(PROXY, 4321))
    return httpx.AsyncClient(transport=transport, base_url="http://padiflow.uji", headers=header)


@pytest.fixture
def railway(monkeypatch):
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_ID", "uji")


@pytest.fixture
def lokal(monkeypatch):
    monkeypatch.delenv("RAILWAY_ENVIRONMENT_ID", raising=False)


def kuki(balasan) -> dict[str, bool]:
    """Nama kuki → bertanda Secure atau tidak."""
    return {b.partition("=")[0]: "secure" in [x.strip().lower() for x in b.split(";")]
            for b in balasan.headers.get_list("set-cookie")}


@pytest.fixture
def bisa_masuk(monkeypatch):
    """Kredensial selalu benar; alamat yang dilihat pembatas dicatat."""
    akun = SimpleNamespace(id=7, token_version=1, sesi_pendek=False, harus_ganti_sandi=False,
                           terakhir_login=None, username="budi")
    alamat = []

    class Sesi:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def commit(self):
            pass

        async def refresh(self, _):
            pass

    async def periksa(*_):
        return akun

    async def pintu(*_):
        return None

    monkeypatch.setattr(auth, "SessionLocal", Sesi)
    monkeypatch.setattr(auth.identitas, "periksa_kredensial", periksa)
    monkeypatch.setattr(auth, "tolak_pintu", pintu)
    monkeypatch.setattr(auth.gerbang, "boleh_coba", lambda _u, ip: alamat.append(ip))
    return alamat


async def masuk(c):
    t = csrf.terbitkan_baru()
    c.cookies.set(csrf.NAMA_COOKIE, t)
    return await c.post("/masuk", data={"username": "budi", "sandi": "x",
                                        csrf.NAMA_FIELD: csrf.untuk_sesi(t, None, "")})


async def test_kuki_sesi_secure_di_railway(railway, bisa_masuk):
    async with klien(**HTTPS) as c:
        r = await masuk(c)
    assert r.status_code == 303
    k = kuki(r)
    assert NAMA_COOKIE in k and csrf.NAMA_COOKIE in k
    assert all(k[n] for n in (NAMA_COOKIE, csrf.NAMA_COOKIE, auth.COOKIE_PERANGKAT)), k


async def test_kuki_csrf_halaman_masuk_secure_di_railway(railway):
    async with klien(**HTTPS) as c:
        r = await c.get("/masuk")
    assert kuki(r) == {csrf.NAMA_COOKIE: True}


async def test_kuki_masuk_console_secure_di_railway(railway, monkeypatch):
    monkeypatch.setattr(masuk_console.mc, "aktif", lambda: True)
    monkeypatch.setattr(masuk_console.mc, "mulai", lambda: ("https://console.uji/", "s", "v"))
    async with klien(**HTTPS) as c:
        r = await c.get("/masuk/console")
    assert kuki(r)[masuk_console.KUKI] is True


async def test_pengalihan_garis_miring_tetap_https(railway):
    async with klien(**HTTPS) as c:
        r = await c.get("/masuk/")
    assert r.status_code == 307
    assert r.headers["location"] == "https://padiflow.uji/masuk"


async def test_http_lokal_tetap_bisa_masuk(lokal, bisa_masuk):
    """Kuki `Secure` di http dibuang peramban: orangnya masuk lalu terlempar lagi."""
    async with klien() as c:
        r = await masuk(c)
    assert r.status_code == 303
    assert NAMA_COOKIE in kuki(r) and not any(kuki(r).values())


async def test_header_proxy_diabaikan_di_luar_railway(lokal):
    async with klien(**HTTPS) as c:
        r = await c.get("/masuk")
    assert kuki(r) == {csrf.NAMA_COOKIE: False}


async def test_hanya_nilai_proxy_terdekat_yang_dipercaya(railway):
    async with klien(**{"X-Forwarded-Proto": "https, http"}) as c:
        r = await c.get("/masuk")
    assert kuki(r) == {csrf.NAMA_COOKIE: False}


async def test_alamat_pembatas_masuk_tidak_bisa_dipalsukan(railway, bisa_masuk):
    """Skemanya dipercaya, alamatnya tidak: kalau tidak, penebak sandi cukup
    mengganti `X-Forwarded-For` untuk memulai hitungan baru."""
    async with klien(**HTTPS, **{"X-Forwarded-For": "1.2.3.4"}) as c:
        await masuk(c)
    assert bisa_masuk == [PROXY]


def test_setiap_kuki_menyatakan_secure():
    """`/lihat-sebagai` pernah luput: kukinya tak punya atribut itu sama sekali."""
    luput = []
    for p in Path("app").rglob("*.py"):
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr == "set_cookie"
                    and "secure" not in {k.arg for k in n.keywords}):
                luput.append(f"{p}:{n.lineno}")
    assert not luput, luput
