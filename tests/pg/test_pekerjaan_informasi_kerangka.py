"""Pintu Status & informasi memakai kerangka tujuan, bukan menunggu HTML."""
import json

import pytest
from bs4 import BeautifulSoup
from sqlalchemy import select

from tests.pg.test_konsolidasi_pekerjaan import lengkap, stok_lengkap, sosoh_jasa
from tests.pg.test_halaman_bertahap import _isi, _sidik
from tests.pg.test_tiket_antrean_produksi import _klien

pytestmark = pytest.mark.asyncio
TUJUAN = '/pekerjaan?tab=berjalan&informasi=1'


@pytest.mark.parametrize('asal', ['/', '/stok', '/riwayat-sosoh'])
async def test_informasi_operator_tersedia_di_registry_dan_data_tetap_native(pg, lengkap, asal):
    from app.models import ProduksiAkun, User
    from app.services import berjalan, permintaan_pk
    from app.services.kelompok_kerja import bagi, dapat_ditindak
    from app.web import security

    async with await _klien(pg, role='operator', gudang_id=lengkap['gudang']['g2']) as client:
        aid, _ = security.baca_token(client.cookies.get(security.NAMA_COOKIE))
        async with pg() as db:
            account = await db.get(ProduksiAkun, aid)
            user = await db.get(User, account.user_id)
            await permintaan_pk.minta(db, user=user, kode_proses='LOT-STOK-PABRIK', berat=100)
        async with pg() as db:
            account = await db.get(ProduksiAkun, aid)
            rows = bagi(await berjalan.untuk(db, await db.get(User, account.user_id))).informasi
            request = next(row for row in rows if row.kode == 'LOT-STOK-PABRIK')
            assert not dapat_ditindak(request) and not request.aksi

        before = await _sidik(pg)
        origin = await client.get(asal)
        assert origin.status_code == 200
        html = BeautifulSoup(origin.text, 'html.parser')
        if asal == '/':
            assert html.select_one('a[href="' + TUJUAN + '"]')
        registry = json.loads(html.select_one('#padi-kerangka-langsung').string)
        frame = ''.join(registry['potongan'][i] for i in registry['frames'][TUJUAN])
        document = BeautifulSoup(frame, 'html.parser')
        shell = document.select_one('[data-kind="pekerjaan"][data-halaman-bertahap]')
        assert shell['data-url'] == '/api/halaman-bertahap/pekerjaan?tab=berjalan&informasi=1'
        assert shell['data-filtered'] == '1'
        assert shell.select_one('input[name="informasi"][value="1"]')
        # Native grouped navigation is outside the deferred data root.
        assert document.select_one('nav[aria-label="Tab pekerjaan"] a[aria-current="page"]')['href'] == '/pekerjaan?tab=berjalan'
        assert len(shell.select('thead th')) == 5
        assert 'LOT-STOK-PABRIK' not in frame

        native = await client.get(TUJUAN, headers={'X-Pindah': '1'})
        data = await client.get('/api/halaman-bertahap/pekerjaan?tab=berjalan&informasi=1')
        assert native.status_code == data.status_code == 200
        payload = data.json()
        assert payload['stamp'] == shell['data-stamp']
        assert _isi(payload['html']) == _isi(native.text)
        assert 'LOT-STOK-PABRIK' in payload['html']
        assert await _sidik(pg) == before
