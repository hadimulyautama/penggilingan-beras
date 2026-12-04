"""QC gabah kering: batch utuh, tanpa lamur, paging dan navigasi native."""
import asyncio,json,os
from pathlib import Path
from datetime import timedelta
import pytest
from sqlalchemy import select,text,func
from bs4 import BeautifulSoup
from playwright.async_api import expect
from app.database import now_local
from app.models import User,Supplier,PurchaseBatch,PurchaseBatchQc,PurchaseBatchQcSample
from tests.pg.test_diterima_paginasi import lengkap,stok_lengkap,sosoh_jasa
from tests.pg.test_tiket_antrean_produksi import _klien
pytestmark=pytest.mark.asyncio
PATH='/riwayat-qc/gabah-kering'

async def seed(pg,d,n=65,rounds=5):
    async with pg() as db:
        uid=await db.scalar(select(User.id).order_by(User.id));sid=await db.scalar(select(Supplier.id).order_by(Supplier.id));stamp=now_local();ids=[]
        if sid is None:
            supplier=Supplier(nama_supplier='(UJI) Kelompok QC GABAH');db.add(supplier);await db.flush();sid=supplier.id
        for i in range(n):
            batch=PurchaseBatch(kode_batch=f'GK-PAG-{i:04}',supplier_id=sid,berat_total_kg=10000,kondisi_gabah='kering',tanggal_pembelian=stamp.date(),waktu_pembelian=stamp,input_by=uid,status_batch='baru',warehouse_id=d['gudang']['g1'],kadar_air_awal_persen=14,sumber_berat='manual',no_polisi_truk='UJI PAG 123')
            db.add(batch);await db.flush();ids.append(batch.id)
            qc=PurchaseBatchQc(purchase_batch_id=batch.id,lamur=False,jumlah_sak_lamur=0,biji_hijau='sedikit',densiti='padat',input_by=uid)
            db.add(qc);await db.flush()
            for j in range(rounds):
                db.add(PurchaseBatchQcSample(purchase_batch_qc_id=qc.id,nomor_sampel=j+1,kadar_air_1=12+j,kadar_air_2=16-j,lamur=False,jumlah_sak_lamur=0,biji_hijau='sedikit',densiti='padat',input_by=uid,created_at=stamp,updated_at=stamp))
        await db.commit();return list(reversed(ids))

from contextlib import asynccontextmanager
import socket
import uvicorn
from playwright.async_api import async_playwright
from starlette.requests import Request
from starlette.responses import Response
from app.main import app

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
            if r.url.path in ('/riwayat-qc/gabah-kering','/api/halaman-bertahap/qc-gabah-kering'):
                state['reads'].append(r.url.path+'?'+r.url.query)
                if r.url.path=='/riwayat-qc/gabah-kering' and r.query_params.get('cari')=='TB-ZERO-UJI':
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
                if r.url.path=='/api/halaman-bertahap/qc-gabah-kering' and state.get('hold_initial'):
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
async def test_native_batch_limit_keeps_whole_rounds_and_context(pg,lengkap,size):
    n=205 if size==100 else 105;ids=await seed(pg,lengkap,n)
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as c:
        found=[];url=PATH+f'?batas={size}&cari=GK-PAG&awal=2020-01-01&akhir=2030-01-01&gudang=g1'
        while url:
            response=await c.get(url,headers={'X-Pindah':'1'});assert response.status_code==200
            root=BeautifulSoup(response.text,'html.parser').select_one('[data-daftar-page]');rows=root.select('[data-dl-row]')
            assert root['data-dl-total']==str(n) and root['data-dl-size']==str(size) and len(rows)<=size
            found.extend(int(row['data-dl-row']) for row in rows)
            assert all(row['data-dl-units']=='5' and '14,00%' in row.get_text() and '10 pengukuran' in row.get_text() and 'Lamur' not in row.get_text() and 'sak' not in row.get_text() for row in rows)
            assert root.select_one('[data-dl-child-count]').get_text()==str(len(rows)*5)
            if rows:
                detail=await c.get(rows[0].select_one('a')['href'],headers={'X-Pindah':'1'})
                assert detail.status_code==200 and detail.text.count('class="qc-history-round"')==5
                d=BeautifulSoup(detail.text,'html.parser');back=d.select_one('a.riwayat-detail__back')['href']
                assert 'awal=2020-01-01' in back and 'akhir=2030-01-01' in back and 'gudang=g1' in back and 'posisi_qc=' in back
            link=root.select_one('[data-dl-next]');url=link['href'] if link else None
        assert found==ids and len(set(found))==n
        for bad in ['0','25','100000','bad']:
            r=await c.get(PATH+'?batas='+bad+'&cari=GK-PAG',headers={'X-Pindah':'1'});assert len(BeautifulSoup(r.text,'html.parser').select('[data-dl-row]'))==20
        for q,nrows in [('GK-PAG-0000',1),('nothing',0),('%',0),('_',0)]:
            r=await c.get(PATH,params=dict(cari=q,batas=size),headers={'X-Pindah':'1'});root=BeautifulSoup(r.text,'html.parser').select_one('[data-daftar-page]')
            assert len(root.select('[data-dl-row]'))==nrows and root['data-dl-total']==str(nrows)
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as c:
        assert (await c.get(PATH+'?batas=100')).status_code==403

