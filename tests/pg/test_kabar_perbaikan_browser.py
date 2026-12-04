"""Entry point Kabar asli, browser terisolasi, hanya POST status baca pribadi."""
import asyncio,json,os,socket
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
import pytest
from playwright.async_api import async_playwright,expect
from starlette.requests import Request
from starlette.responses import Response
import uvicorn
from app.main import app
from tests.pg.test_kabar import orang,_tulis
from tests.pg.test_grup_keputusan_http import _klien
from tests.pg.test_transfer_barang import lokasi,world,minta
pytestmark=pytest.mark.asyncio

@asynccontextmanager
async def browser_app(pg,uid,width,state):
    async def local(scope,receive,send):
        if scope['type']=='http':
            r=Request(scope)
            if r.url.hostname!='127.0.0.1':return await Response(status_code=403)(scope,receive,send)
            if r.url.path=='/monitoring/aktivitas':return await Response(status_code=202)(scope,receive,send)
            # SSE memakai endpoint HTTP native, bukan 503/abort tiruan.
            # WebKit dapat melaporkan access-control saat SSE tiruan putus
            # ketika reload; kanal asli juga menguji lifecycle sesi nyata.
            if r.method not in ('GET','HEAD'):
                assert r.method=='POST' and (r.url.path=='/kabar/status' or r.url.path.startswith('/kabar/') and r.url.path.endswith('/buka')), 'Bukan aksi baca pribadi'
                state['posts'].append(r.url.path)
            if r.url.path in ('/kabar','/api/halaman-bertahap/kabar'):
                state['reads'].append(r.url.path+'?'+r.url.query)
                if r.query_params.get('sebelum') and state.get('fail_older'):
                    state['fail_older']=False
                    return await Response(status_code=503)(scope,receive,send)
                if r.query_params.get('sebelum') and state.get('hold_older'):
                    state['held'].set();await state['release'].wait()
                if r.url.path=='/api/halaman-bertahap/kabar' and state.get('hold_initial'):
                    state['initial_held'].set();await state['initial_release'].wait()
        return await app(scope,receive,send)
    sock=socket.socket();sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    sock.bind(('127.0.0.1',int(os.environ['FIXTURE_HTTP_PORT'])));sock.listen(64);sock.setblocking(False)
    worker=uvicorn.Server(uvicorn.Config(local,log_level='error',lifespan='off',timeout_graceful_shutdown=3))
    task=asyncio.create_task(worker.serve(sockets=[sock]))
    try:
        for _ in range(400):
            if worker.started:break
            assert not task.done();await asyncio.sleep(.01)
        assert worker.started
        origin=f'http://127.0.0.1:{sock.getsockname()[1]}'
        async with await _klien(pg,uid) as client,async_playwright() as pw:
            browser=await getattr(pw,os.environ['OWNER_BROWSER']).launch(proxy={'server':origin})
            ctx=await browser.new_context(viewport=dict(width=width,height=850),is_mobile=width<700,has_touch=width<700,service_workers='allow')
            await ctx.add_cookies([dict(name=x.name,value=x.value,url=origin) for x in client.cookies.jar])
            page=await ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            try:
                yield page,origin
                # Galat selama pemakaian tetap wajib nol. Menutup konteks
                # membatalkan SSE WebKit; jangan menilai teardown sebagai
                # kegagalan layar, sama dengan harness HTTP native repo.
                assert not errors,errors
            finally:
                for name in ('release','initial_release'):
                    if name in state:state[name].set()
                await ctx.close();await browser.close()
    finally:
        worker.should_exit=True;await asyncio.wait_for(task,12);sock.close()


def kondisi(**kw):
    return dict(reads=[],posts=[],held=asyncio.Event(),release=asyncio.Event(),initial_held=asyncio.Event(),initial_release=asyncio.Event(),**kw)


