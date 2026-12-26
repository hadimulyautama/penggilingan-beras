"""Masuk dengan Console: Console ditiru di batas HTTP, sisanya jalur sungguhan."""
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.config import settings
from app.services import masuk_console as mc
from app.web.security import NAMA_COOKIE
from hmu_identitas import peran as P
from hmu_identitas.model import Akun
from tests.pg.test_riwayat_giling import _klien as _klien_dasar

pytestmark = [pytest.mark.asyncio, pytest.mark.fondasi_multi]
KUNCI = "kunci-masuk-console-hanya-untuk-pengujian-123456"
SERVER = {"Authorization": "Bearer " + KUNCI}
HTML = {"accept": "text/html"}


class Console:
    """Menjawab seperti kontrak `console-identity-v2`; menghitung pertanyaannya."""

    def __init__(self):
        self.akun_id, self.versi, self.keadaan, self.tanya, self.tantangan = 0, 3, "boleh", 0, ""

    def __call__(self, r: httpx.Request) -> httpx.Response:
        import json
        assert r.headers["authorization"] == SERVER["Authorization"]
        isi = json.loads(r.content)
        if self.keadaan == "mati":
            raise httpx.ConnectError("mati")
        if self.keadaan == "galat":
            return httpx.Response(503, json={"code": "not_ready"})
        ya = {"schema": mc.SKEMA, "audience": "padiflow", "active": True, "subject": 7, "auth_version": self.versi,
              "external_subject": str(self.akun_id), "companies": [{"company_id": 10, "external_company_id": "1"}]}
        if r.url.path.endswith("/status"):
            self.tanya += 1
            return httpx.Response(200, json=ya if self.keadaan == "boleh" else {
                "schema": mc.SKEMA, "audience": "padiflow", "active": False, "subject": 7})
        if self.keadaan == "tolak":
            return httpx.Response(403, json={"code": "app_not_linked"})
        if isi["code"] != "kode-sah" or mc.tantangan(isi["verifier"]) != self.tantangan:
            return httpx.Response(410, json={"code": "expired"})
        return httpx.Response(200, json=ya)


@pytest.fixture
def console(monkeypatch):
    monkeypatch.setattr(settings, "console_masuk_url", "https://console.uji")
    monkeypatch.setattr(settings, "console_masuk_secret", SecretStr(KUNCI))
    tiruan = Console()
    monkeypatch.setattr(mc, "_klien", lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(tiruan), base_url="https://console.uji"))
    mc.bersihkan()
    yield tiruan
    mc.bersihkan()


async def _klien(pg, **isi):
    c = await _klien_dasar(pg, **isi)
    c.follow_redirects = False
    return c


async def akun(pg):
    async with pg() as db:
        return await db.scalar(select(Akun).order_by(Akun.id.desc()))


async def masuk(c, console, *, next=""):
    r = await c.get("/masuk/console" + next)
    assert r.status_code == 303
    q = parse_qs(urlsplit(r.headers["location"]).query)
    console.tantangan = q["tantangan"][0]
    return await c.get("/masuk/console/kembali", params={"kode": "kode-sah", "state": q["state"][0]})


async def siap(c, pg, console):
    console.akun_id = (await akun(pg)).id
    c.cookies.clear()


async def test_masuk_lalu_kembali_ke_tujuan_tanpa_mengubah_akun(pg, console):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        lama = await akun(pg)
        assert "Masuk dengan Console" in (await c.get("/masuk")).text
        r = await masuk(c, console, next="?next=/stok")
        assert r.status_code == 303 and r.headers["location"] == "/stok", r.text
        assert (await c.get("/stok", headers=HTML)).status_code == 200
        baru = await akun(pg)
        assert baru.terakhir_login and (baru.password_hash, baru.token_version) == (lama.password_hash, lama.token_version)
        assert console.tanya == 0


async def test_state_kode_dan_kuki_asing_ditolak(pg, console):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        q = parse_qs(urlsplit((await c.get("/masuk/console")).headers["location"]).query)
        console.tantangan = q["tantangan"][0]
        for kode, state in (("kode-sah", "lain"), ("kode-sah", "é"), ("kode-lain", q["state"][0])):
            r = await c.get("/masuk/console/kembali", params={"kode": kode, "state": state})
            assert r.status_code == 200 and "sudah habis" in r.text and NAMA_COOKIE not in r.cookies
        # Kukinya dibuang pada kegagalan: kode yang sah pun tak bisa dipakai lagi.
        r = await c.get("/masuk/console/kembali", params={"kode": "kode-sah", "state": q["state"][0]})
        assert NAMA_COOKIE not in r.cookies


@pytest.mark.parametrize("keadaan,pesan", [("tolak", "belum terhubung"), ("mati", "belum bisa dihubungi"), ("galat", "belum bisa dihubungi")])
async def test_console_menolak_atau_mati_saat_masuk(pg, console, keadaan, pesan):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        console.keadaan = keadaan
        r = await masuk(c, console)
        assert pesan in r.text and 'name="sandi"' in r.text and NAMA_COOKIE not in r.cookies


async def test_akun_lokal_nonaktif_tetap_ditolak(pg, console):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        async with pg() as db:
            (await db.scalar(select(Akun))).status = "nonaktif"
            await db.commit()
        r = await masuk(c, console)
        assert "tidak aktif" in r.text and NAMA_COOKIE not in r.cookies


