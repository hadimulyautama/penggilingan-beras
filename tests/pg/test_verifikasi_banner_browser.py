"""Scoped notice layout through the existing operator entry; synthetic only."""
import json,os
from pathlib import Path
import pytest
from sqlalchemy import text
from app.models import User
from app.services import barang_keluar as bk
from tests.pg.test_barang_keluar import gudang,_perintah,_klien
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.jeda_writer_browser import browser
pytestmark=pytest.mark.asyncio

async def facts(pg):
 async with pg() as db:
  return {t:list((await db.execute(text(f'SELECT to_jsonb(t) FROM {t} t ORDER BY id'))).scalars()) for t in ('outgoing_records','outgoing_items','activity_logs','peristiwa','finished_goods_stock','byproduct_stock')}

@pytest.mark.parametrize('width',[375,390,1280])
async def test_missing_ticket_policy_fills_width_without_reenabling_verification(pg,gudang,width,tmp_path):
 from playwright.async_api import expect
 record=await _perintah(pg,gudang,karung=40,pembeli='Toko Uji Kebijakan')
 async with pg() as db:await bk.muat_semua(db,user=await db.get(User,gudang['op']),rec_id=record.rec.id)
 before=await facts(pg);out=Path(os.environ.get('BUKTI_BANNER',str(tmp_path)));out.mkdir(parents=True,exist_ok=True)
 # Follow the server's configured identity mode; never replace a required grant
 # with a legacy token in a company-scoped environment.
 client=await _client(pg,'admin') if os.environ.get('HMU_COMPANY_ID') else await _klien(pg,gudang['adm'],'banner-synthetic')
 async with client:
  check=await client.get('/barang-keluar?q='+record.rec.kode)
  assert check.status_code==200,check.text[:500]
  async with browser(client,width) as page:
   posts=[];page.on('request',lambda r:posts.append(r.url) if r.method=='POST' and '/api/actions/' in r.url else None)
   await page.goto(page.fixture_base+'/barang-keluar?q='+record.rec.kode)
   await page.locator('tr[data-detail-keluar] a').filter(has_text=record.rec.kode).click()
   root=page.locator('[data-verifikasi-pengiriman][data-inline]');policy=root.locator('p.nota--hati')
   await expect(policy).to_contain_text('Total muatan normatif mulai 1.000 kg wajib ditautkan tiket timbang keluar yang sah dan selesai sebelum verifikasi.')
   await expect(root.get_by_role('button',name='Verifikasi pengiriman',exact=True)).to_be_disabled()
   metrics=await policy.evaluate('e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return {width:r.width,height:r.height,display:s.display,columns:s.gridTemplateColumns,childCount:e.children.length,text:e.textContent}}')
   assert metrics['width']>=240 and metrics['height']<180,metrics
   assert metrics['childCount']==0,metrics
   assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
   await page.screenshot(path=str(out/f'banner-{width}.png'),full_page=True)
   await page.reload();await expect(policy).to_be_visible();await expect(root.get_by_role('button',name='Verifikasi pengiriman',exact=True)).to_be_disabled()
   assert not posts
   (out/f'banner-{width}.json').write_text(json.dumps(dict(width=width,metrics=metrics,verification_disabled=True,transaction_posts=0,synthetic_only=True),indent=2))
 assert await facts(pg)==before