@pytest.mark.parametrize('width',[320,390,1440])
async def test_kabar_awal_tidak_menunggu_data_dan_daftar_bertahap(pg,orang,width):
    for i in range(103):await _tulis(pg,tipe='uji_ukuran',pesan=f'KABAR-BROWSER-{i}',untuk='admin')
    state=kondisi(hold_initial=True)
    async with browser_app(pg,orang['admin'],width,state) as (page,origin):
        await page.goto(origin+'/kabar',wait_until='load')
        await asyncio.wait_for(state['initial_held'].wait(),8)
        await expect(page.get_by_label('Jumlah kabar per halaman')).to_have_value('20')
        await expect(page.locator('[data-kabar-belum]')).to_contain_text('—')
        assert not state['posts'] and not any('sebelum=' in u for u in state['reads'])
        await page.evaluate("window._auditLaci=document.querySelector('#laci');window._auditBar=document.querySelector('.bar')")
        state['hold_initial']=False;state['initial_release'].set()
        await expect(page.locator('[data-kabar-id]')).to_have_count(20)
        await expect(page.locator('.kb-caption')).to_contain_text('status pekerjaan saat ini')
        assert not any('sebelum=' in u for u in state['reads'])
        if width<700:
            state['fail_older']=True
            await page.locator('[data-kb-load]').scroll_into_view_if_needed()
            await expect(page.locator('[data-kb-load-status]')).to_contain_text('belum dapat dibaca')
            await expect(page.locator('[data-kabar-id]')).to_have_count(20)
            await page.get_by_role('button',name='Coba lagi',exact=True).click()
            await expect(page.locator('[data-kabar-id]')).to_have_count(40)
            ids=await page.locator('[data-kabar-id]').evaluate_all('(xs)=>xs.map(x=>Number(x.dataset.kabarId))')
            assert ids==sorted(ids,reverse=True) and len(set(ids))==40
            assert await page.locator('h2.kb-day').count()==1
        else:
            await page.locator('[data-kb-older]').click()
            await expect(page.locator('[data-kabar-id]')).to_have_count(20)
            await page.wait_for_url(lambda u:'sebelum=' in u)
            await page.locator('[data-kb-latest]').click()
            await page.wait_for_url(lambda u:'sebelum=' not in u)
            await expect(page.locator('[data-kabar-id]')).to_have_count(20)
        await page.get_by_label('Jumlah kabar per halaman').select_option('50')
        await page.wait_for_url(lambda u:'batas=50' in u and 'sebelum=' not in u)
        await expect(page.locator('[data-kabar-id]')).to_have_count(50)
        assert await page.evaluate("document.querySelector('#laci')===window._auditLaci&&document.querySelector('.bar')===window._auditBar")
        # Respons halaman lama tidak boleh masuk setelah filter/ukuran berubah.
        if width<700:
            state['hold_older']=True
            await page.locator('[data-kb-load]').scroll_into_view_if_needed()
            await asyncio.wait_for(state['held'].wait(),6)
            await page.get_by_label('Jumlah kabar per halaman').select_option('10')
            await page.wait_for_url(lambda u:'batas=10' in u)
            state['hold_older']=False;state['release'].set()
            await expect(page.locator('[data-kabar-id]')).to_have_count(10)
        # GET filter tidak pernah menulis status baca.
        assert not state['posts']
        await page.reload(wait_until='load')
        await expect(page.locator('[data-kabar-id]')).to_have_count(10 if width<700 else 50)
        await page.locator('.kb-pagination').scroll_into_view_if_needed()
        if width<700:
            # Kembali ke awal sebelum potret agar scroll potret bukan permintaan lain.
            await page.locator('.kontrol-halaman').scroll_into_view_if_needed()
        assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
        await page.screenshot(path=str(Path(os.environ['PHASE_OUT'])/f'kabar-{width}.png'))
        await page.evaluate('async()=>{await navigator.serviceWorker.ready;}')
        (Path(os.environ['PHASE_OUT'])/f'browser-{width}.json').write_text(json.dumps(dict(status='PASS',width=width,engine=os.environ['OWNER_BROWSER'],reads=state['reads'],business_posts=0),indent=2)+'\n')


