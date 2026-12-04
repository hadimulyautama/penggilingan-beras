"""QC PK luar: satu lot per item, log lama/baru dan nilai native lengkap."""
import asyncio,json,os
from pathlib import Path
from datetime import timedelta
import pytest
from sqlalchemy import select,text,func
from bs4 import BeautifulSoup
from playwright.async_api import expect
from app.database import now_local
from app.models import User,Supplier,PkPurchaseBatch,PkPurchaseQcLog
from tests.pg.test_diterima_paginasi import lengkap,stok_lengkap,sosoh_jasa
from tests.pg.test_tiket_antrean_produksi import _klien
pytestmark=pytest.mark.asyncio
PATH='/riwayat-qc/pk-luar'

async def seed(pg,d,n=65,rounds=5):
    async with pg() as db:
        uid=await db.scalar(select(User.id).order_by(User.id));stamp=now_local();ids=[]
        supplier=Supplier(nama_supplier='(UJI) Pemasok QC PK Luar');db.add(supplier);await db.flush()
        for i in range(n):
            b=PkPurchaseBatch(kode_batch=f'LQ-PAG-{i:04}',supplier_id=supplier.id,warehouse_id=d['gudang']['g2'],tanggal_pembelian=stamp.date(),waktu_pembelian=stamp,berat_total_kg=1000,jenis_pk='ks',status_batch='diterima',sumber_berat='manual',no_polisi_truk=f'PKL UJI {i}',input_by=uid)
            db.add(b);await db.flush();ids.append(b.id)
            for j in range(rounds):
                db.add(PkPurchaseQcLog(pk_purchase_batch_id=b.id,kadar_air=13+j,broken_persen=20-j,susut_persen=1,butir_kuning='sedikit' if j else None,gabah='bersih',merang='bersih',catatan_lab='Catatan awal <b>tetap teks</b>' if j==0 else None,waktu=stamp+timedelta(seconds=i,microseconds=j),input_by=uid if j else None,asal_lama=j==0))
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
            if r.url.path in ('/riwayat-qc/pk-luar','/api/halaman-bertahap/qc-pk-luar'):
                state['reads'].append(r.url.path+'?'+r.url.query)
                if r.url.path=='/riwayat-qc/pk-luar' and r.query_params.get('cari')=='TB-ZERO-UJI':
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
                if r.url.path=='/api/halaman-bertahap/qc-pk-luar' and state.get('hold_initial'):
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
        if width==1440:
            await page.goto(origin+'/riwayat-sosoh',wait_until='load')
            await page.evaluate('window._entryDocument=document.documentElement')
            await page.locator('[data-tab-riwayat=qc]').click()
        else:await page.goto(origin+PATH,wait_until='load')
        await asyncio.wait_for(state['initial_held'].wait(),8)
        assert not any('halaman=2' in x for x in state['reads'])
        await expect(page.get_by_label('Jumlah lot per halaman',exact=True)).to_have_value('20')
        await expect(page.get_by_label('Jumlah lot per halaman',exact=True)).to_be_disabled()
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
        await page.get_by_label('Jumlah lot per halaman',exact=True).focus()
        await page.get_by_label('Jumlah lot per halaman',exact=True).select_option('50')
        await page.wait_for_url(lambda u:'batas=50' in u and 'halaman=' not in u)
        state['hold_older']=False;state['release'].set()
        await expect(page.locator('[data-dl-row]')).to_have_count(50)
        await expect(page.get_by_label('Jumlah lot per halaman',exact=True)).to_be_focused()
        assert await page.evaluate('document.querySelector("#laci")===window._side&&document.querySelector(".bar")===window._header')
        await page.get_by_role('searchbox',name='Cari kode lot').fill('LQ-PAG-0000')
        await page.get_by_role('searchbox',name='Cari kode lot').press('Enter')
        await expect(page.locator('[data-dl-row]')).to_have_count(1)
        await page.reload(wait_until='load');await expect(page.locator('[data-dl-row]')).to_have_count(1)
        await page.locator('[data-dl-footer]').scroll_into_view_if_needed()
        assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
        await page.screenshot(path=str(Path(os.environ['PHASE_OUT'])/f'qc-pk-luar-list-filled-{width}.png'))
        await page.get_by_role('searchbox',name='Cari kode lot').fill('not-found')
        await page.get_by_role('searchbox',name='Cari kode lot').press('Enter')
        await expect(page.locator('[data-dl-range]')).to_have_text('0 lot')
        assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
        assert not state['posts']
        await page.screenshot(path=str(Path(os.environ['PHASE_OUT'])/f'qc-pk-luar-list-{width}.png'))
        await page.evaluate('async()=>{await navigator.serviceWorker.ready;}')