@pytest.mark.parametrize('width',[320,390,1440])
async def test_browser_paging_filter_retry_stale_back(pg,lengkap,width):
    await seed(pg,lengkap,65);state=kondisi(hold_initial=True)
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as client:
      async with browser_app(pg,client,width,state) as (page,origin):
        if width==1440:
            await page.goto(origin+'/riwayat-giling',wait_until='load')
            await page.evaluate('window._entryDocument=document.documentElement')
            await page.locator('[data-tab-riwayat=qc]').click()
            await page.get_by_role('link',name='Gabah kering',exact=True).click()
        else:await page.goto(origin+PATH,wait_until='load')
        await asyncio.wait_for(state['initial_held'].wait(),8)
        assert not any('halaman=2' in x for x in state['reads'])
        await expect(page.get_by_label('Jumlah batch per halaman',exact=True)).to_have_value('20')
        await expect(page.get_by_label('Jumlah batch per halaman',exact=True)).to_be_disabled()
        await page.evaluate('window._initialSize=document.querySelector("[data-dl-size-form] select");window._initialSearch=document.querySelector("[data-dl-filter] input[name=cari]")')
        state['hold_initial']=False;state['initial_release'].set()
        await expect(page.locator('[data-dl-row]')).to_have_count(20)
        await expect(page.locator('[data-dl-item-count]')).to_have_text('20')
        await expect(page.locator('[data-dl-child-count]')).to_have_text('100')
        if width==1440:assert await page.evaluate('document.documentElement===window._entryDocument')
        assert await page.evaluate('document.querySelector("[data-dl-size-form] select")===window._initialSize&&document.querySelector("[data-dl-filter] input[name=cari]")===window._initialSearch')
        await page.evaluate('window._side=document.querySelector("#laci");window._header=document.querySelector(".bar")')
        if width<700:
            state['fail_older']=True
            await page.locator('[data-dl-more]').scroll_into_view_if_needed()
            await expect(page.locator('[data-dl-more-state]')).to_contain_text('belum dapat dibaca')
            await page.locator('[data-dl-more-button]').click()
            await expect(page.locator('[data-dl-row]')).to_have_count(40)
            await expect(page.locator('[data-dl-item-count]')).to_have_text('40')
            await expect(page.locator('[data-dl-child-count]')).to_have_text('200')
            ids=await page.locator('[data-dl-row]').evaluate_all('(xs)=>xs.map(x=>Number(x.dataset.dlRow))')
            assert ids==sorted(set(ids),reverse=True)
            state['hold_older']=True
            await page.locator('[data-dl-more]').scroll_into_view_if_needed();await asyncio.wait_for(state['held'].wait(),8)
        else:
            await page.locator('[data-dl-next]').click();await page.wait_for_url(lambda u:'halaman=2' in u)
            await expect(page.locator('[data-dl-range]')).to_contain_text('21–40')
        await page.get_by_label('Jumlah batch per halaman',exact=True).focus()
        await page.get_by_label('Jumlah batch per halaman',exact=True).select_option('50')
        await page.wait_for_url(lambda u:'batas=50' in u and 'halaman=' not in u)
        state['hold_older']=False;state['release'].set()
        await expect(page.locator('[data-dl-row]')).to_have_count(50)
        await expect(page.get_by_label('Jumlah batch per halaman',exact=True)).to_be_focused()
        assert await page.evaluate('document.querySelector("#laci")===window._side&&document.querySelector(".bar")===window._header')
        await page.get_by_role('searchbox',name='Cari kode batch').fill('GK-PAG-0000')
        await page.get_by_role('searchbox',name='Cari kode batch').press('Enter')
        await expect(page.locator('[data-dl-row]')).to_have_count(1)
        await page.reload(wait_until='load');await expect(page.locator('[data-dl-row]')).to_have_count(1)
        await page.locator('[data-dl-footer]').scroll_into_view_if_needed()
        assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
        await page.screenshot(path=str(Path(os.environ['PHASE_OUT'])/f'qc-gabah-kering-list-filled-{width}.png'))
        await page.get_by_role('searchbox',name='Cari kode batch').fill('not-found')
        await page.get_by_role('searchbox',name='Cari kode batch').press('Enter')
        await expect(page.locator('[data-dl-range]')).to_have_text('0 batch')
        assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
        assert not state['posts']
        await page.screenshot(path=str(Path(os.environ['PHASE_OUT'])/f'qc-gabah-kering-list-{width}.png'))
        await page.evaluate('async()=>{await navigator.serviceWorker.ready;}')

