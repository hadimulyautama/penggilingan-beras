import pytest
from playwright.async_api import expect
from sqlalchemy import select
from app.models import Notification
from app.services import retensi_kabar
from tests.pg.test_kabar import orang,_tulis
from tests.pg.test_kabar_perbaikan_browser import browser_app,kondisi
pytestmark=pytest.mark.asyncio

@pytest.mark.parametrize('width',[390,1440])
async def test_retention_caption_and_no_expired_cards(pg,orang,width):
    old=await _tulis(pg,tipe='uji_retensi',pesan='RETENSI-OLD',untuk='admin',umur_hari=3)
    await _tulis(pg,tipe='uji_retensi',pesan='RETENSI-FRESH',untuk='admin')
    state=kondisi()
    async with browser_app(pg,orang['admin'],width,state) as (page,origin):
        await page.goto(origin+'/kabar')
        await expect(page.locator('.kb-item[data-kabar-id]')).to_have_count(1)
        await expect(page.locator('.kb-caption')).to_contain_text('2 hari (48 jam)')
        await expect(page.locator('.kb-description')).to_contain_text('RETENSI-FRESH')
        await expect(page.locator('[data-kabar-belum]')).to_contain_text('(1)')
        assert 'RETENSI-OLD' not in await page.locator('[data-kb-list]').inner_text()
        assert not state['posts']
    async with pg() as db:
        assert await db.get(Notification,old) is not None
        async with db.begin_nested():assert (await retensi_kabar.hapus_batch(db))['kabar']==1
        await db.commit()
    async with pg() as db:assert await db.get(Notification,old) is None

async def test_mobile_expired_anchor_offers_latest_without_404(pg,orang,monkeypatch):
    from datetime import timedelta
    from app.database import now_local
    now=now_local();monkeypatch.setattr(retensi_kabar,'now_local',lambda:now)
    async with pg() as db:
        db.add_all([Notification(tipe='uji',pesan=f'OLD-CURSOR-{i}',target_role='admin',created_at=now-timedelta(hours=47)) for i in range(21)])
        db.add(Notification(tipe='uji',pesan='FRESH-CURSOR',target_role='admin',created_at=now));await db.commit()
    state=kondisi()
    async with browser_app(pg,orang['admin'],390,state) as (page,origin):
        await page.goto(origin+'/kabar?batas=10');await expect(page.locator('.kb-item[data-kabar-id]')).to_have_count(10)
        monkeypatch.setattr(retensi_kabar,'now_local',lambda:now+timedelta(hours=2))
        async with pg() as db:
            async with db.begin():assert (await retensi_kabar.hapus_batch(db))['kabar']==21
        await page.locator('.kb-pagination').scroll_into_view_if_needed();await page.evaluate('window.scrollBy(0,200)')
        await expect(page.get_by_role('heading',name='Halaman Kabar tidak tersedia lagi')).to_be_visible()
        await expect(page.locator('[data-kabar-belum]')).to_contain_text('(1)')
        await expect(page.locator('.kb-item[data-kabar-id]')).to_have_count(0)
        await page.get_by_role('link',name='Kembali ke kabar terbaru').click()
        await expect(page.locator('.kb-description')).to_contain_text('FRESH-CURSOR')
        assert not state['posts']
