"""Four process families retain scoped native data in a flat customer read."""
import pytest
from bs4 import BeautifulSoup
from tests.pg.test_portal_alur_hp import alur,portal,catatan,transaksi,qc  # noqa: F401
from tests.pg.test_portal_pelanggan import client
from tests.pg.test_halaman_bertahap import _sidik

pytestmark=pytest.mark.asyncio


async def test_active_process_panels_visible_without_outer_disclosure(pg,portal,alur):
    before=await _sidik(pg)
    async with client(portal.accounts[0]) as own:
        for kind in ('pengeringan','pendinginan','giling','sosoh'):
            response=await own.get(alur[kind]);assert response.status_code==200
            doc=BeautifulSoup(response.text,'html.parser')
            root=doc.select_one('[data-portal-proses]')
            assert root and root['data-portal-proses']==kind
            nav=root.select_one('.portal-proses-tabs')
            assert nav.parent is root and not nav.find_parent('details')
            assert not root.select('.pelanggan-proses-lanjutan')
            tabs=nav.select('[role=tab]');assert len(tabs)==4
            assert len(root.select('[role=tabpanel]'))==4
            for tab in tabs:
                assert root.find(id=tab['aria-controls'])
                assert 'pelanggan_id=' not in tab['href']
                assert not tab.has_attr('aria-disabled')
            assert len(root.select('h1'))==1
            assert not root.select('form[method=post],[data-post],[data-aksi],dialog')
            assert 'Rahasia Pelanggan B' not in root.get_text()
        response=await own.get('/pelanggan/proses-aktif/giling/LOT-RAHASIA-B')
        assert response.status_code==404
    assert await _sidik(pg)==before


def test_process_skeleton_has_real_panels_but_no_customer_data_or_write():
    from app.web.tampilan import templates
    doc=BeautifulSoup(templates.env.get_template('portal/_proses_kerangka.html').render(),'html.parser')
    assert len(doc.select('template'))==4
    for template in doc.select('template'):
        fragment=BeautifulSoup(template.decode_contents(),'html.parser')
        root=fragment.select_one('[data-portal-proses][data-portal-menunggu]')
        assert root and len(root.select('[role=tab]'))==4
        assert len(root.select('[role=tabpanel]'))==4
        assert all(a.get('aria-disabled')=='true' for a in root.select('[role=tab]'))
        assert not root.select('form,input,[data-post],[data-aksi],script')
        assert '0 kg' not in root.get_text() and 'Tidak ada' not in root.get_text()
