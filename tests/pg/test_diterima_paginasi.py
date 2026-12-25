"""Pagination tab Diterima: SQL bounded, native filters and browser reads only."""
import asyncio,json,os,socket
from contextlib import asynccontextmanager
from pathlib import Path
import pytest
from sqlalchemy import select,text,event
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright,expect
from starlette.requests import Request
from starlette.responses import Response
import uvicorn
from app.main import app
from app.services import barang_masuk_daftar as svc
from tests.pg.test_barang_masuk_pencarian import seed,lengkap,stok_lengkap,sosoh_jasa
from tests.pg.test_tiket_antrean_produksi import _klien
pytestmark=pytest.mark.asyncio

@asynccontextmanager
async def browser_app(pg,client,width,state):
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
            if r.url.path in ('/barang-masuk','/api/halaman-bertahap/barang-masuk'):
                state['reads'].append(r.url.path+'?'+r.url.query)
                if r.url.path=='/barang-masuk' and r.query_params.get('cari')=='TB-ZERO-UJI':
                    if state.get('hold_replace'):
                        state['replace_seen'].set();await state['replace_release'].wait()
                    if state.get('fail_replace'):
                        state['fail_replace']=False
                        return await Response(status_code=503)(scope,receive,send)
                if int(r.query_params.get('halaman','1') or 1)>1 and state.get('fail_older'):
                    state['fail_older']=False
                    return await Response(status_code=503)(scope,receive,send)
                if int(r.query_params.get('halaman','1') or 1)>1 and state.get('hold_older'):
                    state['held'].set();await state['release'].wait()
                if r.url.path=='/api/halaman-bertahap/barang-masuk' and state.get('hold_initial'):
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
        async with async_playwright() as pw:
            browser=await getattr(pw,os.environ['OWNER_BROWSER']).launch(proxy={'server':origin})
            ctx=await browser.new_context(viewport=dict(width=width,height=850),is_mobile=width<700,has_touch=width<700,service_workers='block' if state.get('block_sw') else 'allow')
            await ctx.add_cookies([dict(name=x.name,value=x.value,url=origin) for x in client.cookies.jar])
            page=await ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            try:
                yield page,origin
                # Galat selama pemakaian tetap wajib nol. Menutup konteks
                # membatalkan SSE WebKit; jangan menilai teardown sebagai
                # kegagalan layar, sama dengan harness HTTP native repo.
                assert not errors,errors
            finally:
                for name in ('release','initial_release','replace_release','position_release'):
                    if name in state:state[name].set()
                await ctx.close();await browser.close()
    finally:
        worker.should_exit=True;await asyncio.wait_for(task,12);sock.close()


def kondisi(**kw):
    return dict(reads=[],posts=[],held=asyncio.Event(),release=asyncio.Event(),initial_held=asyncio.Event(),initial_release=asyncio.Event(),**kw)


@pytest.mark.parametrize('size',[10,20,50,100])
async def test_limit_native_filter_urutan_batas_dan_total(pg,lengkap,size):
    ids=await seed(pg,105)
    statements=[]
    def capture(conn,cursor,statement,params,context,many):
        if 'SELECT * FROM dasar WHERE' in statement:statements.append(dict(context.compiled_parameters[0]))
    engine=pg.kw['bind'].sync_engine;event.listen(engine,'before_cursor_execute',capture)
    try:
        async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as c:
            found=[];url=f'/barang-masuk?status=diterima&cari=TB-CARI&batas={size}'
            while url:
                r=await c.get(url,headers={'X-Barang-Masuk-Cari':'1'});assert r.status_code==200
                dom=BeautifulSoup(r.text,'html.parser');root=dom.select_one('[data-bm-page]');rows=root.select('[data-bm-ticket]')
                assert len(rows)<=size and root['data-bm-total']=='105' and root['data-bm-size']==str(size)
                found.extend(int(x['data-bm-ticket']) for x in rows)
                link=root.select_one('[data-bm-next]');url=link['href'] if link else None
            assert found==sorted(ids,reverse=True) and len(set(found))==105
            assert all(p['limit']==size for p in statements)
            assert [p['offset'] for p in statements]==list(range(0,105,size))
            for bad in ['-1','0','25','1000000','bad']:
                r=await c.get('/barang-masuk?status=diterima&cari=TB-CARI&batas='+bad,headers={'X-Barang-Masuk-Cari':'1'})
                assert r.status_code==200 and len(BeautifulSoup(r.text,'html.parser').select('[data-bm-ticket]'))==20
            r=await c.get('/barang-masuk?status=diterima&cari=tidak-ada&batas='+str(size),headers={'X-Barang-Masuk-Cari':'1'})
            dom=BeautifulSoup(r.text,'html.parser');assert dom.select_one('[data-bm-range]').get_text(strip=True)=='0 penerimaan'
            assert len(dom.select('[data-bm-size-form] option'))==4 and not dom.select('[data-bm-next]')
        async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as c:
            r=await c.get('/barang-masuk?status=diterima&cari=TB-CARI&batas='+str(size))
            assert not BeautifulSoup(r.text,'html.parser').select('[data-bm-ticket]')
            assert (await c.get('/barang-masuk/'+str(ids[0]))).status_code==403
    finally:event.remove(engine,'before_cursor_execute',capture)


