"""Native app/DB, real clicks, and no production sessions or data."""
import asyncio
import json
import os
import re
from decimal import Decimal as D
from pathlib import Path
from contextlib import asynccontextmanager
import pytest
from sqlalchemy import select,func
from playwright.async_api import async_playwright,expect
from app.models import ByproductStock,Peristiwa
from app.services import kepemilikan_otomatis as auto
from tests.pg.test_kepemilikan_broken_otomatis import world,seed
from tests.pg.test_riwayat_giling import _klien
from tests.profil_browser import mesin

pytestmark=pytest.mark.asyncio


@asynccontextmanager
async def server():
    import uvicorn
    from starlette.responses import Response,StreamingResponse
    from app.main import app
    state=dict(drop_reply=False,reject_preview=False,calls=[])
    async def guarded(scope,receive,send):
        if scope['type']=='http':
            path=scope['path'];method=scope['method'];state['calls'].append((method,path))
            if path=='/api/aliran':
                # Valid, DB-free heartbeat transport for this ownership-only
                # fixture. Error responses race document reload in WebKit.
                async def heartbeat():
                    while True:
                        yield ': fixture heartbeat\n\n'
                        await asyncio.sleep(.25)
                await StreamingResponse(heartbeat(),media_type='text/event-stream',headers={'Cache-Control':'no-store'})(scope,receive,send);return
            if method=='POST' and path.endswith('/periksa') and state['reject_preview']:
                state['reject_preview']=False
                await Response('{"detail":"Pembacaan tertunda, coba lagi."}',status_code=503,media_type='application/json')(scope,receive,send);return
            if method=='POST' and path.endswith('/simpan') and state['drop_reply']:
                state['drop_reply']=False;messages=[]
                async def capture(message):messages.append(message)
                await app(scope,receive,capture)
                assert messages[0]['status']==200
                await Response('{"detail":"Respons terputus setelah commit."}',status_code=503,media_type='application/json')(scope,receive,send);return
        await app(scope,receive,send)
    runner=uvicorn.Server(uvicorn.Config(guarded,host='127.0.0.1',port=59364,lifespan='off',access_log=False,log_level='warning',timeout_graceful_shutdown=3))
    task=asyncio.create_task(runner.serve())
    try:
        for _ in range(200):
            if runner.started:break
            if task.done():await task
            await asyncio.sleep(.02)
        assert runner.started
        yield 'http://127.0.0.1:59364',state
    finally:
        runner.should_exit=True
        await asyncio.wait_for(task,10)


def settings(tmp_path):
    return Path(os.environ.get('DETAIL_OUT') or str(tmp_path)), os.environ.get('OWNER_BROWSER') or os.environ.get('UJI_BROWSER','chromium')


