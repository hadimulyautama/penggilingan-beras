"""Navigation-only regression: real app/PG18.6/WebKit; no transaction writer."""
import os
from pathlib import Path
from types import SimpleNamespace
import pytest
from bs4 import BeautifulSoup
from playwright.async_api import expect
from app.web import navigasi_utama
from tests.pg.test_barang_masuk_satu_hal import mode, fingerprint, fixture_space
from tests.pg.test_konsolidasi_pekerjaan import lengkap, stok_lengkap, sosoh_jasa
from tests.pg.test_tiket_antrean_produksi import _klien
from tests.pg.test_barang_masuk_bertahap_browser import peramban
from tests.pg.test_barang_masuk_pencarian import seed

def test_incoming_family_has_two_destinations_without_requiring_list_context():
    assert os.environ.get('HMU_COMPANY_ID') and os.environ.get('HMU_RUANG_DATA')
    for path in ('/barang-masuk','/riwayat-retur-supplier','/riwayat-retur-supplier/123'):
        for status in ('belum','diterima',None):
            context={'status':status}
            request=SimpleNamespace(url=SimpleNamespace(path=path,query='status=belum'))
            navigasi_utama.siapkan(request,context)
            nav=context['LAPORAN_NAV']
            assert [t['nama'] for t in nav['tab']]==['Diterima','Retur ke Supplier']
            assert [t['href'] for t in nav['tab']]==['/barang-masuk?status=diterima','/riwayat-retur-supplier']
            assert nav['aktif']==('diterima' if path=='/barang-masuk' else 'retur-supplier')
            assert nav['detail']==path.endswith('/123')
            assert context['MENU_AKTIF']=='barang_masuk'
    untouched={'status':'belum'}
    navigasi_utama.siapkan(SimpleNamespace(url=SimpleNamespace(path='/stok',query='')),untouched)
    assert untouched=={'status':'belum'}

@pytest.mark.asyncio
@pytest.mark.parametrize('role,wh',[('operator','g1'),('operator','g2')])
async def test_operator_return_nav_preserves_allowed_routes_and_filters(pg,lengkap,role,wh):
    await mode(pg,True)
    async with await _klien(pg,role=role,gudang_id=lengkap['gudang'][wh]) as c:
        before=await fingerprint(pg)
        r=await c.get('/riwayat-retur-supplier?q=FixtureNav&status=done')
        assert r.status_code==200
        h=BeautifulSoup(r.text,'html.parser')
        nav=h.select_one('nav[aria-label="Bagian Barang Masuk"]')
        assert nav and [a.get_text(strip=True) for a in nav.select('a')]==['Diterima','Retur ke Supplier']
        assert h.select_one('#rrs-form [name=q]')['value']=='FixtureNav'
        assert h.select_one('#rrs-form [name=status] option[selected]')['value']=='done'
        for suffix in ('?status=belum','?tab=belum'):
            r=await c.get('/barang-masuk'+suffix)
            assert r.status_code==200 and 'Belum diterima' not in BeautifulSoup(r.text,'html.parser').get_text()
        assert await fingerprint(pg)==before

@pytest.mark.asyncio
@pytest.mark.parametrize('width',[390,1280])
async def test_return_entry_received_back_and_nojs_have_no_old_tab(pg,lengkap,width):
    await mode(pg,True)
    await seed(pg,12)
    async with await _klien(pg,role='admin') as c:
        before=await fingerprint(pg)
        async with peramban(c,width) as (page,transport):
            import tests.pg.test_barang_masuk_bertahap_browser as bridge
            original=bridge.BASE+'/riwayat-retur-supplier?q=FixtureNav&status=done'
            await page.goto(original)
            nav=page.locator('nav[aria-label="Bagian Barang Masuk"]')
            await expect(nav).to_contain_text('Retur ke Supplier')
            await expect(nav.locator('a')).to_have_count(2)
            await expect(page.get_by_role('link',name='Belum diterima',exact=True)).to_have_count(0)
            await expect(page.locator('#rrs-form [name=q]')).to_have_value('FixtureNav')
            await page.screenshot(path=str(Path(os.environ['INCOMING_UI_EVIDENCE'])/('return-nav-'+str(width)+'.png')),full_page=True)
            await nav.get_by_role('link',name='Diterima',exact=True).click()
            await expect(page.locator('[data-bm-received]')).to_be_visible()
            await expect(page.get_by_role('link',name='Belum diterima',exact=True)).to_have_count(0)
            await page.go_back()
            await expect(page.locator('#rrs-form [name=q]')).to_have_value('FixtureNav')
            assert 'status=done' in page.url
            await page.reload()
            await expect(page.locator('nav[aria-label="Bagian Barang Masuk"] a')).to_have_count(2)
            assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            assert all(x=='/monitoring/aktivitas' for x in transport['posts'])
            assert not transport['errors']
            context=await page.context.browser.new_context(java_script_enabled=False,viewport={'width':width,'height':900})
            await context.add_cookies(await page.context.cookies())
            async def native_route(route):
                from urllib.parse import urlsplit
                u=urlsplit(route.request.url)
                if route.request.method!='GET' or u.netloc!=urlsplit(bridge.BASE).netloc:
                    await route.abort();return
                headers=await route.request.all_headers()
                response=await c.get(u.path+('?' + u.query if u.query else ''),headers={k:v for k,v in headers.items() if k in {'sec-fetch-mode','sec-fetch-dest','sec-fetch-site','sec-fetch-user'}})
                await route.fulfill(status=response.status_code,body=response.content,headers={k:v for k,v in response.headers.items() if k.lower() not in {'content-length','content-encoding','transfer-encoding','set-cookie'}})
            await context.route('**/*',native_route)
            nojs=await context.new_page()
            await nojs.goto(original)
            await expect(nojs.locator('nav[aria-label="Bagian Barang Masuk"] a')).to_have_count(2)
            await expect(nojs.get_by_role('link',name='Belum diterima',exact=True)).to_have_count(0)
            await nojs.get_by_role('link',name='Diterima',exact=True).click()
            link=nojs.get_by_role('link',name='Buka daftar tanpa JavaScript',exact=True)
            if await link.count():await link.click()
            await expect(nojs.locator('[data-bm-received]')).to_be_visible()
            await context.close()
        h=BeautifulSoup((await c.get('/riwayat-retur-supplier?q=FixtureNav&status=done',headers={'X-Pindah':'1'})).text,'html.parser')
        assert [a.get_text(strip=True) for a in h.select('nav[aria-label="Bagian Barang Masuk"] a')]==['Diterima','Retur ke Supplier']
        assert await fingerprint(pg)==before
