"""Authorized native HTTP browser gate; synthetic tickets only."""
import json
from contextlib import asynccontextmanager
from urllib.parse import urlsplit
from uuid import uuid4
import pytest
from playwright.async_api import async_playwright,expect
from app.web import csrf
from tests.pg.formulir import cap_formulir
from tests.pg.test_barang_keluar import gudang,_klien,_armada_uji,_stok
from tests.pg.test_kiriman_pelanggan import _data,_buat
from tests.pg.test_verifikasi_detail_browser import server
from tests.pg.test_beras_curah_browser import ChromiumResmi
pytestmark=pytest.mark.asyncio

@asynccontextmanager
async def browser(client,width):
    async with server() as host,async_playwright() as pw:
        engine=await ChromiumResmi(pw).launch()
        page=await engine.new_page(base_url=host,viewport={'width':width,'height':950})
        errors=[];page.on('pageerror',lambda e:errors.append(1))
        await page.context.add_cookies([dict(name=c.name,value=c.value,url=host) for c in client.cookies.jar])
        async def local_only(route):
            if urlsplit(route.request.url).netloc!=urlsplit(host).netloc:await route.abort()
            else:await route.continue_()
        await page.route('**/*',local_only)
        try:yield page;assert not errors,f'Browser script errors: {len(errors)}'
        finally:await engine.close()

@pytest.mark.parametrize('width',[390,1280])
async def test_tiket_tersimpan_basi_tidak_muncul_lagi_sebagai_pilihan(pg,gudang,width):
    data=await _data(pg,gudang);original=await _buat(pg,gudang,data)
    used=await _armada_uji(pg,'KLR-UI-TERTAUT',None);free=await _armada_uji(pg,'KLR-UI-BEBAS',None)
    ident=uuid4();draft={**data,'tiket_armada':str(used)};before=await _stok(pg,gudang)
    async with await _klien(pg,gudang['adm'],'ticket-picker-ui') as client:
        headers={csrf.NAMA_HEADER:cap_formulir(client)}
        saved=await client.put('/api/actions/draf-perintah/'+str(ident),json={'isi':draft,'revisi':0,'kiriman':str(uuid4())},headers=headers);assert saved.status_code==200
        async with browser(client,width) as page:
            publish_posts=[]
            page.on('request',lambda r:publish_posts.append(1) if r.method=='POST' and '/api/actions/draf-perintah/' in r.url and r.url.endswith('/terbitkan') else None)
            await page.goto('/barang-keluar')
            await page.locator('a[href="/barang-keluar/draf/'+str(ident)+'"]').click()
            await page.wait_for_url('**/barang-keluar/draf/'+str(ident))
            field=page.locator('#draf-armada');await expect(field).to_be_enabled()
            await expect(field).to_have_value(str(used))
            assert not await field.locator('option[value="'+str(used)+'"]').is_disabled()
            # A different shipment takes the ticket while this form stays open.
            linked=await client.post('/api/actions/pilih-tiket-armada',json={'perintah':str(original[0].rec.id),'tiket_armada':str(used)},headers=headers);assert linked.status_code==200
            async with page.expect_response(lambda r:'/api/actions/tiket-armada' in r.url and r.request.method=='GET'):
                await field.focus()
            stale=field.locator('option[value="'+str(used)+'"]')
            await expect(stale).to_be_disabled();await expect(stale).to_have_attribute('hidden','')
            assert await field.locator('option:not(:disabled):not([hidden])[value="'+str(used)+'"]').count()==0
            assert await field.locator('option[value="'+str(free)+'"]').count()==1
            await page.locator('#draf-terbitkan').click()
            await expect(page.locator('#draf-galat')).to_contain_text('Pilihan tiket sebelumnya tidak tersedia')
            assert publish_posts==[]
            # Choose-later is an explicit edit; refreshing did not silently erase it.
            await expect(field).to_have_value(str(used))
            async with page.expect_response(lambda r:'/api/actions/draf-perintah/' in r.url and r.request.method=='PUT'):
                await field.select_option('')
            await expect(field).to_have_value('')
            await expect(page.locator('#draf-status')).to_have_text('Tersimpan sebagai draf')
            await page.goto('/barang-keluar/'+str(original[0].rec.id))
            await expect(page.locator('main.isi')).to_contain_text('KLR-UI-TERTAUT')
            assert publish_posts==[]
            assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
    assert await _stok(pg,gudang)==before
    print('TICKET_PICKER_UI '+json.dumps({'width':width,'used_ticket_not_selectable':True,'choose_later_usable':True,'original_detail_visible':True,'unexpected_publish_posts':0,'stock_unchanged':True,'production_used':False}),flush=True)