async def test_return_from_appended_group(pg,lengkap):
    await seed(pg,lengkap,65);state=kondisi()
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as client:
      async with browser_app(pg,client,390,state) as (page,origin):
        await page.goto(origin+PATH+'?batas=20',wait_until='load');await expect(page.locator('[data-dl-row]')).to_have_count(20)
        await page.locator('[data-dl-more]').scroll_into_view_if_needed();await expect(page.locator('[data-dl-row]')).to_have_count(40)
        row=page.locator('[data-dl-row]').nth(25);pid=await row.get_attribute('data-dl-row')
        await row.locator('a[aria-label^="Detail QC"]').click();await page.wait_for_url(lambda u:'/GK-PAG-' in u)
        await page.locator('a.riwayat-detail__back').click();await page.wait_for_url(lambda u:'posisi_qc='+pid in u)
        await expect(page.locator('[data-dl-row="'+pid+'"]')).to_be_in_viewport()
        await page.set_viewport_size(dict(width=1440,height=850));await expect(page.locator('[data-dl-row]')).to_have_count(20)
        assert 'halaman=2' in page.url and not state['posts']

async def test_failed_replace_retry_preserves_filter_and_controls(pg,lengkap):
    await seed(pg,lengkap,45)
    state=kondisi(hold_replace=True,fail_replace=True,replace_seen=asyncio.Event(),replace_release=asyncio.Event())
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as client:
      async with browser_app(pg,client,390,state) as (page,origin):
        await page.goto(origin+PATH+'?batas=20',wait_until='load');await expect(page.locator('[data-dl-row]')).to_have_count(20)
        await page.evaluate('window._filter=document.querySelector("[data-dl-filter]");window._size=document.querySelector("[data-dl-size-form] select")')
        await page.get_by_role('searchbox',name='Cari kode batch').fill('TB-ZERO-UJI')
        await page.get_by_role('searchbox',name='Cari kode batch').press('Enter')
        await asyncio.wait_for(state['replace_seen'].wait(),8)
        await expect(page.get_by_label('Jumlah batch per halaman',exact=True)).to_be_disabled()
        await expect(page.locator('[data-dl-range]')).to_contain_text('belum tersedia')
        state['hold_replace']=False;state['replace_release'].set()
        await expect(page.locator('[data-dl-retry]')).to_be_visible()
        assert 'cari=TB-ZERO-UJI' in page.url
        await page.locator('[data-dl-retry]').click();await expect(page.locator('[data-dl-range]')).to_have_text('0 batch')
        assert await page.evaluate('document.querySelector("[data-dl-filter]")===window._filter&&document.querySelector("[data-dl-size-form] select")===window._size')
        await page.go_back();await expect(page.locator('[data-dl-row]')).to_have_count(20)
        await page.go_forward();await expect(page.locator('[data-dl-range]')).to_have_text('0 batch')
        assert not state['posts']


