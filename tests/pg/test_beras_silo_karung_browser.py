"""Form produk native: kemasan dalam karung, curah dalam kg, tanpa write."""
import os
from pathlib import Path
import pytest
from sqlalchemy import select, func
from app.models import User, FinishedGoodsStock, BerasKeSilo
from tests.pg.test_beras_silo_jumlah_karung import stock, sosoh
from tests.pg.test_barang_keluar import _klien
from tests.pg.test_pengeringan_desain_browser import browser

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize('role,width', [('operator',390), ('operator',1280), ('superadmin',390), ('superadmin',1280)])
async def test_karung_dan_curah_keyboard(pg, sosoh, role, width):
    from playwright.async_api import expect
    s = await stock(pg, sosoh)
    async with pg() as db:
        u = await db.get(User, sosoh['user']); u.role = role
        await db.commit()
    async with await _klien(pg, sosoh['user'], 'beras-karung-browser-'+role,
                           mode='operator' if role=='operator' else 'admin') as c:
        async with browser(c, width) as page:
            posts = []
            page.on('request', lambda r: posts.append(r.url) if r.method=='POST' and '/actions/masukkan-beras-silo' in r.url else None)
            await page.goto('https://uji/stok-produk/detail?jenis=medium&gudang=g2&buka=masukkan_beras_silo&nilai=medium%7Cpabrik')
            src = f"sku:{s['sku']}|pabrik"
            await page.locator('#f_sumber_stok option[value="'+src+'"]').wait_for(state='attached')
            await page.locator('#f_sumber_stok').select_option(src)
            count = page.locator('#f_jumlah_karung')
            await expect(count).to_be_visible()
            await expect(page.locator('#f_berat_kg')).not_to_be_visible()
            await count.focus(); await expect(count).to_be_focused()
            await count.fill('60')
            await expect(page.locator('#br-preview')).to_contain_text('2.993,37 kg')
            await expect(page.locator('#br-preview')).to_contain_text('6.984,53 kg')
            await expect(page.locator('#br-preview')).to_contain_text('140 karung')
            await page.locator('#f_silo option[value="C"]').wait_for(state='attached')
            await page.locator('#f_silo').select_option('C')
            await count.fill('0.4')
            await page.locator('#simpan').focus(); await page.keyboard.press('Enter')
            await expect(page.locator('.formulir-salah')).to_contain_text('bulat')
            assert not posts
            await count.fill('60')
            await expect(page.locator('#br-preview')).to_contain_text('2.993,37 kg')
            assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
            out = Path(os.environ['KARUNG_OUT']); out.mkdir(exist_ok=True)
            await page.screenshot(path=str(out/f'kemasan-{role}-{width}.png'), full_page=True)
            await page.locator('#f_sumber_stok').select_option('curah|pabrik')
            await expect(page.locator('#f_berat_kg')).to_be_visible()
            await expect(count).not_to_be_visible()
            await page.locator('#f_berat_kg').fill('100')
            await expect(page.locator('#br-preview')).to_contain_text('100 kg')
            assert not posts
    async with pg() as db:
        r = await db.get(FinishedGoodsStock, s['id'])
        assert r.jumlah_karung == 200 and float(r.berat_total_kg) == 9977.9
        assert await db.scalar(select(func.count()).select_from(BerasKeSilo)) == 0
