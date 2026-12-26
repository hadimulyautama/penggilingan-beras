"""Batas percobaan masuk mengikuti pengunjung, dan berlaku di semua proses.

Dua cacat yang dijaga di sini tidak terlihat pada satu proses di localhost:
di Railway alamat soket adalah alamat proxy, dan web berjalan empat proses.
"""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import httpx
import pytest

from app.main import app
from app.web import auth, csrf
from app.web import gerbang_masuk as gm
from app.web.portal import auth as portal

PROXY = "100.64.0.7"
KORBAN, PENYERANG = "198.51.100.10", "203.0.113.66"


@pytest.fixture(autouse=True)
def bersih(monkeypatch):
    monkeypatch.delenv("HMU_GERBANG_MASUK", raising=False)
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_ID", "uji")
    gm.bersihkan()
    yield
    monkeypatch.delenv("HMU_GERBANG_MASUK", raising=False)
    gm.bersihkan()


@pytest.fixture(params=["staf", "portal"])
def coba(request, monkeypatch):
    """Satu percobaan masuk dengan sandi salah; True bila ditahan pembatas."""
    class Sesi:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def scalar(self, *_):
            return None

    async def tolak(*_):
        raise auth.identitas.Tolak("Nama pengguna atau kata sandi salah.", 401)

    async def salah(*_):
        return False

    monkeypatch.setattr(auth, "SessionLocal", Sesi)
    monkeypatch.setattr(portal, "SessionLocal", Sesi)
    monkeypatch.setattr(auth.identitas, "periksa_kredensial", tolak)
    monkeypatch.setattr(portal, "cek_sandi_async", salah)
    staf = request.param == "staf"

    async def kirim(ip: str | None, proxy: str = PROXY, **header) -> bool:
        if ip:
            header["X-Real-IP"] = ip
        t = csrf.terbitkan_baru()
        tanda = csrf.untuk_sesi(t, None, "" if staf else "portal-pelanggan")
        async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=(proxy, 4321)),
                base_url="http://padiflow.uji", headers=header) as c:
            c.cookies.set(csrf.NAMA_COOKIE, t)
            r = await c.post("/masuk" if staf else "/pelanggan/masuk",
                             data={"username": "budi", "sandi": "x", csrf.NAMA_FIELD: tanda})
        ditahan = "Terlalu banyak percobaan" in r.text
        assert ditahan or "sandi" in r.text and r.status_code in (200, 401), (r.status_code, r.text[:300])
        return ditahan
    return kirim


async def test_penyerang_tidak_mengunci_korban(coba):
    """Keduanya datang lewat alamat proxy yang sama."""
    for _ in range(gm.BATAS_GAGAL):
        assert not await coba(PENYERANG)
    assert await coba(PENYERANG)
    assert not await coba(KORBAN)


async def test_alamat_proxy_berganti_tidak_memulai_hitungan_baru(coba):
    for n in range(gm.BATAS_GAGAL):
        assert not await coba(PENYERANG, proxy=f"100.64.0.{n + 1}")
    assert await coba(PENYERANG, proxy="100.64.0.99")


async def test_x_forwarded_for_tidak_dibaca(coba):
    for n in range(gm.BATAS_GAGAL):
        assert not await coba(PENYERANG, **{"X-Forwarded-For": f"1.2.3.{n}"})
    assert await coba(PENYERANG, **{"X-Forwarded-For": "1.2.3.99"})


async def test_x_real_ip_diabaikan_di_luar_railway(coba, monkeypatch):
    """Tanpa proxy yang menimpanya, header itu kiriman pengunjung sendiri."""
    monkeypatch.delenv("RAILWAY_ENVIRONMENT_ID")
    for n in range(gm.BATAS_GAGAL):
        assert not await coba(f"1.2.3.{n}")
    assert await coba("1.2.3.99")


@pytest.mark.parametrize("nilai,hasil", [
    ([" 198.51.100.10 "], "198.51.100.10"),
    (["2001:db8:1:2:aaaa::1"], "2001:db8:1:2::/64"),
    (["2001:db8:1:2:bbbb::9"], "2001:db8:1:2::/64"),
    (["::ffff:198.51.100.10"], "198.51.100.10"),
    (["bukan alamat"], PROXY),
    (["1.2.3.4, 5.6.7.8"], PROXY),
    (["1.2.3.4", "5.6.7.8"], PROXY),
    ([], PROXY),
])
def test_bentuk_alamat(nilai, hasil):
    from starlette.requests import Request
    r = Request({"type": "http", "client": (PROXY, 1),
                 "headers": [(b"x-real-ip", v.encode()) for v in nilai]})
    assert gm.alamat(r) == hasil


# ────────────────────── satu hitungan untuk semua proses ──────────────────────

