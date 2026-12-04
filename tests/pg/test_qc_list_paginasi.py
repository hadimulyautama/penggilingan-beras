"""QC beras: one process per bounded page; original sample history remains whole."""
import asyncio,json,os,socket
from pathlib import Path
from contextlib import asynccontextmanager
import pytest
from sqlalchemy import select,text,event,func
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright,expect
from starlette.requests import Request
from starlette.responses import Response
import uvicorn
from app.main import app
from app.database import now_local
from app.models import PolishingProcess,SampelQcSosoh,User,ActivityLog
from tests.pg.test_diterima_paginasi import lengkap,stok_lengkap,sosoh_jasa
from tests.pg.test_tiket_antrean_produksi import _klien
pytestmark=pytest.mark.asyncio
PATH='/riwayat-qc/beras-hasil-sosoh'

async def seed(pg,d,n=65):
    async with pg() as db:
        uid=await db.scalar(select(User.id).order_by(User.id));stamp=now_local();ids=[]
        for i in range(n):
            proc=PolishingProcess(kode_proses=f'QC-PAG-{i:04}',waktu_mulai=stamp,status='proses',created_by=uid)
            db.add(proc);await db.flush();ids.append(proc.id)
            for j in range(2 if i%5==0 else 1):
                db.add(SampelQcSosoh(polishing_process_id=proc.id,jenis='medium',waktu_sampel=stamp,dicatat_pada=stamp,pengambil_id=uid))
        await db.commit();return list(reversed(ids))

async def test_baseline_fixed_200(pg,lengkap):
    ids=await seed(pg,lengkap,205)
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as c:
        r=await c.get(PATH,headers={'X-Pindah':'1'});assert r.status_code==200
        dom=BeautifulSoup(r.text,'html.parser');links=dom.select('section.riwayat-detail__card h2 a[href^="'+PATH+'/"]')
        assert len(links)==200 and not dom.select('[data-dl-size-form]')
        (Path(os.environ['PHASE_OUT'])/'baseline.json').write_text(json.dumps({'seed_processes':205,'returned_processes':len(links),'fixed_limit':200,'server_size_control':False,'http_status':r.status_code}))

@pytest.mark.parametrize('size',[10,20,50,100])
async def test_native_sizes_total_order_filter_scope_and_limit(pg,lengkap,size):
    n=205 if size==100 else 105
    ids=await seed(pg,lengkap,n);seen=[]
    def capture(conn,cursor,statement,params,ctx,many):
        if 'GROUP BY polishing_process.id' in statement and 'LIMIT' in statement and 'max(sampel_qc_sosoh.waktu_sampel)' in statement:
            seen.append(dict(ctx.compiled_parameters[0]))
    engine=pg.kw['bind'].sync_engine;event.listen(engine,'before_cursor_execute',capture)
    try:
      async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as c:
        found=[];url=PATH+f'?batas={size}&cari=QC-PAG'
        while url:
            r=await c.get(url,headers={'X-Pindah':'1'});assert r.status_code==200
            dom=BeautifulSoup(r.text,'html.parser');root=dom.select_one('[data-daftar-page]');rows=root.select('[data-dl-row]')
            assert root['data-dl-total']==str(n) and root['data-dl-size']==str(size) and len(rows)<=size
            guide=root.select_one('#rqd-panduan .pd-panduan__isi').get_text(' ',strip=True)
            assert '10, 20, 50, atau 100' in guide and '200 batch' not in guide
            found.extend(int(x['data-dl-row']) for x in rows)
            nxt=root.select_one('[data-dl-next]');url=nxt['href'] if nxt else None
        assert found==ids and len(set(found))==n
        assert seen and all(size in p.values() for p in seen)
        for bad in ['-1','0','25','bad','999999']:
            r=await c.get(PATH+'?batas='+bad+'&cari=QC-PAG',headers={'X-Pindah':'1'})
            dom=BeautifulSoup(r.text,'html.parser');assert len(dom.select('[data-dl-row]'))==20
        for query,expected in [('QC-PAG-0000',1),('not-found',0),('%',0),('_',0)]:
            r=await c.get(PATH,params=dict(cari=query,batas=size),headers={'X-Pindah':'1'})
            dom=BeautifulSoup(r.text,'html.parser');assert len(dom.select('[data-dl-row]'))==expected
            assert dom.select_one('[data-daftar-page]')['data-dl-total']==str(expected)
        # Detail retains all samples; size applies to processes, never rounds.
        r=await c.get(PATH+'/QC-PAG-0000?daftar_batas=10&daftar_halaman=2&daftar_cari=QC-PAG',headers={'X-Pindah':'1'})
        assert r.status_code==200
        dom=BeautifulSoup(r.text,'html.parser');assert '2 sampel' in dom.select_one('.rhs-header').get_text()
        href=dom.select_one('.rhs-back')['href'];assert 'batas=10' in href and 'halaman=2' in href and 'posisi_qc=' in href
      async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as c:
        assert (await c.get(PATH+'?batas=100')).status_code==403
    finally:event.remove(engine,'before_cursor_execute',capture)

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
            if r.url.path in ('/riwayat-qc/beras-hasil-sosoh','/api/halaman-bertahap/qc-beras-hasil-sosoh'):
                state['reads'].append(r.url.path+'?'+r.url.query)
                if r.url.path=='/riwayat-qc/beras-hasil-sosoh' and r.query_params.get('cari')=='TB-ZERO-UJI':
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
                if r.url.path=='/api/halaman-bertahap/qc-beras-hasil-sosoh' and state.get('hold_initial'):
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



