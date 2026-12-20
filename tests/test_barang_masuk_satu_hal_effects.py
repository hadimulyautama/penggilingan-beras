"""Delta reader opt-in; exact existing SQL/hydration, no production DB."""
import pytest
from app.services import barang_masuk_daftar as bm
from tests.test_barang_masuk_g1_port import Sesi, readers

@pytest.mark.asyncio
async def test_false_does_not_even_construct_pending_reader(readers,monkeypatch):
    def forbidden(*a,**k):raise AssertionError('pending reader called')
    monkeypatch.setattr(bm,'dasar_belum',forbidden)
    db=Sesi(7)
    v=await bm.daftar(db,g1=True,g2=False,admin=True,status='diterima',hitung_menunggu=False,batas=10)
    assert v['total_belum'] is None and v['jumlah']==7 and len(v['riwayat'])==7
    assert len(db.sql)==4 and all('TERBUKA' not in q for q,_ in db.sql)
    assert db.sql[-1][1]['limit']==10

@pytest.mark.asyncio
async def test_default_keeps_existing_pending_count(readers):
    db=Sesi(7)
    v=await bm.daftar(db,g1=True,g2=False,admin=True,status='diterima')
    assert v['total_belum']==7 and v['total_diterima']==7 and len(db.sql)==5

@pytest.mark.asyncio
@pytest.mark.parametrize('value',[False,None,0,'false'])
async def test_disabled_or_invalid_flag_cannot_open_pending(readers,value):
    db=Sesi()
    with pytest.raises(ValueError):
        await bm.daftar(db,g1=True,g2=False,admin=True,status='belum',hitung_menunggu=value)
    assert not db.sql
