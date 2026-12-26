"""Halaman masuk PadiFlow yang bertanya ke Console.

Console ditiru di batas HTTP dan MENYIMPAN keadaan (sandi, versi, akses)
menurut kontrak `console-identity-v2`; sisanya jalur sungguhan.
"""
import asyncio
import json

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.config import settings
from app.models import SetelanPabrik
from app.services import masuk_console as mc
from app.web import csrf
from app.web import gerbang_masuk as gerbang
from app.web.security import NAMA_COOKIE, baca_token
from hmu_identitas import peran as P
from hmu_identitas import sandi as S
from hmu_identitas.model import Akun
from tests.pg.test_riwayat_giling import _klien as _klien_dasar

pytestmark = [pytest.mark.asyncio, pytest.mark.fondasi_multi]
KUNCI = "kunci-masuk-console-hanya-untuk-pengujian-123456"
SERVER = {"Authorization": "Bearer " + KUNCI}
HTML = {"accept": "text/html"}
LAMA, BARU = "rahasia123", "rahasia-baru-9"
SALAH = "Nama pengguna atau kata sandi salah."
CABUT = "sudah dicabut"


class Console:
    def __init__(self):
        self.akun_id, self.versi, self.sandi = 0, 3, None
        self.akses, self.terhubung, self.pernah, self.pemilik = True, True, True, False
        self.mati = self.menahan = self.gagal_simpan = False
        self.tanya = []

    def _tidak(self, sebab):
        return httpx.Response(200, json={"schema": mc.SKEMA, "audience": "padiflow", "active": False, "reason": sebab})

    def _ya(self):
        return httpx.Response(200, json={
            "schema": mc.SKEMA, "audience": "padiflow", "active": True, "subject": 7, "auth_version": self.versi,
            "external_subject": str(self.akun_id), "companies": [{"company_id": 10, "external_company_id": "1"}]})

    def __call__(self, r: httpx.Request) -> httpx.Response:
        assert r.headers["authorization"] == SERVER["Authorization"]
        isi, jalur = json.loads(r.content), r.url.path.rsplit("/", 1)[1]
        self.tanya.append(jalur)
        if self.mati:
            raise httpx.ConnectError("mati")
        if self.menahan and jalur != "status":
            return httpx.Response(429, json={"code": "rate_limited"})
        if "subject" in isi:
            return self._ya() if self.akses and self.terhubung else self._tidak(None)
        if isi["external_subject"] != str(self.akun_id) or not self.pernah:
            return self._tidak("not_linked")
        if not self.terhubung or (not self.akses and self.sandi is None):
            return self._tidak("closed")
        if jalur == "status":
            return self._tidak("closed") if not self.akses else self._tidak("enroll") if self.sandi is None else self._ya()
        if jalur == "verify":
            if self.sandi is None:
                return self._tidak("enroll")
            if isi["password"] != self.sandi:
                return self._tidak("password")
            return self._ya() if self.akses else self._tidak("access")
        assert jalur == "password"
        if self.gagal_simpan:
            return httpx.Response(503, json={"code": "not_ready"})
        if not self.akses:
            return self._tidak("closed")
        lama = isi.get("current_password")
        if self.sandi is None and lama is not None:
            return self._tidak("enroll")
        if self.sandi is not None and lama is not None and lama != self.sandi:
            return self._tidak("password")
        if lama is None and self.pemilik:
            return httpx.Response(403, json={"code": "forbidden"})
        if self.sandi is not None and lama is None and not isi["replace"]:
            return httpx.Response(409, json={"code": "duplicate_or_conflict"})
        if len(isi["password"]) < (8 if self.pemilik else 6):
            return httpx.Response(400, json={"code": "invalid_input"})
        self.sandi, self.versi = isi["password"], self.versi + 1
        return self._ya()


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


async def ubah(pg, **isi):
    async with pg() as db:
        a = await db.scalar(select(Akun).order_by(Akun.id.desc()))
        for k, v in isi.items():
            setattr(a, k, v)
        await db.commit()


async def siap(c, pg, console, **isi):
    await ubah(pg, password_hash=S.hash_sandi(LAMA), **isi)
    console.akun_id = (await akun(pg)).id
    c.cookies.clear()