@pytest.mark.parametrize('width',[320,390,1440])
async def test_browser_paging_filter_retry_stale_back(pg,lengkap,width):
    await seed(pg,lengkap,65);state=kondisi(hold_initial=True)
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as client:
      async with browser_app(pg,client,width,state) as (page,origin):
        await page.goto(origin+PATH,wait_until='load');await asyncio.wait_for(state['initial_held'].wait(),8)
        assert not any('halaman=2' in x for x in state['reads'])
        await expect(page.get_by_label('Jumlah proses per halaman',exact=True)).to_have_value('20')
        await expect(page.get_by_label('Jumlah proses per halaman',exact=True)).to_be_disabled()
        await page.evaluate('window._initialSize=document.querySelector("[data-dl-size-form] select");window._initialSearch=document.querySelector("[data-dl-filter] input[name=cari]")')
        state['hold_initial']=False;state['initial_release'].set()
        await expect(page.locator('[data-dl-row]')).to_have_count(20)
        assert await page.evaluate('document.querySelector("[data-dl-size-form] select")===window._initialSize&&document.querySelector("[data-dl-filter] input[name=cari]")===window._initialSearch')
        await page.evaluate('window._side=document.querySelector("#laci");window._header=document.querySelector(".bar")')
        if width<700:
            state['fail_older']=True
            await page.locator('[data-dl-more]').scroll_into_view_if_needed()
            await expect(page.locator('[data-dl-more-state]')).to_contain_text('belum dapat dibaca')
            await page.locator('[data-dl-more-button]').click()
            await expect(page.locator('[data-dl-row]')).to_have_count(40)
            ids=await page.locator('[data-dl-row]').evaluate_all('(xs)=>xs.map(x=>Number(x.dataset.dlRow))')
            assert ids==sorted(set(ids),reverse=True)
            state['hold_older']=True
            await page.locator('[data-dl-more]').scroll_into_view_if_needed();await asyncio.wait_for(state['held'].wait(),8)
        else:
            await page.locator('[data-dl-next]').click();await page.wait_for_url(lambda u:'halaman=2' in u)
            await expect(page.locator('[data-dl-range]')).to_contain_text('21–40')
        await page.get_by_label('Jumlah proses per halaman',exact=True).focus()
        await page.get_by_label('Jumlah proses per halaman',exact=True).select_option('50')
        await page.wait_for_url(lambda u:'batas=50' in u and 'halaman=' not in u)
        state['hold_older']=False;state['release'].set()
        await expect(page.locator('[data-dl-row]')).to_have_count(50)
        await expect(page.get_by_label('Jumlah proses per halaman',exact=True)).to_be_focused()
        assert await page.evaluate('document.querySelector("#laci")===window._side&&document.querySelector(".bar")===window._header')
        await page.get_by_role('searchbox',name='Cari kode proses').fill('QC-PAG-0000')
        await page.get_by_role('searchbox',name='Cari kode proses').press('Enter')
        await expect(page.locator('[data-dl-row]')).to_have_count(1)
        await page.reload(wait_until='load');await expect(page.locator('[data-dl-row]')).to_have_count(1)
        await page.locator('[data-dl-footer]').scroll_into_view_if_needed()
        assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
        await page.screenshot(path=str(Path(os.environ['PHASE_OUT'])/f'qc-list-filled-{width}.png'))
        await page.get_by_role('searchbox',name='Cari kode proses').fill('not-found')
        await page.get_by_role('searchbox',name='Cari kode proses').press('Enter')
        await expect(page.locator('[data-dl-range]')).to_have_text('0 proses')
        assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
        assert not state['posts']
        await page.screenshot(path=str(Path(os.environ['PHASE_OUT'])/f'qc-list-{width}.png'))
        await page.evaluate('async()=>{await navigator.serviceWorker.ready;}')

