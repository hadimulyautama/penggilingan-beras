"""Antrean: server pages preserve native priority, scopes and actions."""
import asyncio,json,os
from pathlib import Path
import pytest
from bs4 import BeautifulSoup
from sqlalchemy import text,event
from playwright.async_api import expect
from tests.pg.test_diterima_paginasi import browser_app,kondisi,lengkap,stok_lengkap,sosoh_jasa
from tests.pg.test_tiket_antrean_produksi import _klien,_tiket
pytestmark=pytest.mark.asyncio

async def seed_pending(pg,n=65):
    async with pg() as db:
        ids=[]
        for i in range(n):
            tid=await _tiket(db,f'TB-CARI-BELUM-{i:04}','GABAH_KERING_MASUK',pihak='Nama antrean uji')
            ids.append(tid)
            # Priority deliberately conflicts with ID, including date ties.
            if i%3==0:
                await db.execute(text("UPDATE timbangan_transaksi SET status_tiket='TERBUKA' WHERE id=:id"),dict(id=tid))
        await db.commit()
        expected=list((await db.scalars(text("SELECT id FROM timbangan_transaksi WHERE kode LIKE 'TB-CARI-BELUM-%' ORDER BY (status_tiket='TERBUKA') DESC,tanggal DESC,id DESC"))).all())
        return expected

@pytest.mark.parametrize('size',[10,20,50,100])
async def test_native_limit_order_filter_and_permissions(pg,lengkap,size):
    ids=await seed_pending(pg,105);statements=[]
    def capture(conn,cursor,statement,params,context,many):
        if 'SELECT * FROM dasar WHERE' in statement:statements.append(dict(context.compiled_parameters[0]))
    engine=pg.kw['bind'].sync_engine;event.listen(engine,'before_cursor_execute',capture)
    try:
      async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as c:
        found=[];url=f'/barang-masuk?status=belum&cari=TB-CARI&batas={size}'
        while url:
            r=await c.get(url,headers={'X-Barang-Masuk-Cari':'1'});assert r.status_code==200
            dom=BeautifulSoup(r.text,'html.parser');root=dom.select_one('[data-bm-page]');rows=root.select('[data-bm-ticket]')
            assert len(rows)<=size and root['data-bm-total']=='105' and root['data-bm-size']==str(size)
            assert root.select_one('[data-bm-size-form] input[name=status]')['value']=='belum'
            for row in rows:
                assert row.select_one('summary') and row.select_one('a[href*="/barang-masuk/"]')
                assert row.has_attr('data-bm-order')
            found.extend(int(x['data-bm-ticket']) for x in rows)
            link=root.select_one('[data-bm-next]');url=link['href'] if link else None
        assert found==ids and len(set(found))==105
        assert all(p['limit']==size for p in statements)
        assert [p['offset'] for p in statements]==list(range(0,105,size))
        for bad in ['-1','0','25','1000000','bad']:
            r=await c.get('/barang-masuk?status=belum&cari=TB-CARI&batas='+bad,headers={'X-Barang-Masuk-Cari':'1'})
            assert r.status_code==200 and len(BeautifulSoup(r.text,'html.parser').select('[data-bm-ticket]'))==20
        r=await c.get('/barang-masuk?status=belum&cari=tidak-ada&batas='+str(size),headers={'X-Barang-Masuk-Cari':'1'})
        dom=BeautifulSoup(r.text,'html.parser');assert dom.select_one('[data-bm-range]').get_text(strip=True)=='0 tiket'
        assert len(dom.select('[data-bm-size-form] option'))==4 and not dom.select('[data-bm-next]')
      async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g2']) as c:
        r=await c.get('/barang-masuk?status=belum&cari=TB-CARI&batas='+str(size),headers={'X-Barang-Masuk-Cari':'1'})
        assert not BeautifulSoup(r.text,'html.parser').select('[data-bm-ticket]')
        assert (await c.get('/barang-masuk/'+str(ids[0]))).status_code==403
    finally:event.remove(engine,'before_cursor_execute',capture)

@pytest.mark.parametrize('width',[320,390,1440])
async def test_belum_browser_kerangka_pagination_retry_stale_back(pg,lengkap,width):
    await seed_pending(pg,65);state=kondisi(hold_initial=True)
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as client:
      async with browser_app(pg,client,width,state) as (page,origin):
        url=origin+'/barang-masuk?status=belum&cari=TB-CARI'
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
            assert len(ids)==len(set(ids))
            keys=await page.locator('[data-bm-ticket]').evaluate_all('(xs)=>xs.map(x=>x.dataset.bmOrder)')
            assert keys==sorted(keys,reverse=True)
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
        await page.screenshot(path=str(Path(os.environ['PHASE_OUT'])/f'belum-{width}.png'))
        await page.evaluate('async()=>{await navigator.serviceWorker.ready;}')