async def masuk(c, pg, sandi, *, nama=None, tujuan="/stok"):
    c.cookies.clear()
    gerbang.bersihkan() if hasattr(gerbang, "bersihkan") else None
    await c.get("/masuk")
    return await c.post("/masuk", data={"_csrf": c.cookies[csrf.NAMA_COOKIE], "username": nama or (await akun(pg)).username,
                                        "sandi": sandi, "tujuan": tujuan})


def berhasil(r, ke="/stok"):
    assert r.status_code == 303 and r.headers["location"] == ke and NAMA_COOKIE in r.cookies, r.text[:600]


def ditolak(r, pesan):
    assert r.status_code == 200 and pesan in r.text and NAMA_COOKIE not in r.cookies, r.text[:600]


async def ganti(c, lama, baru):
    cap = csrf.untuk_sesi(c.cookies[csrf.NAMA_COOKIE], baca_token(c.cookies[NAMA_COOKIE]), "")
    return await c.post("/ganti-sandi", data={"_csrf": cap, "sandi_lama": lama, "sandi_baru": baru, "ulangi": baru})


async def test_login_pertama_mendaftarkan_sandi_lalu_console_yang_berlaku(pg, console):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        awal = await akun(pg)
        assert "Masuk dengan Console" not in (await c.get("/masuk")).text
        ditolak(await masuk(c, pg, "salah-sekali"), SALAH)
        assert console.sandi is None and "password" not in console.tanya
        berhasil(await masuk(c, pg, LAMA))
        assert console.sandi == LAMA and console.versi == 4
        assert (await c.get("/stok", headers=HTML)).status_code == 200
        kini = await akun(pg)
        assert (kini.password_hash, kini.token_version) == (awal.password_hash, awal.token_version)
        console.tanya.clear()
        berhasil(await masuk(c, pg, LAMA))
        assert console.tanya == ["verify"]
        async with pg() as db:
            nilai = await db.scalar(select(SetelanPabrik.nilai).where(SetelanPabrik.kunci == f"sandi_console:{kini.id}"))
        assert len(nilai) == 64 and nilai not in kini.password_hash


async def test_sandi_console_menang_atas_sandi_lama(pg, console):
    async with await _klien(pg, peran=P.SUPERADMIN) as c:
        await siap(c, pg, console)
        console.sandi, console.pemilik = "sandi-pemilik-di-console", True
        ditolak(await masuk(c, pg, LAMA), SALAH)
        berhasil(await masuk(c, pg, "sandi-pemilik-di-console"))


@pytest.mark.parametrize("isi", [dict(akses=False), dict(terhubung=False)])
@pytest.mark.parametrize("terdaftar", [True, False])
async def test_akses_dicabut_menolak_masuk(pg, console, isi, terdaftar):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        if terdaftar:
            berhasil(await masuk(c, pg, LAMA))
        for k, v in isi.items():
            setattr(console, k, v)
        ditolak(await masuk(c, pg, LAMA), CABUT)
        # Pencabutan tidak diceritakan kepada orang yang tak tahu sandinya.
        ditolak(await masuk(c, pg, "salah-sekali"), SALAH)


@pytest.mark.parametrize("wajib", [True, False])
async def test_pencabutan_tetap_berlaku_sesudah_sandi_disetel_ulang(pg, console, wajib):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        berhasil(await masuk(c, pg, LAMA))
        await ubah(pg, password_hash=S.hash_sandi("sandi-awal-1"), harus_ganti_sandi=wajib)
        console.akses = False
        ditolak(await masuk(c, pg, "sandi-awal-1"), CABUT)


async def test_belum_dihubungkan_memakai_cara_lama(pg, console):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        console.pernah = False
        ditolak(await masuk(c, pg, "salah-sekali"), SALAH)
        berhasil(await masuk(c, pg, LAMA))
        assert console.sandi is None and "password" not in console.tanya
        assert (await c.get("/stok", headers=HTML)).status_code == 200


async def test_console_mati_memakai_cara_lama_dan_diperiksa_lagi_saat_pulih(pg, console):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        berhasil(await masuk(c, pg, LAMA))
        console.mati = True
        ditolak(await masuk(c, pg, "salah-sekali"), SALAH)
        berhasil(await masuk(c, pg, LAMA))
        mc.bersihkan()
        assert (await c.get("/stok", headers=HTML)).status_code == 200
        console.mati, console.akses = False, False
        mc.bersihkan()
        assert (await c.get("/stok", headers=HTML)).headers["location"] == "/masuk?pesan=console-berakhir"