@pytest.mark.parametrize("ubah", ["dicabut", "sandi_diganti", "akun_lain"])
async def test_pencabutan_di_console_memutus_sesi(pg, console, ubah):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        await masuk(c, console)
        if ubah == "dicabut":
            console.keadaan = "tolak"
        elif ubah == "sandi_diganti":
            console.versi += 1
        else:
            console.akun_id += 1
        assert (await c.get("/stok", headers=HTML)).status_code == 200  # masih dalam SEGAR
        mc._ingatan.clear()
        r = await c.get("/stok", headers=HTML)
        assert r.status_code == 303 and r.headers["location"] == "/masuk?pesan=console-berakhir"
        assert "Akses Console Anda berakhir" in (await c.get(r.headers["location"])).text


async def test_console_mati_tidak_menghentikan_sesi_yang_berjalan(pg, console):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        await masuk(c, console)
        mc._ingatan.clear()
        console.keadaan = "mati"
        assert (await c.get("/stok", headers=HTML)).status_code == 200
        # Saklar akun lokal tetap berlaku selama Console mati.
        async with pg() as db:
            (await db.scalar(select(Akun))).token_version += 1
            await db.commit()
        assert (await c.get("/stok", headers=HTML)).status_code == 303


async def test_banyak_permintaan_satu_pertanyaan(pg, console):
    import asyncio
    k = {"cs": 7, "cv": 3}
    console.akun_id = 41
    assert await asyncio.gather(*(mc.masih_berlaku(k, 41) for _ in range(12))) == [True] * 12
    assert console.tanya == 1


async def test_perpanjangan_dan_ganti_sandi_tetap_membawa_klaim_console(pg, console):
    async with await _klien(pg, peran=P.OPERATOR) as c:
        await siap(c, pg, console)
        async with pg() as db:
            (await db.scalar(select(Akun))).mode_perangkat = "bersama"
            await db.commit()
        await masuk(c, console)
        r = await c.get("/", headers=HTML)
        assert NAMA_COOKIE in r.cookies
        from app.web import csrf
        from app.web.security import baca_token
        cap = csrf.untuk_sesi(c.cookies[csrf.NAMA_COOKIE], baca_token(c.cookies[NAMA_COOKIE]), "")
        r = await c.post("/ganti-sandi", data={"_csrf": cap, "sandi_lama": "rahasia123", "sandi_baru": "rahasia-baru-9", "ulangi": "rahasia-baru-9"})
        assert r.status_code == 303 and NAMA_COOKIE in r.cookies, r.text[:300]
        console.keadaan = "tolak"
        mc._ingatan.clear()
        assert (await c.get("/", headers=HTML)).headers["location"] == "/masuk?pesan=console-berakhir"


async def test_login_lama_tidak_bertanya_ke_console(pg, console):
    async with await _klien(pg, peran=P.ADMIN) as c:
        console.keadaan = "tolak"
        assert (await c.get("/stok", headers=HTML)).status_code == 200
        assert console.tanya == 0


async def test_saklar_mati_tidak_menyisakan_pintu(pg):
    assert not mc.aktif()
    async with await _klien(pg, peran=P.ADMIN) as c:
        c.cookies.delete(NAMA_COOKIE)
        assert "Masuk dengan Console" not in (await c.get("/masuk")).text
        assert (await c.get("/masuk/console")).headers["location"] == "/masuk"
        assert (await c.get("/internal/console/v2/akun", headers=SERVER)).status_code == 503


async def test_daftar_akun_hanya_untuk_server_console(pg, console):
    async with await _klien(pg, peran=P.ADMIN) as c:
        a = await akun(pg)
        for h in ({}, {"Authorization": "Bearer salah"}, {"Authorization": KUNCI}):
            assert (await c.get("/internal/console/v2/akun", headers=h)).status_code == 403
        r = await c.get("/internal/console/v2/akun", headers=SERVER, params={"cari": a.username, "ukuran": 10})
        assert r.json()["jumlah"] == 1 and r.json()["akun"] == [
            {"akun_id": a.id, "username": a.username, "nama": a.nama, "peran": P.ADMIN, "aktif": True}]
        assert "password" not in r.text and "sandi" not in r.text
        assert (await c.get("/internal/console/v2/akun", headers=SERVER, params={"cari": "%"})).json()["jumlah"] == 0
        assert (await c.get("/internal/console/v2/akun?ukuran=7", headers=SERVER)).status_code == 422
        assert (await c.get(f"/internal/console/v2/akun/{a.id}", headers=SERVER)).json()["akun"]["akun_id"] == a.id
        assert (await c.get("/internal/console/v2/akun/999999", headers=SERVER)).status_code == 404


async def test_kuki_sementara_tidak_bisa_dipakai_sebagai_sesi(pg, console):
    """Kuki ini diberikan kepada siapa pun yang membuka /masuk/console, tanpa login."""
    from app.web.masuk_console import KUKI
    from app.web.security import baca_token
    c = await _klien(pg, peran=P.SUPERADMIN)
    c.cookies.clear()
    r = await c.get("/masuk/console")
    sementara = r.cookies[KUKI]
    assert baca_token(sementara) is None
    c.cookies.clear()
    c.cookies.set(NAMA_COOKIE, sementara)
    assert (await c.get("/api/keadaan")).status_code == 401


async def test_permintaan_latar_tidak_menghilangkan_alasan_berakhir(pg, console):
    """Halaman yang masih terbuka bertanya lebih dulu daripada ketukan orangnya."""
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        await masuk(c, console)
        console.keadaan = "tolak"
        mc._ingatan.clear()
        assert (await c.get("/api/keadaan")).status_code == 401
        r = await c.get("/stok", headers=HTML)
        assert r.headers["location"] == "/masuk?pesan=console-berakhir"
        # Tetap terkunci walau alamat masuk dibuka langsung, dan tidak berputar.
        assert (await c.get("/api/keadaan")).status_code == 401
        assert (await c.get("/masuk")).status_code == 200
