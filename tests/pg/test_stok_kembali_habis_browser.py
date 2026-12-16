"""Real supported browser gate; must run on the authorized synthetic runner."""
import json,os,re
from decimal import Decimal as D
import pytest
from playwright.async_api import expect
from app.models import User
from app.services import kepemilikan as native
from tests.pg.test_kepemilikan_koreksi import world
from tests.pg.test_barang_keluar import _klien
from tests.pg import test_pengeringan_desain_browser as harness
from tests.pg.test_beras_curah_browser import ChromiumResmi
pytestmark=pytest.mark.asyncio

@pytest.mark.parametrize('amount,back_kind',[(40,'header'),(100,'header'),(100,'history')])
async def test_pindah_kepemilikan_kembali_hp(pg,world,monkeypatch,amount,back_kind):
    w=world;monkeypatch.setattr(harness,'mesin',ChromiumResmi)
    posts=[]
    async with await _klien(pg,w['user'],'stock-return-browser') as c:
        async with harness.browser(c,390) as page:
            page.on('request',lambda r:posts.append(r.url) if r.method=='POST' and '/api/stok-pindah/' in r.url and r.url.endswith('/simpan') else None)
            await page.goto(f"https://uji/stok-produk-jasa/detail?jenis=beras_putih&pelanggan_id={w['customers'][0]}&gudang=g2")
            row=page.locator('tr[data-bentuk-stok="Kemasan"]').first
            await row.locator('details.produk-aksi>summary').click()
            await row.locator('[data-pindah-kepemilikan]').click()
            await expect(page.locator('[data-kepemilikan-sumber]')).to_be_visible()
            await page.get_by_role('combobox',name='Pemilik tujuan').fill('Pabrik')
            await page.get_by_role('option',name='Pabrik',exact=True).click()
            await page.locator('input[name=quantity]').fill(str(amount))
            await page.get_by_role('button',name='Periksa perpindahan',exact=True).click()
            await page.get_by_role('checkbox').check()
            await page.get_by_role('button',name='Konfirmasi pindah kepemilikan',exact=True).click()
            await expect(page.locator('[data-kod-status]')).to_contain_text('dipindahkan secara FIFO')
            assert len(posts)==1
            if back_kind=='header':await page.get_by_role('link',name='Kembali',exact=True).click()
            else:await page.go_back()
            if amount==100:await page.wait_for_url(re.compile(r'/stok\?'))
            else:await page.wait_for_url(re.compile(r'/stok-produk-jasa/detail\?'))
            await expect(page.locator('main.isi')).to_be_visible()
            await expect(page.locator('#buka-laci')).to_be_visible()
            assert 'Kategori stok produk ini tidak ditemukan' not in await page.locator('body').inner_text()
            assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
            assert len(posts)==1
    async with pg() as db:
        identity={'sku':w['sku'],'std':None}
        assert (await native.balance(db,'barang',identity,w['owners'][0]))['karung']==100-amount
        assert (await native.balance(db,'barang',identity,None))['karung']==20+amount
    print('STOCK_RETURN_UI '+json.dumps({'width':390,'amount_bags':amount,'back_kind':back_kind,'save_posts':len(posts),'source_remaining_bags':100-amount,'destination_increase_bags':amount,'canonical_page_visible':True,'production_used':False}),flush=True)
