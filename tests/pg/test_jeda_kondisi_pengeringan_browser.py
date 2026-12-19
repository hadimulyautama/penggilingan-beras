"""Existing Pengeringan menu/form with actual HTTP/Rust and transport fault deltas."""
import json,os
from contextlib import nullcontext
from pathlib import Path
import httpx,pytest
from playwright.async_api import expect
from app.web import jeda_kondisi_rust as bridge
from app.penggilingan.gudang1.services import jeda as native
from tests.pg.test_jeda_kondisi_pengeringan_rust import world,pengeringan,dryer_pabrik,snapshot,count,interval
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.jeda_writer_browser import browser
pytestmark=[pytest.mark.asyncio,pytest.mark.skipif(os.getenv('UJI_JEDA_BROWSER')!='1',reason='Explicit WebKit delta')]

@pytest.mark.parametrize('width,role,fault',[(390,'admin','response'),(1280,'operator','none'),(390,'admin','truncated'),(390,'admin','offline')])
async def test_existing_menu_save_history_and_replay(pg,world,monkeypatch,width,role,fault):
 c=world['c'] if role=='admin' else await _client(pg,role,'Gudang 1');before=await snapshot(pg);before_interval=await interval(pg);posts=[];markers=[];out=Path(os.environ['BUKTI_JEDA_WRITER']);out.mkdir(parents=True,exist_ok=True)
 try:
  async with browser(c,width) as page:
   def request(req):
    if req.url.endswith('/api/actions/ubah-kondisi-jeda') and req.method=='POST':posts.append(req.post_data_json)
   page.on('request',request);page.on('response',lambda r:markers.append((r.url,r.status,r.headers.get('x-padiflow-writer'))))
   await page.goto(page.fixture_base+'/pekerjaan')
   await page.locator('section[aria-label="Pekerjaan"] a[href*="tab=berjalan"]').first.click()
   await page.locator('a[href^="/proses-aktif/pengeringan/'+world['kode']+'"]').first.click()
   root=page.locator('.pengeringan-detail');await expect(root).to_have_attribute('data-desain-siap','1')
   await root.locator('.dr-menu > summary').click()
   await root.locator('.dr-menu a[href*="buka=ubah_kondisi_proses"]').click()
   asset=await page.request.get(page.fixture_base+'/static/aksi.js');assert 'var kondisiPengeringan' in await asset.text()
   dialog=page.locator('#lembar');await expect(dialog).to_be_visible();await expect(dialog.locator('[data-name="proses"]')).to_have_value('pengeringan:'+world['kode'])
   await dialog.locator('#f_sebab').select_option('Mesin dryer rusak');await dialog.locator('#f_catatan').fill('Uji kondisi '+fault)
   await dialog.locator('#simpan').click();await expect(dialog.locator('#ya')).to_have_text('Simpan kondisi; tetap dijeda')
   await page.screenshot(path=str(out/f'konfirmasi-{width}-{fault}.png'),full_page=True)
   real=bridge._KLIEN.post
   async def lost(*args,**kw):
    response=await real(*args,**kw)
    if args[0].endswith('/pengeringan') and response.status_code==200:raise httpx.ReadError('Synthetic lost response after real commit')
    return response
   async def no_native(*a,**kw):raise AssertionError('No Native fallback after Rust request')
   if fault=='truncated':
    # Inject a browser response fault after real HTTP/commit, including when
    # the existing service worker participates; do not mock the writer.
    await page.evaluate("""() => { window._ujiFetch=window.fetch; window._ujiTruncated=0; window.fetch=async function(url,options){const response=await window._ujiFetch.apply(this,arguments);if(String(url).endsWith('/api/actions/ubah-kondisi-jeda')&&options&&options.method==='POST'){if(response.status!==200||response.headers.get('x-padiflow-writer')!=='laravel-rust/0.2.0;jeda-kondisi-v1')throw Error('Synthetic transport expected real Rust commit');window._ujiTruncated++;return new Response('{',{status:response.status,headers:response.headers});}return response;}; }""")
   if fault=='offline':await page.context.set_offline(True)
   with monkeypatch.context() as m:
    m.setattr(native,'perbarui_kondisi',no_native)
    if fault=='response':m.setattr(bridge._KLIEN,'post',lost)
    await dialog.locator('#ya').click()
    if fault!='none':
     await expect(dialog.locator('#simpan')).to_be_visible();await expect(dialog).to_contain_text('Simpan belum terkonfirmasi')
     assert await count(pg)==([0,0,1] if fault=='offline' else [1,1,1])
     await expect(dialog.locator('#f_catatan')).to_have_value('Uji kondisi '+fault)
   if fault!='none':
    if fault=='offline':await page.context.set_offline(False)
    if fault=='truncated':
     assert await page.evaluate('window._ujiTruncated')==1
     await page.evaluate('window.fetch=window._ujiFetch')
    await dialog.locator('#simpan').click();await expect(dialog.locator('#ya')).to_have_text('Simpan kondisi; tetap dijeda')
    with monkeypatch.context() as m:
     m.setattr(native,'perbarui_kondisi',no_native);await dialog.locator('#ya').click()
   await expect(dialog).not_to_be_visible();await expect(page.locator('.pengeringan-jeda')).to_contain_text('Mesin dryer rusak')
   if fault!='none':assert len(posts)==2 and posts[0]['kunci_kiriman']==posts[1]['kunci_kiriman']
   assert any('/ubah-kondisi-jeda' in u and status==200 and marker=='laravel-rust/0.2.0;jeda-kondisi-v1' for u,status,marker in markers)
   assert await count(pg)==[1,1,1] and await interval(pg)==before_interval
   status=await c.post('/api/actions/status-kondisi-jeda',json=posts[-1],headers={'X-CSRF-Token':__import__('tests.pg.formulir',fromlist=['cap_formulir']).cap_formulir(c)});assert status.status_code==200 and status.json()['state']=='saved',status.text
   await page.locator('.pengeringan-detail').get_by_role('tab',name='Riwayat',exact=True).click()
   await expect(page.locator('#riwayat-jeda').get_by_text('Uji kondisi '+fault,exact=True)).to_be_visible()
   assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
   await page.screenshot(path=str(out/f'tersimpan-{width}-{fault}.png'),full_page=True)
   await page.reload();await expect(page.locator('#riwayat-jeda').get_by_text('Uji kondisi '+fault,exact=True)).to_be_visible()
   assert await count(pg)==[1,1,1] and await snapshot(pg)==before
   (out/f'proof-{width}-{fault}.json').write_text(json.dumps({'viewport':width,'role':role,'fault':fault,'entry':'Pekerjaan → Berjalan → Pengeringan → Perbarui kondisi → Riwayat','actual_rust':True,'same_intent_replay':fault!='none','condition_events':1,'audits':1,'other_tables_unchanged':True,'real_data':False},indent=2)+'\n')
 finally:
  if c is not world['c']:await c.aclose()
