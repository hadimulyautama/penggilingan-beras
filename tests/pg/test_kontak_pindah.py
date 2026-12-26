"""Kepemilikan kontak pindah ke Console, dan sesudahnya hanya penerima yang menulis.

Console-nya tiruan. Server aslinya diuji di repo website, `tests/qa_console_contacts.py`."""
import json

import httpx
import pytest
from sqlalchemy import text

from app import database
from app.config import settings
from app.penggilingan.gudang1.services.purchase import find_or_create_pelanggan, find_or_create_supplier
from app.services import kontak_console as k
from app.services.kontak_pemilik import milik_console


class Console:
    def __init__(self):
        self.pemilik, self.kontak, self.serah, self.sebab = "application", [], [], None

    def jawab(self, r: httpx.Request) -> httpx.Response:
        if r.method == "GET":
            sejak = int(r.url.params["after"])
            isi = [d for d in self.kontak if d["sequence"] > sejak]
            return httpx.Response(200, json={"schema": k.SKEMA, "writer": self.pemilik, "source": "kledo", "has_more": False,
                                             "items": isi, "last_sequence": max([sejak, *(d["sequence"] for d in isi)])})
        d = json.loads(r.content)
        if r.url.path.endswith("/handover"):
            if self.sebab:
                return httpx.Response(409, json={"code": self.sebab})
            self.serah.append(d)
            self.pemilik = "console"
            return httpx.Response(200, json={"writer": "console"})
        for i in d["items"]:
            self.simpan(i.pop("kledo"), **i)
        return httpx.Response(200, json={"skipped": 0})

    def simpan(self, kledo, id=None, active=True, **isi):
        id = id or len(self.kontak) + 1
        self.kontak = [d for d in self.kontak if d["id"] != id] + [{
            "id": id, "active": active, "links": [{"system": "kledo", "number": kledo}] if kledo else [],
            "sequence": max([0, *(d["sequence"] for d in self.kontak)]) + 1, **isi}]


@pytest.fixture
def console(monkeypatch):
    c = Console()
    monkeypatch.setattr(k.console, "klien", lambda: httpx.AsyncClient(
        base_url="http://console.uji", transport=httpx.MockTransport(c.jawab)))
    monkeypatch.setattr(settings, "kontak_pemilik", "console")
    return c


async def _sql(q):
    async with database.SessionLocal() as db:
        r = await db.execute(text(q))
        hasil = r.all() if r.returns_rows else None
        await db.commit()
        return hasil


@pytest.mark.asyncio
async def test_pindah_bila_cocok_lalu_hanya_penerima_yang_menulis(pg, console):
    await _sql("INSERT INTO suppliers(id,nama_supplier,status,kledo_contact_id) VALUES(3,'Agus','aktif',501),(9,'Budi','aktif',502)")
    await _sql("INSERT INTO pelanggan(id,nama_pelanggan,status,kledo_contact_id) VALUES(4,'Agus','aktif',501)")
    await _sql("SELECT setval(pg_get_serial_sequence('suppliers','id'),12)")
    p, console.sebab = k.Penyalin(1), "kledo_unreachable"
    with pytest.raises(k.KontakTertunda, match="kledo_unreachable"):
        await p.putaran()
    async with database.SessionLocal() as db:
        assert not await milik_console(db)
    console.sebab = None
    h = await p.putaran()
    assert (h["pemilik"], h["selisih"]) == ("console", 0)
    # Nomor 10–12 pernah terbit walau barisnya sudah tak ada.
    assert console.serah == [{"external_company_id": "1", "last_sequence": 2, "last_supplier": 12, "last_pelanggan": 4}]

    for tulis in ("INSERT INTO suppliers(nama_supplier) VALUES('Gelap')", "UPDATE pelanggan SET alamat='x'", "DELETE FROM suppliers"):
        with pytest.raises(Exception, match="Kontak dikelola di Console"):
            await _sql(tulis)
    async with database.SessionLocal() as db:
        assert (await find_or_create_supplier(db, "agus"))[0].id == 3
        for cari in (find_or_create_supplier, find_or_create_pelanggan):
            with pytest.raises(ValueError, match="belum ada di daftar kontak"):
                await cari(db, "Orang Baru")

    peran = lambda **n: [{"role": r, "number": abs(x), "active": x > 0} for r, x in n.items()]
    console.simpan(501, id=1, name="Agus Baru", phone="0812", address=None, roles=peran(supplier=3, pelanggan=4))
    console.simpan(502, id=2, name="Budi", phone=None, address=None, roles=peran(supplier=9), active=False)
    console.simpan(503, name="Citra", phone=None, address="Kudus", roles=peran(supplier=13))
    settings.kontak_pemilik = "padiflow"          # variabelnya dicabut: tetap mengikuti Console
    h = await p.putaran()
    assert (h["pemilik"], h["kontak"], h["selisih"]) == ("console", 3, 0)
    assert [tuple(r) for r in await _sql("SELECT id,nama_supplier,no_telfon,alamat,status,kledo_contact_id FROM suppliers ORDER BY id")] == [
        (3, "Agus Baru", "0812", None, "aktif", 501), (9, "Budi", None, None, "nonaktif", 502), (13, "Citra", None, "Kudus", "aktif", 503)]
    assert (await _sql("SELECT nama_pelanggan FROM pelanggan"))[0][0] == "Agus Baru"
    assert (await _sql("SELECT nextval(pg_get_serial_sequence('suppliers','id'))"))[0][0] == 14

    # Nama yang bentrok menahan barisnya sendiri saja, dan terlihat.
    console.simpan(504, name="CITRA", phone=None, address=None, roles=peran(supplier=14))
    console.simpan(505, name="Dewi", phone=None, address=None, roles=peran(supplier=15))
    h = await p.putaran()
    assert (h["selisih"], h["ditolak"]) == (1, 1) and (await _sql("SELECT count(*) FROM suppliers WHERE id=15"))[0][0] == 1


@pytest.mark.asyncio
async def test_belum_diminta_berarti_tidak_pindah(pg, console):
    settings.kontak_pemilik = ""
    await _sql("INSERT INTO suppliers(nama_supplier,status) VALUES('Agus','aktif')")
    h = await k.Penyalin(1).putaran()
    assert (h["pemilik"], h["selisih"], console.serah) == ("padiflow", 0, [])
    async with database.SessionLocal() as db:
        assert (await find_or_create_supplier(db, "Orang Baru"))[1]
