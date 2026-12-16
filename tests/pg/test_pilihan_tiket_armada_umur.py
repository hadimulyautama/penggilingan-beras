"""HTTP read delta: local 14-day cutoff without changing history or stock."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text
from app.models import User
from app.services import barang_keluar as bk, pilihan_tiket_armada as pilihan
from tests.pg.test_barang_keluar import gudang, _klien, _tiket, _perintah, _stok

pytestmark = pytest.mark.asyncio


def freeze_local(monkeypatch):
    # At 00:05 WIB the UTC date is still the previous day.
    now = datetime(2026, 12, 16, 0, 5, tzinfo=ZoneInfo("Asia/Jakarta"))
    monkeypatch.setattr(pilihan, "now_local", lambda: now)
    return now.date()


async def ticket(pg, code, day, status="SELESAI", *, arah="KELUAR", active="AKTIF"):
    tid = await _tiket(pg, code, tanggal=day, arah=arah, st=active)
    async with pg() as db:
        await db.execute(text("UPDATE timbangan_transaksi SET status_tiket=:status WHERE id=:id"),
                         {"status": status, "id": tid})
        await db.commit()
    return tid


async def snapshot(pg):
    async with pg() as db:
        return list((await db.execute(text(
            "SELECT id,tanggal,status_tiket,status_transaksi FROM timbangan_transaksi ORDER BY id"))).all())


@pytest.mark.parametrize("status", ["TERBUKA", "SELESAI"])
async def test_editor_tanggal_lokal_batas_14_hari_tanpa_mengubah_data(pg, gudang, monkeypatch, status):
    today = freeze_local(monkeypatch)
    recent = await ticket(pg, "KLR-UMUR-BARU", today, status)
    edge = await ticket(pg, "KLR-UMUR-TEPAT14", today - timedelta(days=14), status)
    old = await ticket(pg, "KLR-UMUR-LEWAT15", today - timedelta(days=15), status)
    ancient = await ticket(pg, "KLR-UMUR-HISTORI", today - timedelta(days=90), status)
    incoming = await ticket(pg, "MSK-UMUR-MASUK", today, status, arah="MASUK")
    cancelled = await ticket(pg, "KLR-UMUR-BATAL", today, status, active="BATAL")
    stock = await _stok(pg, gudang)
    before = await snapshot(pg)
    async with await _klien(pg, gudang["adm"], "ticket-age-editor") as c:
        result = await c.get("/api/actions/tiket-armada")
        assert result.status_code == 200
        values = {o["value"] for o in result.json()}
        assert {str(recent), str(edge)} <= values
        assert not values.intersection(map(str, [old, ancient, incoming, cancelled]))
    assert await snapshot(pg) == before
    assert await _stok(pg, gudang) == stock


async def test_pilihan_verifikasi_dan_tiket_lama_tertaut_tetap_terbaca(pg, gudang, monkeypatch):
    today = freeze_local(monkeypatch)
    edge = await ticket(pg, "KLR-VERIF-TEPAT14", today - timedelta(days=14))
    old = await ticket(pg, "KLR-VERIF-LEWAT15", today - timedelta(days=15))
    stock = await _stok(pg, gudang)
    async with await _klien(pg, gudang["adm"], "ticket-age-verification") as c:
        result = await c.get("/api/actions/timbang-keluar-aktif")
        assert result.status_code == 200
        values = {o["value"] for o in result.json()}
        assert str(edge) in values and str(old) not in values
        # Existing links are preserved: the cutoff is a new-choice rule, not a writer ban.
        r = await _perintah(pg, gudang)
        async with pg() as db:
            await bk.pilih_tiket_armada(db, user=await db.get(User, gudang["adm"]),
                                        rec_id=r.rec.id, tiket_id=old)
        before = await snapshot(pg)
        selected = await c.get("/api/actions/timbang-keluar-aktif", params={"induk": r.rec.id})
        assert selected.status_code == 200
        assert [o["value"] for o in selected.json()] == [str(old)]
        available = await c.get("/api/actions/tiket-armada")
        assert str(old) not in {o["value"] for o in available.json()}
        detail = await c.get("/barang-keluar/" + str(r.rec.id))
        assert detail.status_code == 200 and "KLR-VERIF-LEWAT15" in detail.text
    assert await snapshot(pg) == before
    assert await _stok(pg, gudang) == stock


@pytest.mark.parametrize("path", ["/api/actions/tiket-armada", "/api/actions/timbang-keluar-aktif"])
async def test_batas_umur_tidak_membuka_izin_operator(pg, gudang, path):
    async with await _klien(pg, gudang["op"], "ticket-age-no-financial", mode="operator") as c:
        assert (await c.get(path)).status_code == 403
