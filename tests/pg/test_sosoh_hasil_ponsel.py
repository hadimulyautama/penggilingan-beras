"""Susunan Hasil HP, bobot/persen dan kontrol native tetap utuh."""
import os,json
from pathlib import Path
import pytest
from sqlalchemy import event
from playwright.async_api import expect
from app.penggilingan.gudang2 import polishing as p
from tests.pg.test_pk_karung import dunia,batch_baru,pindah
from tests.pg.test_sosoh_neraca_sementara_browser import view
from tests.pg.test_riwayat_giling import _klien
from tests.pg.test_form_selesai_penyosohan import fakta
from tests.pg.test_muat_sekali_browser import BASE
pytestmark=pytest.mark.asyncio

@pytest.fixture
async def mixed(pg,dunia):
 async with pg() as db:
  from app.services.seed import seed_jenis_hasil
  await seed_jenis_hasil(db);await db.commit()
  user,batch,it=await batch_baru(db,dunia,n=200,w=10000)
  await pindah(db,user,it,120,silo='A');await pindah(db,user,it,80,silo='B')
  proc=(await p.mulai_penyosohan(db,user=user,nama_silos=['A','B'])).proc
  for jenis,kg in {'sayur':500,'medium':1000,'medsuper':700,'premium':5100}.items():
   await p.catat_output(db,user=user,kode=proc.kode_proses,jenis=jenis,berat_kumulatif=kg)
  await db.commit()
  return proc.kode_proses

async def layout(page):
 return await page.locator('#hasil').evaluate('''e=>({height:e.getBoundingClientRect().height,rows:[...e.querySelectorAll('[data-kb-output]')].slice(0,6).map(r=>({type:r.dataset.kbOutput,height:r.getBoundingClientRect().height,width:r.getBoundingClientRect().width,input:r.querySelector('input').getBoundingClientRect().toJSON(),button:r.querySelector('[data-kb-output-action]')?.getBoundingClientRect().toJSON(),font:getComputedStyle(r.querySelector('.sr-work-percent')).fontSize})),overflow:document.documentElement.scrollWidth>innerWidth})''')

@pytest.mark.parametrize('width',[320,390,650,1440])
async def test_hasil_ringkas_angka_tetap_terbaca(pg,mixed,width):
 before=await fakta(pg);engine=pg.kw['bind'].sync_engine
 async with await _klien(pg,peran='admin',gudang='Gudang karung') as c:
  def readonly(conn,cursor,sql,*args):assert sql.lstrip().startswith('SELECT')
  event.listen(engine,'before_cursor_execute',readonly)
  try:
   async with view(c,width) as (page,posts,errors):
    await page.set_viewport_size({'width':width,'height':2200})
    await page.goto(BASE+'/proses-aktif/sosoh/'+mixed)
    root=page.locator('[data-sosoh-ringkas]');await root.locator('[data-sr-tab=hasil]').click()
    for jenis,percent in {'sayur':'5,00%','medium':'10,00%','medsuper':'7,00%','premium':'51,00%'}.items():
     row=root.locator('[data-kb-output='+jenis+']')
     await expect(row.locator('.sr-work-percent')).to_contain_text(percent)
     await expect(row.locator('[data-kb-output-action]')).to_be_enabled()
    result=await layout(page);assert not result['overflow']
    if width<=650:
     await expect(root.locator('.sr-output-head>span:last-child')).to_be_hidden()
     for row in result['rows']:
      assert row['button']['width']>=44 and row['button']['height']>=44
      assert row['input']['height']>=44 and float(row['font'].removesuffix('px'))>=13
     assert await root.locator('[data-kb-output=medium]>span:last-child').evaluate("e=>getComputedStyle(e,'::before').content")=='"Perubahan "'
    else:
     await expect(root.locator('.sr-output-head>span:last-child')).to_have_text('Pertambahan')
     await expect(root.locator('.sr-output-head>span:last-child')).to_be_visible()
     assert await root.locator('[data-kb-output=medium]>div').evaluate("e=>getComputedStyle(e).display")!='contents'
    out=Path(os.environ['PHASE_OUT']) if os.getenv('PHASE_OUT') else None
    if out:
     await root.locator('#hasil').screenshot(path=str(out/f'hasil-{width}.png'))
     (out/f'layout-{width}.json').write_text(json.dumps(result,indent=2))
    await page.evaluate("document.body.classList.remove('terik')")
    for row in await root.locator('[data-kb-output]').all():
     if not await row.is_visible():continue
     await expect(row.locator('.sr-work-percent')).to_be_visible()
     if width<=650:
      assert await row.locator('[data-kb-output-action]').evaluate("e=>getComputedStyle(e,'::before').maskImage")!='none'
      assert await row.locator('.sr-work-percent').evaluate("e=>{const a=e.getBoundingClientRect();const r=document.createRange();r.selectNodeContents(e);return [...r.getClientRects()].every(b=>b.left>=a.left-1&&b.right<=a.right+1)}")
    if out:await root.locator('#hasil').screenshot(path=str(out/f'hasil-gelap-{width}.png'))
    await page.evaluate("document.body.classList.add('terik')")
    field=root.locator('[data-kb-output=medium] input');await field.fill('1100')
    await expect(root.locator('[data-kb-output=medium] .sr-work-percent')).to_contain_text('11,00%')
    await expect(root.locator('[data-kb-output=medium]>span:last-child')).to_contain_text('100,00 kg')
    await expect(root.locator('.sr-work-result-balance')).to_contain_text('7.400,00 kg')
    if out:await root.locator('#hasil').screenshot(path=str(out/f'pratinjau-{width}.png'))
    await root.locator('[data-sr-tab=ringkasan]').click()
    # Ringkasan beras total tersimpan 7300, bukan pratinjau yang belum dikomit.
    await expect(root.locator('[data-sr-live-balance]')).to_contain_text('7.300,00 kg')
    await root.locator('[data-sr-tab=hasil]').click();await expect(field).to_have_value('1100')
    assert not (await layout(page))['overflow']
    await field.fill('1000');await expect(root.locator('.sr-work-result-balance')).to_contain_text('Neraca hasil tercatat')
    if width==390:
     correction=root.get_by_role('button',name='Koreksi hasil medium',exact=True)
     await correction.focus();await page.keyboard.press('Enter')
     await expect(root.locator('[data-koreksi-bahan]')).to_be_visible()
     await root.get_by_role('button',name='Tutup koreksi',exact=True).click()
     await expect(correction).to_be_focused()
    assert not errors,errors
    assert all(path.endswith('/neraca/pratinjau') for path in posts),posts
  finally:event.remove(engine,'before_cursor_execute',readonly)
 assert await fakta(pg)==before
