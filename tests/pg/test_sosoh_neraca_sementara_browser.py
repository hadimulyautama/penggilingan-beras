"""Angka sementara nyata dari API, tampilan ringkas, tidak Simpan bisnis."""
import asyncio,json,os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
import pytest
from sqlalchemy import event
from playwright.async_api import async_playwright,expect
from tests.pg.test_sosoh_basis_sementara import ongoing,dunia
from tests.pg.test_riwayat_giling import _klien
from tests.pg.test_form_selesai_penyosohan import fakta
from tests.pg.test_muat_sekali_browser import BASE
pytestmark=pytest.mark.asyncio

@asynccontextmanager
async def view(client,width):
 async with async_playwright() as pw:
  browser=await getattr(pw,os.environ.get('OWNER_BROWSER','chromium')).launch()
  ctx=await browser.new_context(viewport={'width':width,'height':950},service_workers='block')
  await ctx.add_cookies([{'name':k.name,'value':k.value,'url':BASE} for k in client.cookies.jar])
  pending=set();errors=[];posts=[];closing=False
  async def route(r):
   task=asyncio.current_task();pending.add(task)
   try:
    q=r.request;u=urlsplit(q.url)
    if closing or not q.url.startswith(BASE+'/'):await r.abort();return
    if u.path=='/api/aliran':await r.fulfill(status=204,body='');return
    if q.method not in ('GET','HEAD'):
     posts.append(u.path)
     assert u.path.endswith('/neraca/pratinjau'),'Tidak boleh ada Simpan tersirat'
    v=await client.request(q.method,u.path+('?' +u.query if u.query else ''),content=q.post_data_buffer,headers={k:v for k,v in q.headers.items() if k.lower() in ('content-type','x-csrf-token','x-pindah','accept')})
    await r.fulfill(status=v.status_code,body=v.content,headers={k:v for k,v in v.headers.items() if k.lower() not in ('content-length','content-encoding','transfer-encoding')})
   finally:pending.discard(task)
  await ctx.route('**/*',route);page=await ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
  try:yield page,posts,errors
  finally:
   closing=True
   while pending:await asyncio.gather(*list(pending),return_exceptions=True)
   await ctx.close();await browser.close()

@pytest.mark.parametrize('role,width',[('admin',320),('admin',390),('admin',1440),('operator',390),('operator',1440)])
async def test_running_balance_shared_basis_no_redundant_cards(pg,ongoing,role,width):
 w=ongoing;before=await fakta(pg);engine=pg.kw['bind'].sync_engine
 out=Path(os.environ['PHASE_OUT']) if os.getenv('PHASE_OUT') else None
 async with await _klien(pg,peran=role,gudang=w['warehouse']) as c:
  def readonly(conn,cursor,sql,*args):assert sql.lstrip().startswith('SELECT')
  event.listen(engine,'before_cursor_execute',readonly)
  try:
   async with view(c,width) as (page,posts,errors):
    await page.goto(BASE+'/proses-aktif/sosoh/'+w['kode']);root=page.locator('[data-sosoh-ringkas]')
    if role=='admin':
     balance=root.locator('[data-sr-live-balance]');await expect(balance).to_have_count(1)
     await expect(balance.locator('.sr-progress-material')).to_contain_text('12.907,49 kg')
     rice=balance.locator('tbody tr').filter(has=page.get_by_role('rowheader',name='Beras (rendemen)',exact=True))
     await expect(rice).to_contain_text('5.100,00 kg');await expect(rice).to_contain_text('39,51%')
     await expect(balance.locator('.sr-progress-gap')).to_contain_text('7.807,49 kg')
     await expect(balance.locator('.sr-progress-gap')).to_contain_text('60,49%')
     assert await root.locator('.sr-original-metrics,.sr-design-mass').count()==0
     assert await root.get_by_text('Neraca hasil & kepastian data',exact=True).count()==0
     assert await balance.get_by_role('rowheader',name='Total seluruh hasil',exact=True).count()==0
     if out:await page.screenshot(path=str(out/f'ringkasan-{role}-{width}.png'),full_page=True)
     await root.locator('[data-sr-tab=hasil]').click()
    row=root.locator('[data-kb-output=premium]');await expect(row.locator('.sr-work-percent')).to_contain_text('39,51%')
    field=row.locator('input');await field.fill('5500')
    await expect(row.locator('.sr-work-percent')).to_contain_text('42,61%',timeout=10000)
    await expect(root.locator('.sr-work-result-balance')).to_contain_text('7.407,49 kg')
    if role=='admin':
     await root.locator('[data-sr-tab=ringkasan]').click()
     # Ringkasan tetap hasil tersimpan; isian baru jelas pratinjau, bukan commit.
     await expect(root.locator('[data-sr-live-balance]')).to_contain_text('5.100,00 kg')
     await root.locator('[data-sr-tab=hasil]').click();assert await field.input_value()=='5500'
    assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
    assert not errors,errors
    if out:await page.screenshot(path=str(out/f'neraca-{role}-{width}.png'),full_page=True)
    if out:(out/f'browser-{role}-{width}.json').write_text(json.dumps(dict(role=role,width=width,engine=os.environ.get('OWNER_BROWSER'),source=os.getenv('RAILWAY_GIT_COMMIT_SHA'),basis=12907.49,beras=5100,gap=7807.49,preview_only_posts=posts,errors=errors,no_horizontal_overflow=True,production=False)))
  finally:event.remove(engine,'before_cursor_execute',readonly)
 assert await fakta(pg)==before

async def test_local_tanpa_variabel_bukti_atau_deploy(pg,ongoing,monkeypatch):
 monkeypatch.delenv('PHASE_OUT',raising=False)
 monkeypatch.delenv('RAILWAY_GIT_COMMIT_SHA',raising=False)
 await test_running_balance_shared_basis_no_redundant_cards(pg,ongoing,'admin',390)