async def test_console_menahan_tidak_jatuh_ke_cara_lama(pg, console):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        berhasil(await masuk(c, pg, LAMA))
        console.menahan = True
        ditolak(await masuk(c, pg, LAMA), "Terlalu banyak percobaan pada akun ini")


async def test_nama_tak_dikenal_ditanyakan_juga(pg, console):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        ditolak(await masuk(c, pg, LAMA, nama="tidak-ada"), SALAH)
        assert console.tanya == ["verify"]


async def test_akun_lokal_nonaktif_tetap_ditolak(pg, console):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console, status="nonaktif")
        ditolak(await masuk(c, pg, LAMA), "dinonaktifkan")
        assert console.sandi is None


async def test_ganti_sandi_mengubah_keduanya(pg, console):
    async with await _klien(pg, peran=P.OPERATOR) as c:
        await siap(c, pg, console)
        berhasil(await masuk(c, pg, LAMA))
        r = await ganti(c, "bukan-ini", BARU)
        assert "Kata sandi lama salah" in r.text and console.sandi == LAMA
        r = await ganti(c, LAMA, BARU)
        assert r.status_code == 303 and console.sandi == BARU, r.text[:400]
        mc.bersihkan()
        assert (await c.get("/", headers=HTML)).status_code == 200  # klaimnya ikut versi baru
        assert S.cek_sandi(BARU, (await akun(pg)).password_hash)
        ditolak(await masuk(c, pg, LAMA), SALAH)
        console.tanya.clear()
        berhasil(await masuk(c, pg, BARU))
        assert console.tanya == ["verify"]


async def test_ganti_sandi_pemilik_dibuktikan_sandi_console(pg, console):
    async with await _klien(pg, peran=P.SUPERADMIN) as c:
        await siap(c, pg, console)
        console.sandi, console.pemilik = "sandi-pemilik-di-console", True
        berhasil(await masuk(c, pg, "sandi-pemilik-di-console"))
        assert "Kata sandi lama salah" in (await ganti(c, LAMA, BARU)).text
        assert "minimal 8" in (await ganti(c, "sandi-pemilik-di-console", "tujuh77")).text
        assert (await ganti(c, "sandi-pemilik-di-console", BARU)).status_code == 303
        assert console.sandi == BARU
        # Sandi pemilik tidak bisa diambil alih dengan menyetel ulang akun PadiFlow-nya.
        await ubah(pg, password_hash=S.hash_sandi("sandi-awal-1"), harus_ganti_sandi=True)
        ditolak(await masuk(c, pg, "sandi-awal-1"), SALAH)
        berhasil(await masuk(c, pg, BARU))
        assert console.sandi == BARU and not (await akun(pg)).harus_ganti_sandi


async def test_ganti_sandi_saat_console_mati_ditunda(pg, console):
    async with await _klien(pg, peran=P.OPERATOR) as c:
        await siap(c, pg, console)
        berhasil(await masuk(c, pg, LAMA))
        console.mati = True
        assert "belum bisa diganti" in (await ganti(c, LAMA, BARU)).text
        assert S.cek_sandi(LAMA, (await akun(pg)).password_hash) and console.sandi == LAMA


async def test_sandi_awal_tidak_didaftarkan_penggantinya_ya(pg, console):
    async with await _klien(pg, peran=P.OPERATOR) as c:
        await siap(c, pg, console, harus_ganti_sandi=True)
        berhasil(await masuk(c, pg, LAMA), "/ganti-sandi")
        assert console.sandi is None
        assert (await ganti(c, "", BARU)).status_code == 303
        assert console.sandi == BARU
        berhasil(await masuk(c, pg, BARU))