async def test_return_from_appended_group(pg,lengkap):
    await seed(pg,lengkap,65);state=kondisi()
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as client:
      async with browser_app(pg,client,390,state) as (page,origin):
        await page.goto(origin+PATH+'?batas=20',wait_until='load');await expect(page.locator('[data-dl-row]')).to_have_count(20)
        await page.locator('[data-dl-more]').scroll_into_view_if_needed();await expect(page.locator('[data-dl-row]')).to_have_count(40)
        row=page.locator('[data-dl-row]').nth(25);pid=await row.get_attribute('data-dl-row')
        await row.locator('h2 a').click();await page.wait_for_url(lambda u:'/QC-PAG-' in u)
        await page.locator('a.rhs-back').click();await page.wait_for_url(lambda u:'posisi_qc='+pid in u)
        await expect(page.locator('[data-dl-row="'+pid+'"]')).to_be_in_viewport()
        await page.set_viewport_size(dict(width=1440,height=850));await expect(page.locator('[data-dl-row]')).to_have_count(20)
        assert 'halaman=2' in page.url and not state['posts']

async def test_failed_replace_retry_preserves_filter_and_controls(pg,lengkap):
    await seed(pg,lengkap,45)
    state=kondisi(hold_replace=True,fail_replace=True,replace_seen=asyncio.Event(),replace_release=asyncio.Event())
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as client:
      async with browser_app(pg,client,390,state) as (page,origin):
        await page.goto(origin+PATH+'?batas=20',wait_until='load');await expect(page.locator('[data-dl-row]')).to_have_count(20)
        await page.evaluate('window._filter=document.querySelector("[data-dl-filter]");window._size=document.querySelector("[data-dl-size-form] select")')
        await page.get_by_role('searchbox',name='Cari kode proses').fill('TB-ZERO-UJI')
        await page.get_by_role('searchbox',name='Cari kode proses').press('Enter')
        await asyncio.wait_for(state['replace_seen'].wait(),8)
        await expect(page.get_by_label('Jumlah proses per halaman',exact=True)).to_be_disabled()
        await expect(page.locator('[data-dl-range]')).to_contain_text('belum tersedia')
        state['hold_replace']=False;state['replace_release'].set()
        await expect(page.locator('[data-dl-retry]')).to_be_visible()
        assert 'cari=TB-ZERO-UJI' in page.url
        await page.locator('[data-dl-retry]').click();await expect(page.locator('[data-dl-range]')).to_have_text('0 proses')
        assert await page.evaluate('document.querySelector("[data-dl-filter]")===window._filter&&document.querySelector("[data-dl-size-form] select")===window._size')
        await page.go_back();await expect(page.locator('[data-dl-row]')).to_have_count(20)
        await page.go_forward();await expect(page.locator('[data-dl-range]')).to_have_text('0 proses')
        assert not state['posts']

