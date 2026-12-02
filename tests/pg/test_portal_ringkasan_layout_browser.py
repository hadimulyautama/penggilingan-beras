"""Layout ringkasan pelanggan setelah seluruh CSS native selesai dimuat."""
import json
import asyncio
import hashlib
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
import pytest
from playwright.async_api import expect
from tests.pg.test_portal_alur_hp import alur, portal, catatan, transaksi, qc  # noqa:F401
from tests.pg.test_portal_pelanggan import client
from tests.pg.test_pengeringan_desain_browser import browser
from tests.pg.test_halaman_bertahap import _sidik

pytestmark = pytest.mark.asyncio


async def settled(page):
    await page.wait_for_function("""()=>{
      function loaded(sheet){try{return !!sheet && [...sheet.cssRules].every(
        r=>r.type!==3 || loaded(r.styleSheet))}catch{return false}}
      return [...document.querySelectorAll('link[rel=stylesheet],style')].every(e=>loaded(e.sheet));
    }""")
    await page.evaluate('()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')


async def measure(page):
    return await page.locator('#panel-ringkasan .proses-detail__statistik').evaluate("""g=>{
      const rect=n=>{const r=n.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,bottom:r.bottom}};
      return {grid:rect(g),columns:getComputedStyle(g).gridTemplateColumns,
        children:[...g.children].map(n=>({tag:n.tagName,...rect(n)})),
        cards:[...g.querySelectorAll('article')].map(n=>({rect:rect(n),
          label:rect(n.querySelector('span')),value:rect(n.querySelector('strong'))})),
        overflow:document.documentElement.scrollWidth>innerWidth+1};
    }""")


@pytest.mark.parametrize('width', [320, 390, 1280])
@pytest.mark.parametrize('kind', ['giling', 'sosoh'])
async def test_ringkasan_tidak_terjepit_atau_meregang(pg, portal, alur, width, kind, tmp_path, monkeypatch):
    monkeypatch.setenv('UJI_IPHONE', '1')
    before = await _sidik(pg)
    readings = []
    async with client(portal.accounts[0]) as own:
      async with browser(own, width) as page:
        try:
          await page.goto('https://uji' + alur[kind])
          await settled(page)
          ratio = page.locator('#panel-ringkasan .pelanggan-rasio-hasil')
          await ratio.locator('summary').click()
          await expect(ratio).to_have_attribute('open', '')
          readings.append(await measure(page))
          await page.locator('#panel-ringkasan .proses-detail__statistik').screenshot(path=str(tmp_path / f'{kind}-{width}.png'))
          layout = readings[-1]
          assert not layout['overflow'], layout
          if width <= 700:
            assert all(abs(c['w'] - layout['grid']['w']) < 2 for c in layout['children']), layout
          for card in layout['cards']:
            assert card['value']['y'] - card['label']['bottom'] < 30, layout
            assert card['rect']['h'] < 220, layout
          for tab in ('bahan', 'hasil', 'riwayat', 'ringkasan'):
            await page.locator('#tab-' + tab).click()
            await expect(page.locator('#panel-' + tab)).to_be_visible()
          await page.reload()
          await settled(page)
          await page.locator('#panel-ringkasan .pelanggan-rasio-hasil summary').click()
          readings.append(await measure(page))
          assert readings[0]['columns'] == readings[1]['columns']
          assert not await page.locator('main form[method=post], main [data-post]').count()
          assert 'Rahasia Pelanggan B' not in await page.content()
        finally:
          (tmp_path / 'layout.json').write_text(json.dumps(readings, indent=2))
    assert await _sidik(pg) == before


@asynccontextmanager
async def pwa_server(baseline_css):
    """Real localhost HTTP and native worker; only old CSS bytes are replayed.

    This is a browser asset upgrade/rollback test, not an image startup test.
    No browser routing, cache clearing, or production environment is used.
    """
    import uvicorn
    from starlette.responses import Response
    from app.main import app
    calls = []
    async def guarded(scope, receive, send):
        if scope['type'] == 'http':
            method, path = scope['method'], scope['path']
            calls.append((method, path))
            if method == 'POST':
                assert path == '/pelanggan/monitoring/aktivitas', (method, path)
                await Response(status_code=204)(scope, receive, send)
                return
            if path == '/static/portal-pelanggan.css' and b'fixture-before' in scope['query_string']:
                await Response(baseline_css, media_type='text/css', headers={
                    'Cache-Control': 'public, max-age=31536000, immutable'})(scope, receive, send)
                return
        await app(scope, receive, send)
    runner = uvicorn.Server(uvicorn.Config(guarded, host='127.0.0.1', port=59365,
        lifespan='off', access_log=False, log_level='warning', timeout_graceful_shutdown=3))
    task = asyncio.create_task(runner.serve())
    try:
        for _ in range(200):
            if runner.started: break
            if task.done(): await task
            await asyncio.sleep(.02)
        assert runner.started
        yield 'http://127.0.0.1:59365', calls
    finally:
        runner.should_exit = True
        await asyncio.wait_for(task, 10)