async def test_return_from_appended_group(pg,lengkap):
    await seed(pg,lengkap,65);state=kondisi()
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as client:
      async with browser_app(pg,client,390,state) as (page,origin):
        await page.goto(origin+PATH+'?batas=20',wait_until='load');await expect(page.locator('[data-dl-row]')).to_have_count(20)
        await page.locator('[data-dl-more]').scroll_into_view_if_needed();await expect(page.locator('[data-dl-row]')).to_have_count(40)
        row=page.locator('[data-dl-row]').nth(25);pid=await row.get_attribute('data-dl-row')
        await row.locator('a[aria-label^="Detail QC"]').click();await page.wait_for_url(lambda u:'/LQ-PAG-' in u)
        await page.locator('a.riwayat-detail__back').click();await page.wait_for_url(lambda u:'posisi_qc='+pid in u)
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
        await page.get_by_role('searchbox',name='Cari kode lot').fill('TB-ZERO-UJI')
        await page.get_by_role('searchbox',name='Cari kode lot').press('Enter')
        await asyncio.wait_for(state['replace_seen'].wait(),8)
        await expect(page.get_by_label('Jumlah lot per halaman',exact=True)).to_be_disabled()
        await expect(page.locator('[data-dl-range]')).to_contain_text('belum tersedia')
        state['hold_replace']=False;state['replace_release'].set()
        await expect(page.locator('[data-dl-retry]')).to_be_visible()
        assert 'cari=TB-ZERO-UJI' in page.url
        await page.locator('[data-dl-retry]').click();await expect(page.locator('[data-dl-range]')).to_have_text('0 lot')
        assert await page.evaluate('document.querySelector("[data-dl-filter]")===window._filter&&document.querySelector("[data-dl-size-form] select")===window._size')
        await page.go_back();await expect(page.locator('[data-dl-row]')).to_have_count(20)
        await page.go_forward();await expect(page.locator('[data-dl-range]')).to_have_text('0 lot')
        assert not state['posts']


async def test_search_draft_typed_during_read_is_not_overwritten(pg,lengkap):
    await seed(pg,lengkap,45)
    state=kondisi(hold_replace=True,replace_seen=asyncio.Event(),replace_release=asyncio.Event())
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as client:
      async with browser_app(pg,client,390,state) as (page,origin):
        await page.goto(origin+PATH+'?batas=20',wait_until='load');await expect(page.locator('[data-dl-row]')).to_have_count(20)
        field=page.get_by_role('searchbox',name='Cari kode lot')
        await field.fill('TB-ZERO-UJI');await field.press('Enter');await asyncio.wait_for(state['replace_seen'].wait(),8)
        await field.fill('LQ-PAG-0000')
        state['hold_replace']=False;state['replace_release'].set()
        await expect(page.locator('[data-dl-range]')).to_have_text('0 lot')
        await expect(field).to_have_value('LQ-PAG-0000')
        await expect(page.locator('[data-dl-state]')).to_contain_text('belum diterapkan')
        await field.press('Enter');await expect(page.locator('[data-dl-row]')).to_have_count(1)
        await expect(field).to_have_value('LQ-PAG-0000')
        assert not state['posts']