@pytest.mark.parametrize('width',[390,1440])
async def test_buka_kabar_transfer_membuka_detail_kanonis_tanpa_menulis_transfer(pg,lokasi,width):
    from sqlalchemy import select,func
    from app.models import TransferBarang,PermintaanTransferBarang,Notification
    w=lokasi;rid=await minta(pg,w,'barang',w['source'],5)
    async with pg() as db:
        nid=await db.scalar(select(Notification.id).where(Notification.table_name=='permintaan_transfer_barang',Notification.record_id==rid))
    state=kondisi()
    async with browser_app(pg,w['user'],width,state) as (page,origin):
        await page.goto(origin+'/kabar',wait_until='load')
        await page.locator(f'[data-kabar-id="{nid}"]').get_by_role('button',name='Buka catatan',exact=False).click()
        await page.wait_for_url(lambda u:'/transfer-bertahap?' in u and 'permintaan=-'+str(rid) in u)
        await expect(page.locator('#pk-detail')).to_be_visible()
        await expect(page.locator('#pk-detail-judul')).to_contain_text('PTR-')
        assert state['posts']==[f'/kabar/{nid}/buka']
    async with pg() as db:
        assert (await db.get(PermintaanTransferBarang,rid)).status=='diminta'
        assert await db.scalar(select(func.count()).select_from(TransferBarang))==0


async def test_kunjungan_kabar_berulang_melepas_listener_dan_fetch_lama(pg,orang):
    for i in range(55):await _tulis(pg,tipe='uji_lifecycle',pesan=f'LIFECYCLE-{i}',untuk='admin')
    state=kondisi()
    async with browser_app(pg,orang['admin'],390,state) as (page,origin):
        # Ukur sumber daya browser yang benar-benar terpasang. Tanpa GC
        # paksa atau membaca nama fungsi implementasi.
        await page.add_init_script("""(()=>{
          const add=document.addEventListener.bind(document),remove=document.removeEventListener.bind(document);
          const listeners=new Set();window._auditScroll=listeners;
          document.addEventListener=function(type,fn,opts){if(type==='scroll')listeners.add(fn);return add(type,fn,opts);};
          document.removeEventListener=function(type,fn,opts){if(type==='scroll')listeners.delete(fn);return remove(type,fn,opts);};
        })();""")
        await page.goto(origin+'/kabar',wait_until='load')
        await expect(page.locator('[data-kabar-id]')).to_have_count(20)
        await page.wait_for_function('window._auditScroll.size===1')
        await page.evaluate('window._auditLifecycleDocument=document.documentElement')
        for size in [10,50,20]:
            await page.get_by_label('Jumlah kabar per halaman').select_option(str(size))
            await page.wait_for_url(lambda u:f'batas={size}' in u)
            await expect(page.locator('[data-kabar-id]')).to_have_count(size)
            await page.wait_for_function('window._auditScroll.size===1')
        # Keluar pada saat kelompok berikutnya masih ditahan juga harus
        # melepas pendengar tanpa membutuhkan scroll lagi pada halaman lama.
        state['hold_older']=True
        await page.locator('[data-kb-load]').scroll_into_view_if_needed()
        await asyncio.wait_for(state['held'].wait(),6)
        await page.get_by_role('button',name='Buka menu',exact=True).click()
        await page.locator('#laci a[href="/"]').first.click()
        await page.wait_for_url(origin+'/')
        await page.wait_for_function('window._auditScroll.size===0')
        state['hold_older']=False;state['release'].set()
        await page.locator('header.bar a[href="/kabar"]').click()
        await page.wait_for_url(origin+'/kabar')
        await expect(page.locator('[data-kabar-id]')).to_have_count(20)
        await page.wait_for_function('window._auditScroll.size===1')
        assert await page.evaluate('document.documentElement===window._auditLifecycleDocument')
        assert not state['posts']
