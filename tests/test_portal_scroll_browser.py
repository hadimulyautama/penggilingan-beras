"""Chrome portal tidak ikut menggulung: hanya isi, termasuk setelah navigasi.

Shell, CSS, menu dan pengarah produksi asli; respons berisi data fiktif,
tanpa listener, database, sesi pelanggan, atau akses jaringan nyata.
"""
import json
import os
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup
from playwright.sync_api import sync_playwright, expect

from app.web.portal.navigation import MENU
from tests.profil_browser import mesin, konteks

ROOT = Path(__file__).resolve().parents[1]


def dokumen(source, active='pekerjaan'):
    env = Environment(loader=FileSystemLoader([
        source/'app/web/templates', source/'hmu_tampilan/templates',
    ]), autoescape=select_autoescape())
    cards = ''.join(
        f'<section class="pelanggan-panel"><h2>Bagian contoh {n}</h2>'
        '<p>Pantauan kadar air · Belum diukur.</p>'
        '<dl class="pelanggan-fakta"><div><dt>Target kadar air</dt>'
        '<dd>15,2%</dd></div></dl></section>' for n in range(18))
    content = ('<div class="pelanggan-halaman"><h1>Proses berjalan</h1>'
               '<label>Cari catatan<input type="search" name="cari"></label>'
               +cards+'<button id="akhir-contoh" type="button">Rincian terakhir</button></div>')
    return env.get_template('portal/shell.html').render(
        title='Proses berjalan', content=Markup(content), active=active,
        reader=SimpleNamespace(account_id=1, nama='Pelanggan Contoh'),
        MENU=MENU, CSRF='fixture-bukan-token-nyata', VERSI=602, light=True)


@pytest.mark.parametrize('width,height', [(320,640),(390,844),(430,932),(844,390),(1440,900)])
def test_menu_tetap_isi_bisa_digulir_dan_kembali(width, height):
    source = Path(os.environ.get('PORTAL_LAYOUT_SOURCE', ROOT)).resolve()
    requests = []
    with sync_playwright() as pw:
        browser = mesin(pw).launch()
        context = browser.new_context(**konteks(pw,width,height))
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))

        def serve(route):
            request = route.request
            requests.append((request.method, request.url))
            url = urlsplit(request.url)
            if url.netloc != 'uji':
                route.abort()
                return
            if request.method != 'GET':
                pytest.fail('Fixture navigasi tidak boleh menulis: '+request.method)
            if url.path.startswith('/static/'):
                name = Path(url.path).name
                if name in ('portal-pwa.js',):
                    route.fulfill(status=200,content_type='text/javascript',body='')
                    return
                choices = [source/'app/web/static'/name,source/'hmu_tampilan/static'/name]
                asset = next((p for p in choices if p.is_file()),None)
                if asset:
                    route.fulfill(path=str(asset))
                else:
                    route.abort()
                return
            if url.path.startswith('/pelanggan/'):
                route.fulfill(status=200,content_type='text/html',body=dokumen(source,
                    'ringkasan' if url.path.endswith('ringkasan') else 'pekerjaan'))
                return
            route.abort()

        page.route('**/*',serve)
        page.goto('https://uji/pelanggan/jasa-saya')
        main = page.locator('#isi-pelanggan')
        mobile = width <= 900
        nav = page.locator('.portal-bawah' if mobile else '.portal-sidebar')
        expect(nav).to_be_visible()
        before = nav.bounding_box()
        if mobile:
            main.evaluate('e=>e.scrollTop=600')
            page.wait_for_function('document.getElementById("isi-pelanggan").scrollTop>=599',timeout=2000)
        else:
            page.evaluate('scrollTo(0,600)')
            page.wait_for_function('scrollY>=599')
        after = nav.bounding_box()
        assert abs(after['y']-before['y']) <= 1
        assert abs(after['height']-before['height']) <= 1
        assert page.evaluate('scrollY') == (0 if mobile else 600)
        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth')
        if mobile:
            assert abs(after['y']+after['height']-height) <= 1
            page.locator('#menu-pelanggan').click()
            expect(page.locator('.portal-sidebar')).to_be_visible()
            page.keyboard.press('Escape')
            expect(page.locator('#menu-pelanggan')).to_be_focused()
            assert main.evaluate('e=>e.scrollTop') >= 599
            # Resize models available viewport/orientation, not Safari toolbar physics.
            resized_height = max(320,height-100)
            page.set_viewport_size({'width':width,'height':resized_height})
            box = nav.bounding_box()
            assert abs(box['y']+box['height']-resized_height) <= 1
        if mobile:
            main.evaluate('e=>e.scrollTop=e.scrollHeight')
        else:
            page.evaluate('scrollTo(0,document.documentElement.scrollHeight)')
        end = page.locator('#akhir-contoh')
        end.focus()
        expect(end).to_be_focused()
        if mobile:
            assert end.bounding_box()['y']+end.bounding_box()['height'] <= nav.bounding_box()['y']+1
        # A second native document still uses the same shell and GET-only navigation.
        nav.locator('a[href="/pelanggan/ringkasan"]').click()
        page.wait_for_url('**/pelanggan/ringkasan')
        expect(main.locator('h1')).to_be_visible()
        page.go_back()
        page.wait_for_url('**/pelanggan/jasa-saya')
        if mobile:
            page.wait_for_function('document.getElementById("isi-pelanggan").scrollTop>600')
        assert not errors,errors
        if os.environ.get('BUKTI_PORTAL_SCROLL'):
            out = Path(os.environ['BUKTI_PORTAL_SCROLL']);out.mkdir(parents=True,exist_ok=True)
            tag = os.environ.get('UJI_BROWSER','chromium')+f'-{width}'
            page.screenshot(path=str(out/(tag+'.png')))
            (out/(tag+'.json')).write_text(json.dumps(dict(width=width,height=height,
                menu_before=before,menu_after=after,requests=requests,
                document_scroll=page.evaluate('scrollY'),page_errors=errors),indent=2))
        context.close()
        browser.close()


def test_tanpa_javascript_menu_dan_seluruh_isi_tetap_terjangkau():
    with sync_playwright() as pw:
        browser = mesin(pw).launch()
        page = browser.new_page(java_script_enabled=False,viewport={'width':390,'height':844})
        # Inline exact native CSS only; no service, persistent cache or network.
        html = dokumen(ROOT)
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html,'html.parser')
        for link in soup.select('link[rel=stylesheet]'):
            name = Path(urlsplit(link['href']).path).name
            asset = next((p for p in [ROOT/'app/web/static'/name,ROOT/'hmu_tampilan/static'/name] if p.exists()),None)
            if asset:
                style = soup.new_tag('style');style.string = asset.read_text();link.replace_with(style)
        page.route('**/*',lambda route:route.abort())
        page.set_content(str(soup))
        expect(page.locator('.portal-sidebar')).to_be_visible()
        expect(page.locator('.portal-bawah')).to_be_hidden()
        page.locator('#akhir-contoh').scroll_into_view_if_needed()
        expect(page.locator('#akhir-contoh')).to_be_in_viewport()
        assert page.evaluate('scrollY') > 0
        browser.close()