async def test_other_processes_and_PWA_css_upgrade_rollback(pg, portal, alur, tmp_path, monkeypatch):
    import hmu_tampilan
    from playwright.async_api import async_playwright
    from tests.profil_browser import mesin, konteks
    monkeypatch.setenv('UJI_IPHONE', '1')
    baseline = '55376d4455f573d56fb2512e8d9090fc5a51853a'
    old_css = subprocess.check_output(['git', 'show', baseline + ':app/web/static/portal-pelanggan.css'])
    current_css = Path('app/web/static/portal-pelanggan.css').read_bytes()
    before = await _sidik(pg)
    records = []
    async with client(portal.accounts[0]) as own:
      async with pwa_server(old_css) as (origin, calls):
       async with async_playwright() as pw:
        engine = await mesin(pw).launch()
        context = await engine.new_context(**konteks(pw, 390, 900), service_workers='allow')
        await context.add_cookies([dict(name=c.name, value=c.value, url=origin) for c in own.cookies.jar])
        page = await context.new_page()
        try:
          for stage in ('before', 'after', 'before', 'after'):
            monkeypatch.setattr(hmu_tampilan, 'CAP_ASET', '604-fixture-' + stage)
            response = await page.goto(origin + alur['sosoh'], wait_until='load')
            assert response.status == 200
            await settled(page)
            await page.evaluate('()=>navigator.serviceWorker.ready.then(()=>true)')
            await page.wait_for_function('()=>!!navigator.serviceWorker.controller')
            css_url = await page.locator('link[href*="portal-pelanggan.css"]').first.get_attribute('href')
            asset = await context.request.get(origin + css_url)
            expected_css = old_css if stage == 'before' else current_css
            assert await asset.body() == expected_css
            ratio = page.locator('#panel-ringkasan .pelanggan-rasio-hasil')
            assert not await ratio.evaluate('n=>n.open')
            closed = await measure(page)
            await ratio.locator('summary').click()
            opened = await measure(page)
            assert len(opened['columns'].split()) == (3 if stage == 'before' else 1)
            if stage == 'after':
                assert all(abs(c['w']-closed['grid']['w']) < 2 for c in closed['children'])
                await page.screenshot(path=str(tmp_path / 'portal-sosoh-full-390.png'), full_page=True)
                note = ratio.locator('p')
                # WebKit's "if needed" regards content behind a fixed bar as
                # visible. Explicitly scroll, as a reader can, then measure
                # the usable viewport rather than Playwright visibility.
                await note.evaluate('n=>n.scrollIntoView({block:"center",behavior:"instant"})')
                await settled(page)
                assert await note.evaluate('n=>{const r=n.getBoundingClientRect(),b=document.querySelector(".portal-bawah").getBoundingClientRect();return r.bottom<=b.top+1}')
                await page.screenshot(path=str(tmp_path / 'portal-note-visible-390.png'))
                # Without the customer scope the original operator layout is
                # still three columns, in the same CSS-loaded document.
                await page.locator('body').evaluate('n=>n.classList.remove("portal-customer")')
                assert len((await measure(page))['columns'].split()) == 3
                await page.locator('body').evaluate('n=>n.classList.add("portal-customer")')
            records.append(dict(stage=stage, css_url=css_url,
                sha256=hashlib.sha256(expected_css).hexdigest(), closed=closed, opened=opened))
            await page.reload(wait_until='load')
            await settled(page)
            assert len((await measure(page))['columns'].split()) == (3 if stage == 'before' else 1)
          for kind in ('pengeringan', 'pendinginan', 'giling', 'sosoh'):
            assert (await page.goto(origin + alur[kind], wait_until='load')).status == 200
            await settled(page)
            assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth+1')
            for card in await page.locator('.proses-detail__statistik > *').all():
                assert await card.evaluate('n=>n.getBoundingClientRect().height') < 260
            for tab in await page.locator('.portal-proses-tabs [role=tab]').all():
                await tab.click()
                await expect(page.locator('#' + await tab.get_attribute('aria-controls'))).to_be_visible()
          assert not [c for c in calls if c[0] == 'POST' and c[1] != '/pelanggan/monitoring/aktivitas']
        finally:
          (tmp_path / 'pwa-layout.json').write_text(json.dumps(records, indent=2))
          await context.close()
          await engine.close()
    assert await _sidik(pg) == before


async def test_completed_history_layout(pg, portal):
    # `alur` intentionally reopens processes for the active-screen tests.
    # The original portal fixture contains completed records for history.
    before = await _sidik(pg)
    async with client(portal.accounts[0]) as own:
      async with browser(own, 390) as page:
        for kind in ('giling', 'sosoh', 'transfer'):
            path = f'/pelanggan/riwayat-{kind}/{portal.process[0][kind]}'
            response = await page.goto('https://uji' + path, wait_until='load')
            assert response.status == 200, path
            await settled(page)
            assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth+1')
            for card in await page.locator('.proses-detail__statistik > *').all():
                assert await card.evaluate('n=>n.getBoundingClientRect().height') < 260
    assert await _sidik(pg) == before