async def test_search_draft_typed_during_read_is_not_overwritten(pg,lengkap):
    await seed(pg,lengkap,45)
    state=kondisi(hold_replace=True,replace_seen=asyncio.Event(),replace_release=asyncio.Event())
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as client:
      async with browser_app(pg,client,390,state) as (page,origin):
        await page.goto(origin+PATH+'?batas=20',wait_until='load');await expect(page.locator('[data-dl-row]')).to_have_count(20)
        field=page.get_by_role('searchbox',name='Cari kode batch')
        await field.fill('TB-ZERO-UJI');await field.press('Enter');await asyncio.wait_for(state['replace_seen'].wait(),8)
        await field.fill('GK-PAG-0000')
        state['hold_replace']=False;state['replace_release'].set()
        await expect(page.locator('[data-dl-range]')).to_have_text('0 batch')
        await expect(field).to_have_value('GK-PAG-0000')
        await expect(page.locator('[data-dl-state]')).to_contain_text('belum diterapkan')
        await field.press('Enter');await expect(page.locator('[data-dl-row]')).to_have_count(1)
        await expect(field).to_have_value('GK-PAG-0000')
        assert not state['posts']

async def test_sample_ties_cancelled_batches_and_native_values(pg,lengkap):
    ids=await seed(pg,lengkap,2,rounds=3)
    async with pg() as db:
        first=await db.get(PurchaseBatch,ids[-1]);header=await db.scalar(select(PurchaseBatchQc).where(PurchaseBatchQc.purchase_batch_id==first.id));sample=await db.scalar(select(PurchaseBatchQcSample).where(PurchaseBatchQcSample.purchase_batch_qc_id==header.id))
        db.add(PurchaseBatchQcSample(purchase_batch_qc_id=header.id,nomor_sampel=4,kadar_air_1=14,kadar_air_2=14,lamur=False,jumlah_sak_lamur=0,biji_hijau='sedikit',densiti='padat',input_by=first.input_by,created_at=sample.created_at,updated_at=sample.created_at));await db.commit()
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as c:
        r=await c.get(PATH+'?batas=10&cari=GK-PAG',headers={'X-Pindah':'1'});root=BeautifulSoup(r.text,'html.parser').select_one('[data-daftar-page]');rows=root.select('[data-dl-row]')
        assert [int(x['data-dl-row']) for x in rows]==list(reversed(ids))
        assert '8 pengukuran' in rows[0].get_text() and '14,00%' in rows[0].get_text() and 'Lamur' not in rows[0].get_text() and 'sak' not in rows[0].get_text()
        async with pg() as db:
            batch=await db.get(PurchaseBatch,ids[-1]);batch.dibatalkan_pada=now_local();await db.commit()
        r=await c.get(PATH+'?batas=10&cari=GK-PAG',headers={'X-Pindah':'1'});root=BeautifulSoup(r.text,'html.parser').select_one('[data-daftar-page]')
        assert root['data-dl-total']=='1' and [int(x['data-dl-row']) for x in root.select('[data-dl-row]')]==ids[:1]