async def test_native_read_does_not_change_process_samples_or_audit(pg,lengkap):
    await seed(pg,lengkap,21)
    async def snapshot():
      async with pg() as db:
        return (list((await db.execute(select(PolishingProcess.id,PolishingProcess.status,PolishingProcess.waktu_mulai,PolishingProcess.waktu_selesai).order_by(PolishingProcess.id))).all()),
          list((await db.execute(select(SampelQcSosoh.id,SampelQcSosoh.polishing_process_id,SampelQcSosoh.waktu_sampel,SampelQcSosoh.hasil_pada,SampelQcSosoh.dibatalkan_pada).order_by(SampelQcSosoh.id))).all()),await db.scalar(select(func.count()).select_from(ActivityLog)))
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as c:
      before=await snapshot()
      for query in ['?batas=10','?batas=20&halaman=2','?batas=100&halaman=999','?batas=50&cari=QC-PAG-0000','?cari=none']:
        r=await c.get(PATH+query,headers={'X-Pindah':'1'});assert r.status_code==200
      assert await snapshot()==before

async def test_count_and_rows_share_snapshot_with_concurrent_commit(pg,lengkap,monkeypatch):
    from sqlalchemy.ext.asyncio import AsyncSession
    ids=await seed(pg,lengkap,21)
    async with pg() as db:uid=await db.scalar(select(User.id).order_by(User.id))
    original=AsyncSession.scalar;inserted=[]
    async def intercept(db,statement,*a,**kw):
        result=await original(db,statement,*a,**kw)
        sql=str(statement)
        if not inserted and 'count(*)' in sql and 'sampel_qc_sosoh' in sql and 'GROUP BY' in sql:
            stamp=now_local()
            async with pg() as other:
                p=PolishingProcess(kode_proses='QC-PAG-NEW-COMMIT',waktu_mulai=stamp,status='proses',created_by=uid)
                other.add(p);await other.flush()
                other.add(SampelQcSosoh(polishing_process_id=p.id,jenis='medium',waktu_sampel=stamp,dicatat_pada=stamp,pengambil_id=uid))
                await other.commit();inserted.append(p.id)
        return result
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as c:
        monkeypatch.setattr(AsyncSession,'scalar',intercept)
        r=await c.get(PATH+'?batas=20&cari=QC-PAG',headers={'X-Pindah':'1'})
        assert r.status_code==200 and len(inserted)==1
        dom=BeautifulSoup(r.text,'html.parser');assert dom.select_one('[data-daftar-page]')['data-dl-total']=='21'
        assert [int(x['data-dl-row']) for x in dom.select('[data-dl-row]')]==ids[:20]
        r=await c.get(PATH+'?batas=20&cari=QC-PAG',headers={'X-Pindah':'1'})
        dom=BeautifulSoup(r.text,'html.parser');assert dom.select_one('[data-daftar-page]')['data-dl-total']=='22'
        assert int(dom.select_one('[data-dl-row]')['data-dl-row'])==inserted[0]
    async with pg() as db:
        assert await db.scalar(text('SHOW transaction_isolation'))=='read committed'

async def test_search_draft_typed_during_read_is_not_overwritten(pg,lengkap):
    await seed(pg,lengkap,45)
    state=kondisi(hold_replace=True,replace_seen=asyncio.Event(),replace_release=asyncio.Event())
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as client:
      async with browser_app(pg,client,390,state) as (page,origin):
        await page.goto(origin+PATH+'?batas=20',wait_until='load');await expect(page.locator('[data-dl-row]')).to_have_count(20)
        field=page.get_by_role('searchbox',name='Cari kode proses')
        await field.fill('TB-ZERO-UJI');await field.press('Enter');await asyncio.wait_for(state['replace_seen'].wait(),8)
        await field.fill('QC-PAG-0000')
        state['hold_replace']=False;state['replace_release'].set()
        await expect(page.locator('[data-dl-range]')).to_have_text('0 proses')
        await expect(field).to_have_value('QC-PAG-0000')
        await expect(page.locator('[data-dl-state]')).to_contain_text('belum diterapkan')
        await field.press('Enter');await expect(page.locator('[data-dl-row]')).to_have_count(1)
        await expect(field).to_have_value('QC-PAG-0000')
        assert not state['posts']