@pytest.mark.parametrize('width',[320,390,1440])
async def test_diterima_browser_kerangka_pagination_retry_stale_back(pg,lengkap,width):
    await seed(pg,65);state=kondisi(hold_initial=True)
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as client:
      async with browser_app(pg,client,width,state) as (page,origin):
        url=origin+'/barang-masuk?status=diterima&cari=TB-CARI'
        await page.goto(url,wait_until='load');await asyncio.wait_for(state['initial_held'].wait(),8)
        await expect(page.get_by_label('Jumlah tiket per halaman',exact=True)).to_have_value('20')
        await expect(page.locator('[data-bm-range]')).to_contain_text('belum tersedia')
        assert not any('halaman=2' in x for x in state['reads'])
        await page.evaluate('window._before=document.querySelector(".bar");window._side=document.querySelector("#laci")')
        state['hold_initial']=False;state['initial_release'].set()
        await expect(page.locator('[data-bm-ticket]')).to_have_count(20)
        await expect(page.locator('[data-bm-size-unit]')).to_have_text('per muat' if width<700 else 'per halaman')
        if width<700:
            state['fail_older']=True
            await page.locator('[data-bm-more]').scroll_into_view_if_needed()
            await expect(page.locator('[data-bm-more-status]')).to_contain_text('belum dapat dibaca')
            await page.get_by_role('button',name='Coba lagi',exact=True).click()
            await expect(page.locator('[data-bm-ticket]')).to_have_count(40)
            ids=await page.locator('[data-bm-ticket]').evaluate_all('(xs)=>xs.map(x=>Number(x.dataset.bmTicket))')
            assert ids==sorted(set(ids),reverse=True)
            state['hold_older']=True
            await page.locator('[data-bm-more]').scroll_into_view_if_needed()
            await asyncio.wait_for(state['held'].wait(),6)
        else:
            await page.locator('[data-bm-next]').click()
            await page.wait_for_url(lambda u:'halaman=2' in u)
            await expect(page.locator('[data-bm-range]')).to_contain_text('21–40')
        await page.get_by_label('Jumlah tiket per halaman',exact=True).select_option('50')
        await page.wait_for_url(lambda u:'batas=50' in u and 'halaman=' not in u)
        state['hold_older']=False;state['release'].set()
        await expect(page.locator('[data-bm-ticket]')).to_have_count(50)
        assert await page.evaluate('document.querySelector(".bar")===window._before&&document.querySelector("#laci")===window._side')
        await page.reload(wait_until='load');await expect(page.locator('[data-bm-ticket]')).to_have_count(50)
        assert not state['posts']
        assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
        await page.locator('[data-bm-pagination]').scroll_into_view_if_needed()
        if width<700:
            await expect(page.locator('[data-bm-ticket]')).to_have_count(65)
            await expect(page.locator('[data-bm-more-status]')).to_contain_text('Semua hasil')
            await page.locator('[data-bm-pagination]').scroll_into_view_if_needed()
        await page.screenshot(path=str(Path(os.environ['PHASE_OUT'])/f'diterima-{width}.png'))
        await page.evaluate('async()=>{await navigator.serviceWorker.ready;}')