@pytest.mark.parametrize('size',[10,20,50,100])
async def test_native_lot_page_keeps_full_qc(pg,lengkap,size):
    n=205 if size==100 else 105;ids=await seed(pg,lengkap,n)
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as c:
        found=[];url=PATH+f'?batas={size}&cari=LQ-PAG&awal=2020-01-01&akhir=2030-01-01&gudang=g2'
        while url:
            r=await c.get(url,headers={'X-Pindah':'1'});assert r.status_code==200
            root=BeautifulSoup(r.text,'html.parser').select_one('[data-daftar-page]');rows=root.select('[data-dl-row]')
            assert root['data-dl-label']=='lot' and root['data-dl-total']==str(n) and len(rows)<=size
            found.extend(int(x['data-dl-row']) for x in rows)
            assert all(x['data-dl-units']=='5' and '15,0%' in x.get_text() and '18,0%' in x.get_text() and '91,67 / 100' in x.get_text() and '4 pengukuran' in x.get_text() for x in rows)
            assert root.select_one('[data-dl-child-count]').get_text()==str(len(rows)*5)
            if rows:
                detail=await c.get(rows[0].select_one('a')['href'],headers={'X-Pindah':'1'})
                assert detail.status_code==200 and detail.text.count('class="qc-history-round"')==5
                assert '&lt;b&gt;tetap teks&lt;/b&gt;' in detail.text
                back=BeautifulSoup(detail.text,'html.parser').select_one('a.riwayat-detail__back')['href']
                assert 'awal=2020-01-01' in back and 'akhir=2030-01-01' in back and 'gudang=g2' in back and 'posisi_qc=' in back
            link=root.select_one('[data-dl-next]');url=link['href'] if link else None
        assert found==ids and len(set(found))==n
        for bad in ['0','25','100000','bad']:
            r=await c.get(PATH+'?batas='+bad+'&cari=LQ-PAG',headers={'X-Pindah':'1'});assert len(BeautifulSoup(r.text,'html.parser').select('[data-dl-row]'))==20
        for q,nrows in [('LQ-PAG-0000',1),('nothing',0),('%',0),('_',0)]:
            r=await c.get(PATH,params=dict(cari=q,batas=size),headers={'X-Pindah':'1'});root=BeautifulSoup(r.text,'html.parser').select_one('[data-daftar-page]')
            assert len(root.select('[data-dl-row]'))==nrows and root['data-dl-total']==str(nrows)
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as c:
        assert (await c.get(PATH+'?batas=100')).status_code==403

async def tie_seed(pg,d):
    ids=await seed(pg,d,31)
    async with pg() as db:
        stamp=now_local()
        await db.execute(text('UPDATE pk_purchase_qc_logs SET waktu=:s'),dict(s=stamp))
        # Waktu terbaru sama, tetapi lot dengan log tertua didahulukan
        # oleh stable-sort native. ID baru tak boleh mengganti tie itu.
        q=await db.scalar(select(PkPurchaseQcLog).where(PkPurchaseQcLog.pk_purchase_batch_id==ids[0]).order_by(PkPurchaseQcLog.id.desc()))
        q.waktu=stamp-timedelta(days=1);await db.commit()
    return [ids[0],*reversed(ids[1:])]

async def test_ties_match_native_display_across_pages(pg,lengkap):
    expected=await tie_seed(pg,lengkap)
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as c:
        ids=[];keys=[];url=PATH+'?batas=10&cari=LQ-PAG'
        while url:
            r=await c.get(url,headers={'X-Pindah':'1'});root=BeautifulSoup(r.text,'html.parser').select_one('[data-daftar-page]')
            for row in root.select('[data-dl-row]'):ids.append(int(row['data-dl-row']));keys.append(row['data-dl-order'])
            link=root.select_one('[data-dl-next]');url=link['href'] if link else None
        assert ids==expected and keys==sorted(set(keys),reverse=True)