async def test_snapshot_total_batch_and_all_readings_stay_coherent(pg,lengkap,monkeypatch):
    from sqlalchemy.ext.asyncio import AsyncSession
    ids=await seed(pg,lengkap,21);original=AsyncSession.scalar;inserted=[]
    async with pg() as db:
        uid=await db.scalar(select(User.id).order_by(User.id));sid=await db.scalar(select(Supplier.id).order_by(Supplier.id))
    async def after_count(db,statement,*a,**kw):
        value=await original(db,statement,*a,**kw);sql=str(statement)
        if not inserted and 'count(*)' in sql and 'purchase_batch_qc_samples' in sql and 'GROUP BY' in sql:
            async with pg() as other:
                stamp=now_local();b=PurchaseBatch(kode_batch='GK-PAG-NEW',supplier_id=sid,warehouse_id=lengkap['gudang']['g1'],berat_total_kg=1000,kondisi_gabah='kering',kadar_air_awal_persen=14,tanggal_pembelian=stamp.date(),waktu_pembelian=stamp,input_by=uid,status_batch='baru',sumber_berat='manual');other.add(b);await other.flush()
                h=PurchaseBatchQc(purchase_batch_id=b.id,lamur=False,jumlah_sak_lamur=0,biji_hijau='sedikit',densiti='padat',input_by=uid);other.add(h);await other.flush()
                other.add(PurchaseBatchQcSample(purchase_batch_qc_id=h.id,nomor_sampel=1,kadar_air_1=12,kadar_air_2=16,lamur=False,jumlah_sak_lamur=0,biji_hijau='sedikit',densiti='padat',input_by=uid,created_at=stamp,updated_at=stamp));await other.commit();inserted.append(b.id)
        return value
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as c:
        monkeypatch.setattr(AsyncSession,'scalar',after_count)
        r=await c.get(PATH+'?batas=20&cari=GK-PAG',headers={'X-Pindah':'1'});root=BeautifulSoup(r.text,'html.parser').select_one('[data-daftar-page]')
        assert len(inserted)==1 and root['data-dl-total']=='21' and [int(x['data-dl-row']) for x in root.select('[data-dl-row]')]==ids[:20]
        r=await c.get(PATH+'?batas=20&cari=GK-PAG',headers={'X-Pindah':'1'});root=BeautifulSoup(r.text,'html.parser').select_one('[data-daftar-page]')
        assert root['data-dl-total']=='22' and int(root.select_one('[data-dl-row]')['data-dl-row'])==inserted[0]
    async with pg() as db:assert await db.scalar(text('SHOW transaction_isolation'))=='read committed'

async def test_scope_is_applied_before_count_and_page(pg,lengkap):
    ids=await seed(pg,lengkap,3)
    async with pg() as db:
        other_warehouse=await db.get(PurchaseBatch,ids[0]);other_warehouse.warehouse_id=lengkap['gudang']['g2']
        other_category=await db.get(PurchaseBatch,ids[1]);other_category.kondisi_gabah='basah'
        await db.commit()
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as c:
        r=await c.get(PATH+'?batas=10&cari=GK-PAG',headers={'X-Pindah':'1'});assert r.status_code==200
        root=BeautifulSoup(r.text,'html.parser').select_one('[data-daftar-page]')
        assert root['data-dl-total']=='1' and [int(x['data-dl-row']) for x in root.select('[data-dl-row]')]==ids[2:]
        assert 'GK-PAG-0001' not in root.get_text() and 'GK-PAG-0002' not in root.get_text()
        assert (await c.get(PATH+'/GK-PAG-0002')).status_code==404
        assert (await c.get(PATH+'/GK-PAG-0001')).status_code==404

async def test_company_session_cannot_read_page_count_or_detail(pg,lengkap,monkeypatch):
    from tests.pg.test_ruang_perusahaan import siapkan,aktifkan,konfigurasi,B
    from hmu_identitas.ruang_data import pasang_pagar
    from hmu_identitas import token
    from app.web import security
    await seed(pg,lengkap,2)
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as c:
        old=c.cookies.get(security.NAMA_COOKIE)
        ruang=await siapkan(pg);await aktifkan(pg,ruang);konfigurasi(monkeypatch,ruang)
        async with pg() as db:pasang_pagar(db.bind,wajib=True)
        response=await c.get(PATH+'?batas=10',headers={'X-Pindah':'1'});assert response.status_code==200
        assert BeautifulSoup(response.text,'html.parser').select_one('[data-daftar-page]')['data-dl-total']=='2'
        aid,versi=security.baca_token(old)
        foreign=token.buat_token(security._kunci(),akun_id=aid,versi=versi,umur_detik=3600,ekstra={'company_id':ruang.company_id+1,'ruang_id':B})
        c.cookies.set(security.NAMA_COOKIE,foreign)
        for path in (PATH+'?batas=100&cari=GK-PAG',PATH+'/GK-PAG-0000','/api/halaman-bertahap/qc-gabah-kering'):
            r=await c.get(path,follow_redirects=False)
            assert r.status_code in (302,303,401) and 'GK-PAG-' not in r.text
        c.cookies.set(security.NAMA_COOKIE,old)
        r=await c.get(PATH+'?batas=10',headers={'X-Pindah':'1'});assert r.status_code==200
        assert len(BeautifulSoup(r.text,'html.parser').select('[data-dl-row]'))==2