async def test_sandi_yang_berubah_di_luar_halaman_ini_menggantikan_yang_di_console(pg, console):
    """Disetel ulang Super Admin, diganti dari TeraFlow, atau lewat tautan pemulihan."""
    async with await _klien(pg, peran=P.OPERATOR) as c:
        await siap(c, pg, console)
        berhasil(await masuk(c, pg, LAMA))
        a = await akun(pg)
        await ubah(pg, password_hash=S.hash_sandi(BARU), token_version=a.token_version + 1)
        # Sandi lama mati saat itu juga walau Console belum tahu.
        ditolak(await masuk(c, pg, LAMA), SALAH)
        console.mati = True
        berhasil(await masuk(c, pg, BARU))
        console.mati = False
        assert console.sandi == LAMA
        berhasil(await masuk(c, pg, BARU))
        assert console.sandi == BARU
        # Disetel ulang dengan sandi awal: penggantinya yang menyusul ke Console.
        await ubah(pg, password_hash=S.hash_sandi("sandi-awal-1"), harus_ganti_sandi=True)
        ditolak(await masuk(c, pg, BARU), SALAH)
        berhasil(await masuk(c, pg, "sandi-awal-1"), "/ganti-sandi")
        assert console.sandi == BARU
        assert (await ganti(c, "", "rahasia-ketiga-7")).status_code == 303
        assert console.sandi == "rahasia-ketiga-7"


@pytest.mark.parametrize("sebab", ["dicabut", "sandi_diganti", "akun_lain"])
async def test_pencabutan_di_console_memutus_sesi(pg, console, sebab):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        berhasil(await masuk(c, pg, LAMA))
        if sebab == "dicabut":
            console.akses = False
        elif sebab == "sandi_diganti":
            console.versi += 1
        else:
            console.akun_id += 1
        assert (await c.get("/stok", headers=HTML)).status_code == 200  # masih dalam SEGAR
        mc._ingatan.clear()
        # Permintaan latar sering tiba lebih dulu; alasannya tak boleh hilang.
        assert (await c.get("/api/keadaan")).status_code == 401
        r = await c.get("/stok", headers=HTML)
        assert r.status_code == 303 and r.headers["location"] == "/masuk?pesan=console-berakhir"
        assert "Akses Anda berakhir" in (await c.get(r.headers["location"])).text


async def test_sesi_dari_sebelum_rilis_ini_ikut_putus_saat_dicabut(pg, console):
    async with await _klien(pg, peran=P.ADMIN) as c:
        console.akun_id = (await akun(pg)).id
        assert (await c.get("/stok", headers=HTML)).status_code == 200  # terhubung, sandinya belum terdaftar
        console.terhubung = False
        mc._ingatan.clear()
        assert (await c.get("/stok", headers=HTML)).status_code == 303


async def test_console_mati_tidak_menghentikan_sesi_dan_tidak_ditanya_terus(pg, console):
    async with await _klien(pg, peran=P.ADMIN) as c:
        await siap(c, pg, console)
        berhasil(await masuk(c, pg, LAMA))
        mc._ingatan.clear()
        console.mati = True
        console.tanya.clear()
        for _ in range(3):
            assert (await c.get("/stok", headers=HTML)).status_code == 200
        assert await mc.masih_berlaku({"cs": 8, "cv": 1}, 99)
        assert len(console.tanya) == 1
        await ubah(pg, token_version=99)
        assert (await c.get("/stok", headers=HTML)).status_code == 303


async def test_banyak_permintaan_satu_pertanyaan(pg, console):
    k = {"cs": 7, "cv": 3}
    console.akun_id = 41
    assert await asyncio.gather(*(mc.masih_berlaku(k, 41) for _ in range(12))) == [True] * 12
    assert len(console.tanya) == 1


async def test_perpanjangan_tetap_membawa_klaim_console(pg, console):
    async with await _klien(pg, peran=P.OPERATOR) as c:
        await siap(c, pg, console, mode_perangkat="bersama")
        berhasil(await masuk(c, pg, LAMA))
        r = await c.get("/", headers=HTML)
        assert NAMA_COOKIE in r.cookies
        console.versi += 1
        mc._ingatan.clear()
        assert (await c.get("/", headers=HTML)).headers["location"] == "/masuk?pesan=console-berakhir"


async def test_saklar_mati_kembali_ke_cara_lama(pg):
    assert not mc.aktif()
    async with await _klien(pg, peran=P.ADMIN) as c:
        await ubah(pg, password_hash=S.hash_sandi(LAMA))
        berhasil(await masuk(c, pg, LAMA))
        assert (await c.get("/masuk/console")).status_code in (303, 401, 404)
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