@pytest.mark.parametrize('width',[390,1440])
@pytest.mark.parametrize('mode',['normal','lost_reply'])
async def test_tautan_sumber_historis_native_dan_pemulihan(pg,world,width,mode,tmp_path,with_pending=False):
    w=world;p=await seed(pg,w)
    if with_pending:
        from tests.pg.test_kepemilikan_broken_review import order
        await order(pg,w)
    client=await _klien(pg,peran='admin')
    out,engine=settings(tmp_path);out.mkdir(parents=True,exist_ok=True)
    suffix='-pending' if with_pending else ''
    report={'entry':'historical direct source URL; current FIFO link verified separately','status':'FAIL','engine':engine,'width':width,'mode':mode,'pending':with_pending,'fixture':True}
    async with server() as (origin,state):
        async with async_playwright() as pw:
            browser=await mesin(pw,engine).launch()
            context=await browser.new_context(viewport=dict(width=width,height=900),has_touch=width==390,is_mobile=width==390,service_workers='allow')
            await context.add_cookies([dict(name=c.name,value=c.value,url=origin) for c in client.cookies.jar])
            page=await context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            try:
                await page.goto(origin+'/stok-produk/detail?jenis=broken',wait_until='load')
                # Kartu stok kini memilih FIFO; alur itu diuji test_stok_pindah_fifo_browser.
                # Tautan sumber proses lama tetap kontrak kompatibilitas: jangan
                # mengganti hitungan/retry-nya dengan asumsi FIFO pada fixture campuran.
                row=page.locator('tr[data-bentuk-stok="Kemasan otomatis"]').first
                await row.locator('details.produk-aksi > summary').click()
                await expect(row.locator('[data-pindah-kepemilikan]')).to_have_attribute('href',re.compile(r'^/stok/pindah/'))
                response=await page.goto(origin+f'/stok/sumber/{auto.KIND}/{p}?tindakan=pindah')
                assert response.status==200
                await expect(page.locator('[data-kepemilikan-sumber]')).to_be_visible()
                await page.get_by_role('combobox',name='Pemilik tujuan').fill('Pelanggan A')
                await page.get_by_role('option',name='Pelanggan A',exact=True).click()
                await page.locator('input[name=quantity]').fill('800.00')
                # A failed preview preserves values and cannot create sources.
                state['reject_preview']=True
                await page.get_by_role('button',name='Periksa perpindahan',exact=True).click()
                await expect(page.locator('[data-kod-error]')).to_contain_text('Pembacaan tertunda')
                await expect(page.locator('input[name=quantity]')).to_have_value('800.00')
                await page.get_by_role('button',name='Periksa perpindahan',exact=True).click()
                await expect(page.get_by_role('heading',name='Periksa perpindahan',exact=True)).to_be_visible()
                await expect(page.locator('[data-kod-isi]')).to_contain_text('800,00 kg')
                if with_pending:await expect(page.locator('[data-kod-isi]')).to_contain_text('500,00 kg')
                # Leaving review is a UI action and never saves ownership.
                await page.get_by_role('button',name='Ubah isian',exact=True).click()
                await page.get_by_role('button',name='Kembali ke detail',exact=True).click()
                async with pg() as db:
                    assert await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis==auto.OP))==0
                    assert await db.scalar(select(func.count()).select_from(ByproductStock).where(ByproductStock.source_id==p,ByproductStock.source_type=='polishing'))==0
                await page.get_by_role('button',name='Lanjutkan pindah kepemilikan',exact=True).click()
                await page.get_by_role('button',name='Periksa perpindahan',exact=True).click()
                await page.locator('.kod-check input').check()
                state['drop_reply']=mode=='lost_reply'
                await page.get_by_role('button',name='Konfirmasi pindah kepemilikan',exact=True).evaluate('(b)=>{b.click();b.click();}')
                if mode=='lost_reply':
                    await expect(page.get_by_role('button',name='Periksa status simpan',exact=True)).to_be_visible()
                    # Reload retains the same uncertain key and never reposts.
                    await page.reload(wait_until='load')
                    await page.get_by_role('button',name='Periksa status simpan',exact=True).click()
                await expect(page.locator('[data-kod-status]')).to_contain_text('Kepemilikan dipindahkan')
                assert sum(m=='POST' and x.endswith('/simpan') for m,x in state['calls'])==1
                await expect(page.locator('[data-kod-isi]')).to_contain_text('1.100,00 kg' if with_pending else '1.600,00 kg')
                assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                await page.screenshot(path=str(out/f'ownership-{width}-{mode}{suffix}.png'),full_page=True)
                await page.reload(wait_until='load')
                await expect(page.locator('[data-kod-isi]')).to_contain_text('1.100,00 kg' if with_pending else '1.600,00 kg')
                async with pg() as db:
                    assert await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis==auto.OP))==1
                    assert await auto.saldo(db,w['owners'][0])==D('5800.55')
                assert not errors,errors
                report.update(status='PASS',one_save=True,preview_failure_and_cancel_no_write=True,recovery_same_key=True,no_horizontal_overflow=True)
            finally:
                report['page_errors']=errors
                report['sse_requests']=sum(x=='/api/aliran' for m,x in state['calls'])
                (out/f'browser-{width}-{mode}{suffix}.json').write_text(json.dumps(report,indent=2))
                await context.close();await browser.close();await client.aclose()


@pytest.mark.parametrize('width',[390,1440])
async def test_native_pending_order_and_lost_save_reply(pg,world,width,tmp_path):
    await test_tautan_sumber_historis_native_dan_pemulihan(pg,world,width,'lost_reply',tmp_path,with_pending=True)


async def test_normal_environment_defaults(tmp_path,monkeypatch):
    for name in ['DETAIL_OUT','OWNER_BROWSER','UJI_BROWSER']:monkeypatch.delenv(name,raising=False)
    assert settings(tmp_path)==(tmp_path,'chromium')


async def test_browser_without_private_fixture_environment(pg,world,tmp_path,monkeypatch):
    monkeypatch.delenv('DETAIL_OUT',raising=False);monkeypatch.delenv('OWNER_BROWSER',raising=False)
    await test_tautan_sumber_historis_native_dan_pemulihan(pg,world,390,'normal',tmp_path)
    assert (tmp_path/'browser-390-normal.json').is_file()
