"""Filter Kabar hanya membaca catatan milik pelanggan, termasuk cursor lama."""
import pytest
import pytest_asyncio
from bs4 import BeautifulSoup
from sqlalchemy import select

from app.models import Notification
from app.models.portal import PortalNotificationRead
from tests.pg.test_portal_pelanggan import client, portal  # noqa: F401
from tests.pg.test_riwayat_qc_detail import qc  # noqa: F401
from tests.pg.test_halaman_bertahap import _sidik

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def kabar_cakupan(pg, portal):
    async with pg() as db:
        rows = [Notification(tipe='hasil_proses', table_name='milling_process',
            record_id=portal.process[0]['giling'], pesan=f'Kabar fixture A {i:02}',
            prioritas='hijau', status='baru', target_role='admin') for i in range(32)]
        db.add_all(rows); await db.flush()
        read_id = rows[0].id
        db.add(PortalNotificationRead(account_id=portal.accounts[0].id,
            notification_id=read_id, dibaca=True))
        await db.commit()
    return {'read_id': read_id, 'count': 33, 'unread': 32}


async def test_filter_tab_paginasi_legacy_dan_batas_pemilik_tanpa_menulis(pg, portal, kabar_cakupan):
    before = await _sidik(pg)
    async with client(portal.accounts[0]) as c:
        first = await c.get('/pelanggan/kabar')
        assert first.status_code == 200
        s = BeautifulSoup(first.text, 'html.parser')
        assert s.select_one('main h1').get_text() == 'Kabar'
        assert len(s.select('.kb-item')) == 30
        assert s.select_one('[data-kabar-belum]').get_text() == 'Belum dibaca (32)'
        for a in s.select('[data-portal-kabar-tabs] a,.kb-more'):
            assert 'None' not in a['href'] and 'pelanggan_id' not in a['href']
            page = await c.get(a['href']); assert page.status_code == 200
        next_page = BeautifulSoup((await c.get(s.select_one('.kb-more')['href'])).text, 'html.parser')
        assert len(next_page.select('.kb-item')) == 3
        for suffix in ('?tab=belum', '?tab=belum&jenis=hasil_proses',
                       '?tab=belum&sebelum=None', '?tab=&jenis=hasil_proses'):
            page = await c.get('/pelanggan/kabar' + suffix)
            assert page.status_code == 200
            assert all(t not in page.text for t in ('Rahasia Pelanggan B', 'Kabar rahasia B', 'Rahasia seluruh pabrik'))
        empty = await c.get('/pelanggan/kabar?tab=belum&jenis=umum')
        assert empty.status_code == 200 and 'Tidak ada kabar yang cocok' in empty.text
        assert 'Rahasia seluruh pabrik' not in empty.text
        assert (await c.get('/pelanggan/kabar?sebelum=tidak-sah')).status_code == 422
        assert (await c.get('/pelanggan/kabar?pelanggan_id='+str(portal.owners[1].id))).status_code == 404
    async with client(portal.accounts[2]) as c:
        page = await c.get('/pelanggan/kabar?tab=belum')
        assert page.status_code == 200 and 'Tidak ada kabar belum dibaca' in page.text
        assert 'Kabar fixture A' not in page.text
    async with client() as c:
        assert (await c.get('/pelanggan/kabar?tab=belum')).status_code == 401
    assert await _sidik(pg) == before
    async with pg() as db:
        markers = (await db.scalars(select(PortalNotificationRead))).all()
        assert len(markers) == 1 and markers[0].notification_id == kabar_cakupan['read_id']