async def sidik(pg):
    async with pg() as db:
        return await db.scalar(select(SetelanPabrik.nilai).where(SetelanPabrik.kunci == f"sandi_console:{(await akun(pg)).id}"))


PEMILIK = "sandi-pemilik-di-console"


async def _pemilik(c, pg, console, *, pernah_masuk):
    await siap(c, pg, console)
    console.sandi, console.pemilik = PEMILIK, True
    if pernah_masuk:
        berhasil(await masuk(c, pg, PEMILIK))
        assert (await sidik(pg)).startswith("console:")


@pytest.mark.parametrize("pernah_masuk", [True, False])
async def test_reset_pemilik_tidak_berlaku_saat_console_mati_maupun_pulih(pg, console, pernah_masuk):
    async with await _klien(pg, peran=P.SUPERADMIN) as c:
        await _pemilik(c, pg, console, pernah_masuk=pernah_masuk)
        await ubah(pg, password_hash=S.hash_sandi("sandi-awal-1"), harus_ganti_sandi=True)
        semula = await sidik(pg)
        console.mati = True
        ditolak(await masuk(c, pg, "sandi-awal-1"), "tidak terjangkau")
        ditolak(await masuk(c, pg, "salah-sekali"), SALAH)
        console.mati = False
        ditolak(await masuk(c, pg, "sandi-awal-1"), SALAH)
        assert await sidik(pg) == semula and console.sandi == PEMILIK
        berhasil(await masuk(c, pg, PEMILIK))


async def test_formulir_wajib_ganti_tidak_mengambil_alih_pemilik(pg, console):
    """Temuan P1 di #222: sesi sudah terbuka, Console pulih sebelum formulirnya dikirim."""
    async with await _klien(pg, peran=P.SUPERADMIN) as c:
        await siap(c, pg, console, harus_ganti_sandi=True)
        console.pernah = False
        berhasil(await masuk(c, pg, LAMA), "/ganti-sandi")
        console.pernah, console.sandi, console.pemilik = True, PEMILIK, True
        hash_lama = (await akun(pg)).password_hash
        console.mati = True
        assert "belum bisa diganti" in (await ganti(c, "", BARU)).text
        console.mati = False
        assert "diatur di Console" in (await ganti(c, "", BARU)).text
        assert (await akun(pg)).password_hash == hash_lama and await sidik(pg) is None
        ditolak(await masuk(c, pg, BARU), SALAH)
        ditolak(await masuk(c, pg, LAMA), SALAH)
        berhasil(await masuk(c, pg, PEMILIK))


async def test_sandi_pemilik_yang_sama_tetap_dikenali_milik_console(pg, console):
    async with await _klien(pg, peran=P.SUPERADMIN) as c:
        await siap(c, pg, console)
        console.sandi, console.pemilik = LAMA, True
        berhasil(await masuk(c, pg, LAMA))
        assert (await sidik(pg)).startswith("console:")
        console.mati = True
        berhasil(await masuk(c, pg, LAMA))  # sandi lokal yang tak berubah tetap jalan darurat


async def test_penjaga_setel_ulang(pg, console):
    from app.services.masuk_akun import pastikan_boleh_disetel
    from hmu_identitas.masuk import Tolak

    async def boleh():
        async with pg() as db:
            try:
                await pastikan_boleh_disetel(db, console.akun_id)
            except Tolak as e:
                return e.kode
        return 200
    async with await _klien(pg, peran=P.SUPERADMIN) as c:
        await siap(c, pg, console)
        assert await boleh() == 200  # akun biasa yang belum terdaftar
        console.mati = True
        assert await boleh() == 503
        console.mati, console.sandi, console.pemilik = False, PEMILIK, True
        assert await boleh() == 403
        console.sandi, console.pemilik = None, False
        berhasil(await masuk(c, pg, LAMA))
        console.mati = True
        assert await boleh() == 200  # akun biasa terdaftar tetap bisa dipulihkan