async def test_company_session_cannot_read_page_count_or_detail(pg,lengkap,monkeypatch):
    from tests.pg.test_ruang_perusahaan import siapkan,aktifkan,konfigurasi,B
    from hmu_identitas.ruang_data import pasang_pagar
    from hmu_identitas import token
    from app.web import security
    await seed(pg,lengkap,2)
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as c:
        old=c.cookies.get(security.NAMA_COOKIE)
        ruang=await siapkan(pg);await aktifkan(pg,ruang);konfigurasi(monkeypatch,ruang)
        async with pg() as db:pasang_pagar(db.bind,wajib=True)
        response=await c.get(PATH+'?batas=10',headers={'X-Pindah':'1'});assert response.status_code==200
        assert BeautifulSoup(response.text,'html.parser').select_one('[data-daftar-page]')['data-dl-total']=='2'
        aid,versi=security.baca_token(old)
        foreign=token.buat_token(security._kunci(),akun_id=aid,versi=versi,umur_detik=3600,ekstra={'company_id':ruang.company_id+1,'ruang_id':B})
        c.cookies.set(security.NAMA_COOKIE,foreign)
        for path in (PATH+'?batas=100&cari=LQ-PAG',PATH+'/LQ-PAG-0000','/api/halaman-bertahap/qc-pk-luar'):
            r=await c.get(path,follow_redirects=False)
            assert r.status_code in (302,303,401) and 'LQ-PAG-' not in r.text
        c.cookies.set(security.NAMA_COOKIE,old)
        r=await c.get(PATH+'?batas=10',headers={'X-Pindah':'1'});assert r.status_code==200
        assert len(BeautifulSoup(r.text,'html.parser').select('[data-dl-row]'))==2

async def test_count_and_logs_same_snapshot(pg,lengkap,monkeypatch):
    from sqlalchemy.ext.asyncio import AsyncSession
    ids=await seed(pg,lengkap,21);original=AsyncSession.scalar;inserted=[]
    async with pg() as db:b=await db.get(PkPurchaseBatch,ids[0]);uid,sid=b.input_by,b.supplier_id
    async def after_count(db,statement,*a,**kw):
        value=await original(db,statement,*a,**kw);sql=str(statement)
        if not inserted and 'count(*)' in sql and 'pk_purchase_qc_logs' in sql and 'GROUP BY' in sql:
            async with pg() as other:
                stamp=now_local()+timedelta(days=1);b=PkPurchaseBatch(kode_batch='LQ-PAG-NEW',supplier_id=sid,warehouse_id=lengkap['gudang']['g2'],tanggal_pembelian=stamp.date(),waktu_pembelian=stamp,berat_total_kg=1000,status_batch='diterima',sumber_berat='manual',input_by=uid);other.add(b);await other.flush()
                other.add(PkPurchaseQcLog(pk_purchase_batch_id=b.id,kadar_air=14,broken_persen=18,susut_persen=1,waktu=stamp,input_by=uid));await other.commit();inserted.append(b.id)
        return value
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as c:
        monkeypatch.setattr(AsyncSession,'scalar',after_count)
        r=await c.get(PATH+'?batas=20&cari=LQ-PAG',headers={'X-Pindah':'1'});root=BeautifulSoup(r.text,'html.parser').select_one('[data-daftar-page]')
        assert len(inserted)==1 and root['data-dl-total']=='21' and [int(x['data-dl-row']) for x in root.select('[data-dl-row]')]==ids[:20]
        r=await c.get(PATH+'?batas=20&cari=LQ-PAG',headers={'X-Pindah':'1'});root=BeautifulSoup(r.text,'html.parser').select_one('[data-daftar-page]')
        assert root['data-dl-total']=='22' and int(root.select_one('[data-dl-row]')['data-dl-row'])==inserted[0]
    async with pg() as db:assert await db.scalar(text('SHOW transaction_isolation'))=='read committed'

