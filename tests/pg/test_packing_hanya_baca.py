"""Rincian packing menjelaskan batas sebenarnya tanpa memasang writer baru."""
from contextlib import AsyncExitStack

from bs4 import BeautifulSoup
import pytest
from sqlalchemy import select

from app.models import FinishedGoodsStock, User
from app.penggilingan.inventory import finished_goods as fg
from app.services import undo
from tests.pg.test_stok_produk import sosoh
from tests.pg.test_riwayat_giling import _klien
from tests.pg.test_halaman_bertahap import _sidik

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def packing_curah(pg, sosoh, monkeypatch):
    # Simulate pre-binding native writers; do not delete immutable events.
    from unittest.mock import AsyncMock
    from app.services import koreksi_packing
    monkeypatch.setattr(koreksi_packing, "catat_asal", AsyncMock())
    async with pg() as db:
        user = await db.get(User, sosoh['user'])
        await fg.catat_packing(db, user=user, kode_pol=sosoh['kode'],
            kategori='beras_putih', grade='medium', material_kode='biasa',
            ukuran=25, jumlah_karung=10)
        await fg.catat_curah(db, user=user, kode_pol=sosoh['kode'], jenis='medium')
        rows = (await db.scalars(select(FinishedGoodsStock).order_by(FinishedGoodsStock.id))).all()
        return dict(sosoh=sosoh, ids=[r.id for r in rows],
            labels=['250,00 kg', '8.750,00 kg'])


def isi(html):
    doc = BeautifulSoup(html, 'html.parser')
    for n in doc.select('script,style,template'):
        n.decompose()
    return doc.select_one('main')


async def test_packing_curah_jujur_tentang_batas_dan_tidak_menulis(pg, packing_curah):
    async with AsyncExitStack() as stack:
        clients = [await stack.enter_async_context(await _klien(pg, peran=p))
                   for p in ('admin', 'superadmin')]
        url = f'/riwayat-sosoh/{packing_curah["sosoh"]["proses_id"]}'
        for c in clients:
            assert (await c.get(url)).status_code == 200
        before = await _sidik(pg)
        for c in clients:
            history = isi((await c.get(url)).text)
            for ident, label in zip(packing_curah['ids'], packing_curah['labels']):
                href = f'/koreksi-catatan/packing/{ident}'
                link = history.select_one(f'a[href="{href}"]')
                assert link and 'rincian & batas koreksi' in link.parent.get_text()
                for _ in range(2):
                    r = await c.get(href)
                    assert r.status_code == 200
                    main = isi(r.text)
                    assert label in main.get_text(' ', strip=True)
                    assert main.select_one('#packing-hanya-baca')
                    assert 'Catatan lama belum mempunyai bukti asal terikat' in main.get_text()
                    assert 'mintakan koreksi' not in main.get_text()
                    assert not main.select('form:not([action="/pengaturan/terik"]),[data-post],[data-aksi]')
                    assert not main.select('a[href^="/koreksi-bahan"]')
        assert await _sidik(pg) == before
        assert 'finished_goods_stock' not in undo._UNDOABLE


@pytest.mark.parametrize('role,warehouse', [('operator', 'Gudang 1'), ('operator', 'Gudang 2')])
async def test_operator_tetap_ditolak(pg, packing_curah, role, warehouse):
    async with await _klien(pg, peran=role, gudang=warehouse) as c:
        r = await c.get(f'/koreksi-catatan/packing/{packing_curah["ids"][0]}')
        assert r.status_code == 403
        assert not isi(r.text) or '8.750,00' not in isi(r.text).get_text()


async def test_catatan_tidak_ada_dan_tipe_tidak_dikenal(pg, packing_curah):
    async with await _klien(pg, peran='admin') as c:
        assert (await c.get('/koreksi-catatan/packing/2147483647')).status_code == 404
        assert (await c.get('/koreksi-catatan/tidak-dikenal/1')).status_code == 404


@pytest.mark.parametrize('url', ['/koreksi-bahan/sosoh/catatan-beras-7', None])
async def test_tindakan_silo_tetap_mengikuti_konteks_native(url):
    from jinja2 import ChoiceLoader, DictLoader
    from app.web.tampilan import templates
    # Render the content block with the same native detail template. Chrome
    # is omitted here; HTTP and browser tests cover the complete page.
    env = templates.env.overlay(loader=ChoiceLoader([
        DictLoader({'base.html': '{% block isi %}{% endblock %}'}), templates.env.loader]))
    html = env.get_template('koreksi_catatan.html').render(
        catatan=dict(kode='Beras ke silo #7', jumlah=12.5, status='tercatat', hanya_baca=False),
        sumber='polishing #1', waktu='02/12 10:00', pencatat='Petugas uji', keluar=[], koreksi_url=url)
    doc = BeautifulSoup(html, 'html.parser')
    assert '12,50 kg' in doc.get_text()
    assert not doc.select('#packing-hanya-baca')
    actions = doc.select('a[href^="/koreksi-bahan"]')
    assert [a['href'] for a in actions] == ([url] if url else [])