async def test_reset_lewat_layar_pengguna_menolak_akun_milik_console(pg, console):
    async with await _klien(pg, peran=P.SUPERADMIN) as c:
        await _pemilik(c, pg, console, pernah_masuk=True)
        a = await akun(pg)
        cap = csrf.untuk_sesi(c.cookies[csrf.NAMA_COOKIE], baca_token(c.cookies[NAMA_COOKIE]), "")
        r = await c.post("/pengguna/reset", data={"_csrf": cap, "akun_id": a.id})
        assert "diatur di Console" in r.text and (await akun(pg)).password_hash == a.password_hash


async def test_pendaftaran_yang_terputus_selesai_pada_login_berikutnya(pg, console):
    """Console sudah menyimpan sandinya, jawabannya tak pernah tiba."""
    async with await _klien(pg, peran=P.OPERATOR) as c:
        await siap(c, pg, console)
        console.sandi, console.gagal_simpan = LAMA, True
        berhasil(await masuk(c, pg, LAMA))
        assert await sidik(pg) is None
        console.gagal_simpan = False
        berhasil(await masuk(c, pg, LAMA))
        nilai = await sidik(pg)
        assert len(nilai) == 64
        console.menahan = True  # gagal menyamakan tidak menyentuh sidik
        await ubah(pg, password_hash=S.hash_sandi(BARU))
        berhasil(await masuk(c, pg, BARU))
        assert await sidik(pg) == nilai and console.sandi == LAMA


# ─────────────── Status sandi untuk TeraFlow ───────────────

async def _dari_teraflow(pg, monkeypatch, cara, isi=None, akhir="sandi-console"):
    monkeypatch.setattr(settings, "internal_api_token", "token-internal-uji")
    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://uji") as t:
        return await t.request(cara, f"/internal/akun/{(await akun(pg)).id}/{akhir}", json=isi,
                               headers={"X-Internal-Token": "token-internal-uji"})


async def test_teraflow_membaca_dan_mencatat_status_sandi(pg, console, monkeypatch):
    import hashlib
    async with await _klien(pg, peran=P.OPERATOR) as c:
        await siap(c, pg, console)
        d = (await _dari_teraflow(pg, monkeypatch, "GET")).json()
        kini = hashlib.sha256(("console:" + (await akun(pg)).password_hash).encode()).hexdigest()
        assert (d["keadaan"], d["sidik"]) == ("belum", kini)
        assert (await _dari_teraflow(pg, monkeypatch, "POST", {"sidik": "0" * 64})).status_code == 409
        assert await sidik(pg) is None
        assert (await _dari_teraflow(pg, monkeypatch, "POST", {"sidik": kini})).status_code == 200
        assert (await _dari_teraflow(pg, monkeypatch, "GET")).json()["keadaan"] == "sama"
        await ubah(pg, password_hash=S.hash_sandi(BARU))
        assert (await _dari_teraflow(pg, monkeypatch, "GET")).json()["keadaan"] == "berubah"


async def test_ganti_sandi_dari_teraflow_tak_mengambil_alih_pemilik(pg, console, monkeypatch):
    async with await _klien(pg, peran=P.SUPERADMIN) as c:
        await _pemilik(c, pg, console, pernah_masuk=True)
        a = await akun(pg)
        isi = {"versi": a.token_version, "hash": S.hash_sandi("sandi-titipan")}
        assert (await _dari_teraflow(pg, monkeypatch, "POST", isi, "sandi")).status_code == 409
        assert (await akun(pg)).password_hash == a.password_hash
        # Console sudah membuktikan sandi lamanya: hash menyusul, tetap milik Console.
        r = await _dari_teraflow(pg, monkeypatch, "POST", {**isi, "console": True}, "sandi")
        assert r.json()["versi"] == a.token_version + 1
        assert (await _dari_teraflow(pg, monkeypatch, "GET")).json()["keadaan"] == "console"


async def test_ganti_sandi_dari_teraflow_untuk_akun_biasa(pg, console, monkeypatch):
    async with await _klien(pg, peran=P.OPERATOR) as c:
        await siap(c, pg, console)
        berhasil(await masuk(c, pg, LAMA))
        isi = {"versi": (await akun(pg)).token_version, "hash": S.hash_sandi(BARU)}
        assert (await _dari_teraflow(pg, monkeypatch, "POST", isi, "sandi")).status_code == 200
        assert (await _dari_teraflow(pg, monkeypatch, "GET")).json()["keadaan"] == "berubah"
