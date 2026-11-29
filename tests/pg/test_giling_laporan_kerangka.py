"""No process/PDF read is needed to prepare the neutral report destination."""
import json
import pytest
from bs4 import BeautifulSoup
from tests.pg.test_konsolidasi_pekerjaan import lengkap, stok_lengkap, sosoh_jasa
from tests.pg.test_tiket_antrean_produksi import _klien
from tests.pg.test_ruang_perusahaan import siapkan, aktifkan, konfigurasi
from hmu_identitas.ruang_data import pasang_pagar
from tests.pg.test_halaman_bertahap import _sidik
pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize('role,warehouse', [('admin', None), ('operator', 'g1'), ('operator', 'g2')])
async def test_neutral_report_uses_native_role_and_rechecks_lot(pg, lengkap, stok_lengkap, monkeypatch, role, warehouse):
    from app.web.api import _is_jenis_operator
    from app.web import layar_riwayat
    client = await _klien(pg, role=role, gudang_id=lengkap['gudang'][warehouse] if warehouse else None)
    space = await siapkan(pg)
    await aktifkan(pg, space)
    konfigurasi(monkeypatch, space)
    pasang_pagar(pg.kw['bind'], wajib=True)
    async def forbidden(*args, **kwargs):
        raise AssertionError('Preparing a report shell must not read/generate PDF')
    monkeypatch.setattr(layar_riwayat, '_ambil_data_laporan_giling', forbidden)
    async with client:
        before = await _sidik(pg)
        response = await client.get('/', headers={'Sec-Fetch-Mode':'navigate', 'Sec-Fetch-Dest':'document'})
        assert response.status_code == 200
        doc = BeautifulSoup(response.text, 'html.parser')
        host = doc.select_one('#padi-giling-laporan-kerangka')
        assert bool(host) == (role == 'admin' or warehouse == 'g1')
        if host:
            data = json.loads(host.string)
            shell = BeautifulSoup(data['html'], 'html.parser').select_one('[data-giling-report-shell]')
            assert shell and not shell.select('iframe[src], form, [data-gr-unduh][href]')
            assert shell.select_one('#bagikan-pdf').has_attr('disabled')
            assert shell.select_one('h2').text == 'Laporan penggilingan'
            assert '2147483647' not in shell.get_text()
        target = await client.get('/riwayat-giling/2147483647/laporan', headers={'X-Pindah':'1'})
        assert target.status_code in (403, 404)
        assert 'data-giling-report-native' not in target.text
        assert await _sidik(pg) == before
