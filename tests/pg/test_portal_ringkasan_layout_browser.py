"""Layout ringkasan pelanggan setelah seluruh CSS native selesai dimuat."""
import json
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
