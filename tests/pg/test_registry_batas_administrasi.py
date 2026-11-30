"""Konteks administrasi terbatas tidak membawa prefetch operasional global."""
import pytest
from bs4 import BeautifulSoup
from sqlalchemy import select
from unittest.mock import AsyncMock

from hmu_core import Warehouse, LokasiPabrik
from hmu_identitas import peran as P
from tests.pg.test_master_organisasi import organisasi
from tests.pg.test_perusahaan_sendiri import pasang, BASE
from tests.pg.test_pengaturan_organisasi import fakta
from tests.pg.test_riwayat_giling import _klien

pytestmark = pytest.mark.asyncio


async def test_html_mentah_admin_terbatas_tanpa_registry_operasional(pg,organisasi,monkeypatch):
    from app.web import kerangka_langsung as registry
    x = organisasi
    async with await _klien(pg,peran=P.ADMIN) as client:
        await pasang(pg,client,x,all_=False)
        async with pg() as db:
            (await db.get(Warehouse,x['w'][0])).nama_gudang = 'Gudang yang berizin'
            (await db.get(Warehouse,x['w'][1])).nama_gudang = 'Gudang rahasia lain'
            (await db.get(LokasiPabrik,x['s'][1])).nama = 'Pabrik rahasia lain'
            await db.commit()
        before = await fakta(pg)
        builder = AsyncMock(side_effect=AssertionError('Registry operasional tidak berlaku pada administrasi'))
        monkeypatch.setattr(registry,'susun_registry',builder)
        for headers in ({},{'X-Pindah':'1'},{'Sec-Fetch-Mode':'navigate','Sec-Fetch-Dest':'document'}):
            response = await client.get(f'{BASE}/{x["c"][0]}',headers=headers)
            assert response.status_code == 200
            # HTML mentah termasuk script/template: jangan hanya cek teks
            # terlihat dan menyembunyikan kebocoran dalam host inert.
            assert 'Gudang yang berizin' in response.text
            for secret in ('Gudang rahasia lain','Pabrik rahasia lain','Lintas perusahaan'):
                assert secret not in response.text
            doc = BeautifulSoup(response.text,'html.parser')
            assert doc.select_one('#laci') and doc.select_one('.bingkai')
            assert not doc.select('script[id^="padi-"][id*="kerangka"]')
        builder.assert_not_awaited()
        assert await fakta(pg) == before
        denied = await client.get(f'{BASE}/{x["c"][1]}')
        assert denied.status_code == 403
        assert 'Gudang rahasia lain' not in denied.text
        assert await fakta(pg) == before
