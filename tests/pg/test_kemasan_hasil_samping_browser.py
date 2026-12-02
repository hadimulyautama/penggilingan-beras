"""Dari baris kemasan Stok ke silo lewat UI produk; sumber dilipat."""
import os
from pathlib import Path
import pytest
from sqlalchemy import select, func
from app.models import User, FinishedGoodsStock, Peristiwa
from tests.pg.test_kemasan_hasil_samping_silo import setup, sosoh
from tests.pg.test_barang_keluar import _klien
from tests.pg.test_pengeringan_desain_browser import browser

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize('kind', ['broken','menir','reject'])
@pytest.mark.parametrize('role,width', [('operator',390),('superadmin',1280)])
@pytest.mark.parametrize('source',['sku','otomatis'])
async def test_baris_karung_ke_silo_dan_sumber_ringkas(pg,sosoh,kind,role,width,source):
    from playwright.async_api import expect
    s=await setup(pg,sosoh,kind)
    async with pg() as db:
        u=await db.get(User,sosoh['user']);u.role=role;await db.commit()
    async with await _klien(pg,sosoh['user'],'samping-brow-'+kind+role,
                           mode='operator' if role=='operator' else 'admin') as c:
        async with browser(c,width) as page:
            await page.goto('https://uji/stok-produk/detail?jenis='+kind+'&gudang=g2')
            panel=page.locator('section[aria-labelledby="judul-sumber-kepemilikan"] details').first
            await expect(panel).to_be_visible()
            assert not await panel.evaluate('el=>el.open')
            summary=panel.locator('summary');await summary.focus();await summary.press('Enter')
            assert await panel.evaluate('el=>el.open')
            await expect(panel.locator('a').first).to_be_visible()
            await summary.press('Enter');assert not await panel.evaluate('el=>el.open')
            link=page.locator('a[data-masuk-silo][href*="buka=masukkan_kemasan_silo"][href*="sumber_stok='+source+'"]').first
            menu=link.locator('xpath=ancestor::details[1]/summary')
            await menu.focus();await menu.press('Enter')
            await expect(link).to_be_visible();await link.focus();await link.press('Enter')
            count=page.locator('#f_jumlah_karung');await expect(count).to_be_visible()
            await expect(page.locator('#f_berat_kg')).not_to_be_visible()
            await count.fill('10' if source=='sku' else '2')
            await expect(page.locator('#br-preview')).to_contain_text('499 kg' if source=='sku' else '100 kg')
            await page.locator('#f_silo option[value="Tujuan Uji"]').wait_for(state='attached')
            await page.locator('#f_silo').select_option('Tujuan Uji')
            await expect(page.locator('#br-preview .mi-pair').filter(has_text='Silo tujuan').locator('strong')).to_have_text('Tujuan Uji')
            assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
            out=Path(os.environ['KARUNG_OUT']);out.mkdir(exist_ok=True)
            await page.screenshot(path=str(out/f'{kind}-{role}-{width}-{source}.png'),full_page=True)
            await page.locator('#simpan').focus();await page.keyboard.press('Enter')
            await expect(page.locator('#kabar')).to_contain_text('Pemindahan kemasan tersimpan')
    async with pg() as db:
        r=await db.get(FinishedGoodsStock,s['row'])
        assert r.jumlah_karung==(10 if source=='sku' else 20) and float(r.berat_total_kg)==(499 if source=='sku' else 998)
        assert await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis=='kiriman_hasil_samping_silo'))==1
