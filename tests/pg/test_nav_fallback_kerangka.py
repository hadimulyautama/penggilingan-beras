"""Hasil pembacaan gagal tidak boleh mengubah struktur sidebar."""
import pytest
from bs4 import BeautifulSoup
from sqlalchemy import select

from tests.pg.test_riwayat_giling import pabrik, _giling_selesai, _klien
from tests.pg.test_halaman_bertahap import _sidik

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize('role', ['admin','operator'])
async def test_hanya_g1_sidebar_kerangka_dan_isi_native_konsisten(pg,pabrik,role):
    from app.models import Warehouse
    kode = await _giling_selesai(pg,pabrik)
    async with pg() as db:
        assert not await db.scalar(select(Warehouse.id).where(Warehouse.kode_fungsi=='g2'))
    async with await _klien(pg,peran=role,gudang='Gudang 1') as client:
        before = await _sidik(pg)
        shell = await client.get('/riwayat-giling',headers={'X-Kerangka-Halaman':'1'})
        data = await client.get('/api/halaman-bertahap/riwayat-giling')
        assert shell.status_code == data.status_code == 200
        payload = data.json()
        assert kode in payload['html']
        initial = BeautifulSoup(shell.text,'html.parser')
        fresh = BeautifulSoup(payload['html'],'html.parser')
        assert payload['stamp'] == initial.select_one('[data-halaman-bertahap]')['data-stamp']
        def links(doc):
            sidebar = doc.select_one('#laci')
            assert sidebar
            return [(a.get('href'),a.get('aria-disabled'),a.get('title')) for a in sidebar.select('a[href]')]
        assert links(initial) == links(fresh)
        assert any(href=='/stok' for href,_,_ in links(fresh))
        retired = {'/stok-produk','/stok-produk-jasa','/stok-pk-jasa','/stok-karung','/stok-karung-jasa'}
        assert not retired.intersection(href for href,_,_ in links(fresh))
        assert await _sidik(pg) == before