async def test_lot_source_legacy_nulls_and_warehouse_scope(pg,lengkap):
    ids=await seed(pg,lengkap,3)
    async with pg() as db:
        b=await db.get(PkPurchaseBatch,ids[-1]);uid,supplier=b.input_by,b.supplier_id
        outside=await db.get(PkPurchaseBatch,ids[0]);outside.warehouse_id=lengkap['gudang']['g1']
        db.add(PkPurchaseBatch(kode_batch='LQ-NO-QC',supplier_id=supplier,warehouse_id=lengkap['gudang']['g2'],tanggal_pembelian=now_local().date(),waktu_pembelian=now_local(),berat_total_kg=1000,status_batch='diterima',sumber_berat='manual',input_by=uid))
        await db.execute(text('UPDATE pk_purchase_qc_logs SET merang=NULL WHERE pk_purchase_batch_id=:id'),dict(id=b.id));await db.commit()
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as c:
        r=await c.get(PATH+'?batas=10&cari=LQ-PAG',headers={'X-Pindah':'1'});root=BeautifulSoup(r.text,'html.parser').select_one('[data-daftar-page]')
        assert root['data-dl-total']=='2' and len(root.select('[data-dl-row]'))==2 and 'LQ-PAG-0002' not in root.get_text()
        row=root.select_one('[data-dl-row="'+str(ids[-1])+'"]');value=row.get_text(' ',strip=True)
        assert 'Pemasok QC PK Luar' in value and 'PKL UJI 0' in value and 'Merang Belum dinilai (0 pengukuran)' in value and row['data-dl-units']=='5'
        r=await c.get(row.select_one('a')['href'],headers={'X-Pindah':'1'});active=BeautifulSoup(r.text,'html.parser').select_one('[data-riwayat-qc]')
        assert r.status_code==200 and r.text.count('class="qc-history-round"')==5
        assert 'Hasil QC lama yang masih tersimpan' in active.get_text() and 'Tidak tercatat' in active.get_text() and '&lt;b&gt;tetap teks&lt;/b&gt;' in r.text
        assert (await c.get(PATH+'/LQ-PAG-0002')).status_code==404
        assert (await c.get(PATH+'/LQ-NO-QC')).status_code==404
        async with pg() as db:
            b=await db.get(PkPurchaseBatch,ids[-1]);b.supplier_id=None;b.jasa_id=lengkap['jasa_id'];await db.commit()
        r=await c.get(PATH+'?batas=10&cari=LQ-PAG-0000',headers={'X-Pindah':'1'});row=BeautifulSoup(r.text,'html.parser').select_one('[data-dl-row]');value=row.get_text(' ',strip=True)
        assert 'Pemilik jasa:' in value and 'Pemasok QC PK Luar' not in value and 'PKL UJI 0' in value

async def test_cancelled_lot_respects_native_orm_guard(pg,lengkap):
    ids=await seed(pg,lengkap,2)
    async with pg() as db:
        b=await db.get(PkPurchaseBatch,ids[0]);b.dibatalkan_pada=now_local();await db.commit()
        assert await db.scalar(text('SELECT count(*) FROM pk_purchase_qc_logs WHERE pk_purchase_batch_id=:id'),dict(id=ids[0]))==5
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as c:
        r=await c.get(PATH+'?batas=10&cari=LQ-PAG',headers={'X-Pindah':'1'});assert r.status_code==200
        root=BeautifulSoup(r.text,'html.parser').select_one('[data-daftar-page]')
        assert root['data-dl-total']=='1' and [int(x['data-dl-row']) for x in root.select('[data-dl-row]')]==ids[1:]
        assert 'LQ-PAG-0001' not in root.get_text()
        assert (await c.get(PATH+'/LQ-PAG-0001')).status_code==404