async def test_kembali_dari_kelompok_tambahan_dan_resize_ke_desktop(pg,lengkap):
    await seed(pg,65);state=kondisi(block_sw=True)
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as client:
      async with browser_app(pg,client,390,state) as (page,origin):
        await page.goto(origin+'/barang-masuk?status=diterima&cari=TB-CARI&batas=20',wait_until='load')
        await expect(page.locator('[data-bm-ticket]')).to_have_count(20)
        await page.locator('[data-bm-more]').scroll_into_view_if_needed()
        await expect(page.locator('[data-bm-ticket]')).to_have_count(40)
        row=page.locator('[data-bm-ticket]').nth(25);tid=await row.get_attribute('data-bm-ticket')
        await row.click();await page.wait_for_url(lambda u:'/barang-masuk/'+tid+'?' in u)
        position_seen,position_release=asyncio.Event(),asyncio.Event();state['position_release']=position_release
        async def late_position(route):
            # Sajikan byte aset kandidat exact setelah gate; route.fetch
            # memakai proxy launch dan bukan jalur HTTP browser localhost.
            body=(Path(__file__).resolve().parents[2]/'app/web/static/penerimaan-posisi.js').read_bytes()
            position_seen.set();await asyncio.wait_for(position_release.wait(),12)
            await route.fulfill(status=200,content_type='application/javascript',body=body)
        await page.evaluate("document.addEventListener('load',e=>{if(e.target.tagName==='SCRIPT'&&e.target.src.includes('/penerimaan-posisi.js'))window._latePositionLoaded=true;},true)")
        await page.route('**/static/penerimaan-posisi.js*',late_position)
        await page.locator('a.bar__balik').click()
        await asyncio.wait_for(position_seen.wait(),8)
        await expect(page.locator('[data-bm-ticket="'+tid+'"]')).to_be_in_viewport()
        position_release.set()
        await page.wait_for_function('window._latePositionLoaded===true')
        await page.wait_for_url(lambda u:'posisi_tiket='+tid in u and 'halaman=2' in u)
        await expect(page.locator('[data-bm-ticket="'+tid+'"]')).to_be_in_viewport()
        await page.set_viewport_size(dict(width=1440,height=850))
        await expect(page.locator('[data-bm-ticket]')).to_have_count(20)
        await expect(page.locator('[data-bm-prev]')).to_be_visible()
        assert not state['posts']


async def test_mode_desktop_ke_hp_dan_kembali_tanpa_reload(pg,lengkap):
    await seed(pg,65);state=kondisi()
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as client:
      async with browser_app(pg,client,1440,state) as (page,origin):
        await page.goto(origin+'/barang-masuk?status=diterima&cari=TB-CARI',wait_until='load')
        await expect(page.locator('[data-bm-ticket]')).to_have_count(20)
        await page.evaluate('window._sameDocument=document.documentElement')
        for width in [390,1440,390]:
            await page.set_viewport_size(dict(width=width,height=850))
            await expect(page.locator('[data-bm-size-unit]')).to_have_text('per muat' if width<700 else 'per halaman')
            if width<700:
                await page.locator('[data-bm-search]').scroll_into_view_if_needed()
                await page.locator('[data-bm-more]').scroll_into_view_if_needed()
                await expect(page.locator('[data-bm-ticket]')).to_have_count(40)
            else:await expect(page.locator('[data-bm-ticket]')).to_have_count(20)
        assert await page.evaluate('document.documentElement===window._sameDocument')
        assert not state['posts']


async def test_footer_lama_tidak_membatalkan_filter_aktif_saat_loading_gagal(pg,lengkap):
    await seed(pg,45)
    state=kondisi(hold_replace=True,fail_replace=True,replace_seen=asyncio.Event(),replace_release=asyncio.Event())
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as client:
      async with browser_app(pg,client,1440,state) as (page,origin):
        await page.goto(origin+'/barang-masuk?status=diterima&cari=TB-CARI',wait_until='load')
        await expect(page.locator('[data-bm-ticket]')).to_have_count(20)
        await page.get_by_role('searchbox',name='Cari nama, kode atau plat').fill('TB-ZERO-UJI')
        await page.get_by_role('searchbox',name='Cari nama, kode atau plat').press('Enter')
        await asyncio.wait_for(state['replace_seen'].wait(),8)
        await expect(page.get_by_label('Jumlah tiket per halaman',exact=True)).to_be_disabled()
        await expect(page.locator('[data-bm-next]')).to_have_attribute('aria-disabled','true')
        await page.locator('[data-bm-next]').dispatch_event('click')
        assert 'cari=TB-ZERO-UJI' in page.url
        state['hold_replace']=False;state['replace_release'].set()
        await expect(page.locator('[data-bm-error]')).to_be_visible()
        await expect(page.get_by_label('Jumlah tiket per halaman',exact=True)).to_be_disabled()
        await page.locator('[data-bm-retry]').click()
        await expect(page.locator('[data-bm-range]')).to_have_text('0 penerimaan')
        await expect(page.get_by_label('Jumlah tiket per halaman',exact=True)).to_be_enabled()
        assert 'cari=TB-ZERO-UJI' in page.url and not state['posts']
