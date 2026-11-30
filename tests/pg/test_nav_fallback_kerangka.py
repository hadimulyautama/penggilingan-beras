"""Hasil pembacaan gagal tidak boleh mengubah struktur sidebar."""
import asyncio
import json
import os
from pathlib import Path
import pytest
from bs4 import BeautifulSoup
from playwright.async_api import expect
from sqlalchemy import select

from tests.pg.test_riwayat_giling import pabrik, _giling_selesai, _klien
from tests.pg.test_halaman_bertahap import _sidik
from tests.pg.test_barang_masuk_bertahap_browser import peramban, BASE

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


@pytest.mark.parametrize('role', ['admin','operator'])
@pytest.mark.parametrize('width', [390,1280])
async def test_hanya_g1_isi_giling_terpasang_tanpa_mengganti_chrome(pg,pabrik,role,width):
    kode = await _giling_selesai(pg,pabrik)
    async with await _klien(pg,peran=role,gudang='Gudang 1') as client:
        before = await _sidik(pg)
        async with peramban(client,width) as (page,transport):
            # ASGI route interception tidak selalu membawa Sec-Fetch-* pada
            # dokumen awal. Negosiasi renderer eksplisit adalah kontrak
            # native yang sama; bukan perubahan aktor/data/izin fixture.
            await page.set_extra_http_headers({'X-Kerangka-Halaman':'1'})
            entered,release,completed = asyncio.Event(),asyncio.Event(),asyncio.Event()
            path = '/api/halaman-bertahap/riwayat-giling'
            transport['gates'][path] = (entered,release)
            transport['completed'][path] = completed
            try:
                await page.goto(BASE+'/riwayat-giling')
                try:
                    await asyncio.wait_for(entered.wait(),15)
                except TimeoutError:
                    diagnostic = dict(gets=transport['gets'],errors=transport['errors'],url=page.url,
                                      shell=await page.locator('[data-halaman-bertahap]').count(),
                                      body=(await page.locator('body').inner_text())[:1200])
                    (Path(os.environ['DETAIL_OUT'])/('g1-timeout-'+role+'-'+str(width)+'.json')).write_text(json.dumps(diagnostic))
                    raise
                sidebar = await page.locator('#laci').element_handle()
                header = await page.locator('header.bar').element_handle()
                assert sidebar and header
                await expect(page.locator('[data-halaman-bertahap]')).to_have_count(1)
                release.set()
                await asyncio.wait_for(completed.wait(),15)
                await expect(page.locator('[data-halaman-bertahap]')).to_have_count(0)
                await expect(page.locator('.rg-daftar')).to_be_visible()
                await expect(page.locator('.rg-daftar')).to_contain_text(kode)
                assert await page.evaluate('n=>n.isConnected && n===document.querySelector("#laci")',sidebar)
                assert await page.evaluate('n=>n.isConnected && n===document.querySelector("header.bar")',header)
                await expect(page.locator('body')).not_to_contain_text('Konteks navigasi berubah')
                assert not transport['posts'] and not transport['errors']
                assert await _sidik(pg) == before
            finally:
                release.set()