def di_proses_lain(kode: str) -> str:
    r = subprocess.run([sys.executable, "-c", "from app.web import gerbang_masuk as g\n" + kode],
                       env={**os.environ}, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture
def bersama(tmp_path, monkeypatch):
    monkeypatch.setenv("HMU_GERBANG_MASUK", str(tmp_path / "gerbang.db"))


def test_kegagalan_di_proses_lain_ikut_dihitung(bersama):
    for _ in range(gm.BATAS_GAGAL - 1):
        di_proses_lain("g.catat_gagal('budi','ip')")
    assert gm.boleh_coba("budi", "ip") is None
    gm.catat_gagal("budi", "ip")
    assert gm.boleh_coba("budi", "ip") > 0
    assert di_proses_lain("print(g.boleh_coba('budi','ip') is None)") == "False"
    assert di_proses_lain("print(g.boleh_coba('sari','ip') is None)") == "True"


def test_masuk_berhasil_di_proses_lain_menghapus_hitungan(bersama):
    for _ in range(gm.BATAS_GAGAL):
        gm.catat_gagal("budi", "ip")
    di_proses_lain("g.catat_berhasil('budi','ip')")
    assert gm.boleh_coba("budi", "ip") is None


def test_pembukaan_admin_berlaku_sekali_untuk_semua_proses(bersama):
    for _ in range(gm.BATAS_GAGAL):
        gm.catat_gagal("budi", "ip")
        gm.catat_gagal("sari", "ip")
    di_proses_lain("g.pakai_generasi('budi',1)")
    assert gm.boleh_coba("budi", "ip") is None
    assert gm.boleh_coba("sari", "ip") is not None
    # Proses yang baru melihat generasi itu tidak menghapus hitungan baru.
    for _ in range(gm.BATAS_GAGAL):
        gm.catat_gagal("budi", "ip")
    gm.pakai_generasi("budi", 1)
    di_proses_lain("g.pakai_generasi('budi',1)")
    assert gm.boleh_coba("budi", "ip") is not None


def test_tulisan_serentak_tidak_hilang(bersama, tmp_path):
    kode = "from app.web import gerbang_masuk as g\nfor _ in range(50): g.catat_gagal('budi','ip')"
    anak = [subprocess.Popen([sys.executable, "-c", kode], env={**os.environ}) for _ in range(4)]
    assert [p.wait(timeout=60) for p in anak] == [0] * 4
    with sqlite3.connect(tmp_path / "gerbang.db") as db:
        assert db.execute("SELECT COUNT(*) FROM gagal").fetchone() == (200,)


def test_berkas_terganggu_tetap_membatasi_dan_tidak_menutup_pintu(tmp_path, monkeypatch):
    monkeypatch.setenv("HMU_GERBANG_MASUK", str(tmp_path / "tak-ada" / "gerbang.db"))
    assert gm.boleh_coba("budi", "ip") is None
    for _ in range(gm.BATAS_GAGAL):
        gm.catat_gagal("budi", "ip")
    assert gm.boleh_coba("budi", "ip") is not None


def test_kegagalan_saat_berkas_terkunci_tulis_tetap_dihitung(bersama, tmp_path):
    """Berkas masih terbaca, jadi hitungan di memori harus ikut diperiksa."""
    gm.catat_gagal("budi", "ip")
    with sqlite3.connect(tmp_path / "gerbang.db", isolation_level=None) as kunci:
        kunci.execute("BEGIN IMMEDIATE")
        for _ in range(gm.BATAS_GAGAL - 1):
            assert gm.boleh_coba("budi", "ip") is None
            gm.catat_gagal("budi", "ip")
        assert gm.boleh_coba("budi", "ip") is not None
        kunci.execute("ROLLBACK")
    assert gm.boleh_coba("budi", "ip") is not None
    gm.pakai_generasi("budi", 1)
    assert gm.boleh_coba("budi", "ip") is None


def test_pembukaan_bersamaan_tidak_menghapus_hitungan_baru(bersama, monkeypatch):
    """Proses lain menyelesaikan pembukaan yang sama sesudah generasi lama dibaca."""
    asli = gm._buka
    disela = []

    class Sela:
        def __init__(self, db):
            self.db = db

        def __getattr__(self, nama):
            return getattr(self.db, nama)

        def execute(self, sql, *nilai):
            hasil = self.db.execute(sql, *nilai)
            if "SELECT versi" not in sql or disela:
                return hasil
            baris = hasil.fetchone()
            disela.append(1)
            di_proses_lain("g.pakai_generasi('budi',1)\nfor _ in range(5): g.catat_gagal('budi','ip')")
            return SimpleNamespace(fetchone=lambda: baris)

    monkeypatch.setattr(gm, "_buka", lambda lokasi: asli(lokasi) if lokasi == ":memory:" else Sela(asli(lokasi)))
    gm.pakai_generasi("budi", 1)
    assert disela and gm.boleh_coba("budi", "ip") is not None


def test_hitungan_lama_dibuang(monkeypatch):
    kini = [1000.0]
    monkeypatch.setattr(gm, "time", SimpleNamespace(monotonic=lambda: kini[0]))
    for _ in range(gm.BATAS_GAGAL):
        gm.catat_gagal("budi", "ip")
    assert gm.boleh_coba("budi", "ip") == gm.JEDA_DETIK
    kini[0] += gm.JEDA_DETIK
    assert gm.boleh_coba("budi", "ip") is None
    kini[0] += gm.UMUR_DETIK
    gm.catat_gagal("sari", "ip")
    assert gm._buka(":memory:").execute("SELECT nama FROM gagal").fetchall() == [("sari",)]
