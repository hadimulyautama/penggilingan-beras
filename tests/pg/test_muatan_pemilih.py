"""Pemilih GET terpisah: kelompok utuh, LIMIT server dan editor native."""
import json,os,time,statistics
from pathlib import Path
import pytest
from bs4 import BeautifulSoup
from sqlalchemy import event,select
from app.models import OutgoingRecord
from tests.pg.test_barang_keluar import gudang,_perintah,_klien,_stok
from tests.pg.test_kiriman_pelanggan import _data,_buat
from tests.pg.test_halaman_bertahap import _sidik
pytestmark=pytest.mark.asyncio

async def seed(pg,g,n=25):
    ids=[]
    for i in range(n):ids.append((await _perintah(pg,g,karung=1,pembeli=f'UJI Muatan {i:03}')).rec.id)
    shared=await _buat(pg,g,await _data(pg,g,(4,3)))
    return ids,shared

def soup(response):
    assert response.status_code==200
    return BeautifulSoup(response.text,'html.parser')

def ids(doc):return [int(r['data-dl-row']) for r in doc.select('[data-dl-row]')]

async def test_limit_search_group_and_legacy_contract(pg,gudang,monkeypatch):
    singles,shared=await seed(pg,gudang);expected=[shared[-1].rec.id,*reversed(singles)]
    from app.web import muatan
    original=muatan.papan
    async def forbidden(*a,**k):raise AssertionError('Pemilih tidak boleh memuat editor/stock')
    before=await _sidik(pg);stock=await _stok(pg,gudang)
    async with await _klien(pg,gudang['op'],'pemilih-http',mode='operator') as c:
        monkeypatch.setattr(muatan,'papan',forbidden)
        for size,want in [('10',10),('20',20),('50',26),('100',26),('0',20),('999999',20),('bad',20)]:
            d=soup(await c.get('/muatan',params={'batas':size}));assert ids(d)==expected[:want]
            assert d.select_one('[data-daftar-page]')['data-dl-total']=='26'
            assert not d.select_one('#lembar-awal') and not d.select_one('[data-editor-perintah]')
            assert [o['value'] for o in d.select('[data-dl-size-form] option')]==['10','20','50','100']
        d=soup(await c.get('/muatan?batas=10&halaman=2'));assert ids(d)==expected[10:20]
        d=soup(await c.get('/muatan?cari=Penerima+A&batas=10'));assert ids(d)==[shared[-1].rec.id]
        assert 'Penerima A' in d.select_one('[data-dl-row]').text and 'Penerima B' in d.select_one('[data-dl-row]').text
        d=soup(await c.get('/muatan?cari=UJI+Muatan+000&kembali_kerja=%2Fpekerjaan%3Ftab%3Dcatat'));assert ids(d)==[singles[0]]
        assert d.select_one('[data-dl-filter] input[name=kembali_kerja]')['value']=='/pekerjaan?tab=catat'
        assert 'kembali_kerja=%2Fpekerjaan%3Ftab%3Dcatat' in d.select_one('[data-pilih-kiriman]')['href']
        d=soup(await c.get('/muatan?cari=%25_no_match'));assert not ids(d) and d.select_one('[data-dl-empty]')
        monkeypatch.setattr(muatan,'papan',original)
        api=await c.get('/api/actions/papan-selesai-muat',params={'perintah':shared[0].rec.id});assert api.status_code==200
        direct=soup(await c.get('/muatan',params={'perintah':shared[0].rec.id}))
        assert json.loads(direct.select_one('#lembar-awal').text)==api.json()
        recovery=soup(await c.get('/muatan?pulihkan=1'));assert len(json.loads(recovery.select_one('#lembar-awal').text)['kiriman'])==26
        old=soup(await c.get('/muatan?item=1'));assert old.select_one('#lembar-awal')
    # Login account creation is outside business fingerprint; stock and rows unchanged.
    after=await _sidik(pg)
    assert all(before[k]==after[k] for k in before if k not in ('produksi_akun',))
    assert await _stok(pg,gudang)==stock

async def test_same_fixture_profile(pg,gudang):
    await seed(pg,gudang);queries=[];profiles=[];engine=pg.kw['bind'].sync_engine
    def before(conn,cursor,statement,params,ctx,many):ctx.measure=time.perf_counter()
    def after(conn,cursor,statement,params,ctx,many):queries.append((statement,(time.perf_counter()-ctx.measure)*1000))
    async with await _klien(pg,gudang['op'],'pemilih-profile',mode='operator') as c:
        event.listen(engine,'before_cursor_execute',before);event.listen(engine,'after_cursor_execute',after)
        try:
            for path in ('/muatan?pulihkan=1','/muatan','/muatan?perintah=26','/muatan?batas=50'):
                samples=[]
                for _ in range(3):
                    queries.clear();t=time.perf_counter();d=soup(await c.get(path,headers={'X-Pindah':'1'}));elapsed=(time.perf_counter()-t)*1000
                    samples.append(dict(http_ms=elapsed,sql_count=len(queries),cursor_sql_ms=sum(x[1] for x in queries),bytes=len(str(d).encode()),groups=len(ids(d)) if ids(d) else len(json.loads(d.select_one('#lembar-awal').text)['kiriman'])))
                profiles.append(dict(path=path,samples=samples))
        finally:event.remove(engine,'before_cursor_execute',before);event.remove(engine,'after_cursor_execute',after)
    assert max(s['sql_count'] for s in profiles[1]['samples'])<min(s['sql_count'] for s in profiles[0]['samples'])-200
    Path(os.environ['PHASE_OUT'],'profile.json').write_text(json.dumps(dict(fixture_groups=26,measurements=profiles,fixture_only=True,no_p95_claim=True),indent=2))


async def test_more_than_one_hundred_and_escaped_search(pg,gudang):
    from app.database import now_local
    async with pg() as db:
        for i in range(105):db.add(OutgoingRecord(kode=f'PICK-{i:04}',nama_pembeli='Nama %_ literal' if i==0 else f'Pelanggan {i}',status='perintah',no_polisi='UJI',waktu_perintah=now_local(),tanggal=now_local().date(),waktu=now_local(),input_by=gudang['adm']))
        await db.commit()
    async with await _klien(pg,gudang['op'],'picker-boundary',mode='operator') as c:
        d=soup(await c.get('/muatan?batas=100'));assert len(ids(d))==100
        last=soup(await c.get('/muatan?batas=100&halaman=2'));assert len(ids(last))==5 and not set(ids(d))&set(ids(last))
        assert len(ids(soup(await c.get('/muatan?cari=%25_'))))==1

import asyncio
from playwright.async_api import expect
from tests.pg import test_qc_pk_luar_paginasi as browser_helper

@pytest.mark.parametrize('width',[320,390,1440])
async def test_browser_picker_paging_draft_and_editor(pg,gudang,width,monkeypatch):
    singles,shared=await seed(pg,gudang)
    from app.models import User,Warehouse
    from hmu_identitas import peran as P
    async with pg() as db:
        g1=await db.scalar(select(Warehouse.id).where(Warehouse.kode_fungsi=='g1'))
        u=User(nama='Operator Muatan G1',role=P.OPERATOR,status='aktif',default_warehouse_id=g1);db.add(u);await db.commit();uid=u.id
    state=browser_helper.kondisi();seen=asyncio.Event();release=asyncio.Event();hold=True;fail=False;calls=[];native=browser_helper.app
    async def wrapper(scope,receive,send):
        nonlocal fail
        from starlette.requests import Request
        from starlette.responses import Response
        if scope['type']=='http':
            req=Request(scope)
            if req.url.path=='/muatan':
                calls.append(req.url.path+'?'+req.url.query)
                if req.query_params.get('cari')=='NO-MATCH-UJI' and fail:
                    fail=False;return await Response(status_code=503)(scope,receive,send)
                if not req.query_params and hold:seen.set();await release.wait()
        return await native(scope,receive,send)
    monkeypatch.setattr(browser_helper,'app',wrapper)
    stock=await _stok(pg,gudang)
    async with await _klien(pg,uid,'picker-browser',mode='operator') as c:
      async with browser_helper.browser_app(pg,c,width,state) as (page,origin):
        await page.goto(origin+('/stok' if width==320 else '/pekerjaan'),wait_until='load')
        link=page.locator('#laci a[href="/muatan"]');await expect(link).to_have_count(1)
        await page.evaluate("()=>{window.doc=document.documentElement;window.side=document.querySelector('#laci');window.header=document.querySelector('.bar');window.clickTime=null;document.addEventListener('click',e=>{if(e.target.closest('a')?.getAttribute('href')==='/muatan')window.clickTime=performance.now()},{capture:true})}")
        if width<1000:await page.locator('#buka-laci').click()
        await link.click();await asyncio.wait_for(seen.wait(),10)
        await expect(page.locator('[data-muatan-shell] h1')).to_have_text('Pilih kiriman')
        await expect(page.locator('[data-dl-filter] input[type=search]')).to_be_disabled()
        assert await page.evaluate('window.doc===document.documentElement&&window.side===document.querySelector("#laci")&&window.header===document.querySelector(".bar")')
        shell=await page.evaluate('performance.now()-window.clickTime');assert shell>=0;await asyncio.sleep(.25);hold=False;release.set()
        await expect(page.locator('[data-muatan-pemilih][data-muatan-loaded="1"]')).to_be_visible()
        data_ms=await page.evaluate('performance.now()-window.clickTime')
        await expect(page.locator('[data-dl-row]')).to_have_count(20)
        assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        await page.screenshot(path=str(Path(os.environ['PHASE_OUT'])/f'picker-{width}.png'))
        await page.locator('[data-dl-size-form] select').select_option('10');await expect(page.locator('[data-dl-row]')).to_have_count(10)
        if width<650:
            await page.locator('[data-dl-more-button]').scroll_into_view_if_needed();await page.evaluate('window.scrollBy(0,300)')
            await expect(page.locator('[data-dl-row]')).to_have_count(20)
            row=page.locator('[data-dl-row]').nth(15)
        else:
            await page.get_by_role('link',name='Berikutnya',exact=True).click();await expect(page.locator('[data-muatan-pemilih]')).to_have_attribute('data-dl-page','2');row=page.locator('[data-dl-row]').nth(5)
        chosen=await row.get_attribute('data-dl-row');await row.locator('[data-pilih-kiriman]').click()
        await expect(page.locator('[data-lembar-muatan][data-ready="1"]')).to_be_visible()
        await expect(page).to_have_url(origin+'/muatan?perintah='+chosen)
        cancel=page.locator('[data-muatan-cancel]');await expect(cancel).to_be_visible()
        assert 'posisi_qc='+chosen in await cancel.get_attribute('href')
        await cancel.click();await expect(page.locator('[data-daftar-page]')).to_have_attribute('data-dl-ready','1')
        await expect(page.locator('[data-dl-row]')).to_have_count(10)
        await expect(page.locator('[data-dl-row="'+chosen+'"]')).to_be_visible()
        await page.locator('[data-dl-row="'+chosen+'"] [data-pilih-kiriman]').click();await expect(page.locator('[data-lembar-muatan][data-ready="1"]')).to_be_visible()
        await page.go_back();await expect(page.locator('[data-muatan-pemilih][data-dl-ready="1"]')).to_be_visible()
        await expect(page.locator('[data-dl-row="'+chosen+'"]')).to_be_visible()
        search=page.locator('[data-dl-filter] input[type=search]');await search.fill('Penerima A');await search.press('Enter')
        await expect(page.locator('[data-dl-row]')).to_have_count(1)
        await expect(page.locator('[data-dl-row]')).to_contain_text('Penerima B')
        fail=True;await search.fill('NO-MATCH-UJI');await search.press('Enter');await expect(page.locator('[data-dl-retry]')).to_be_visible()
        await page.locator('[data-dl-retry]').click();await expect(page.locator('[data-dl-empty]')).to_contain_text('Tidak ada kiriman yang cocok')
        await search.fill('Penerima A');await search.press('Enter');await expect(page.locator('[data-dl-row]')).to_have_count(1)
        await page.locator('[data-pilih-kiriman]').click();await expect(page.locator('[data-lembar-muatan][data-ready="1"]')).to_be_visible()
        saved=await page.evaluate("""()=>{const r=document.querySelector('[data-lembar-muatan]'),data=JSON.parse(document.querySelector('#lembar-awal').textContent),b=data.kiriman[0].pelanggan[0].barang[0],key='lembar-muatan-v1:'+r.dataset.actor+':'+document.querySelector('#formulir-sesi').dataset.token,value=JSON.stringify({data,drafts:{[b.id]:'2'},reasons:{},knownRows:{[b.id]:b},selected:data.kiriman[0].kunci,uncertain:false,lastRequest:null});sessionStorage.setItem(key,value);return {key,value}}""")
        await page.goto(origin+'/muatan');await expect(page.locator('[data-muatan-draf]')).to_be_visible()
        await page.locator('[data-pilih-kiriman]').first.click(force=True);await expect(page).to_have_url(origin+'/muatan')
        assert await page.evaluate('(key)=>sessionStorage.getItem(key)',saved['key'])==saved['value']
        await page.get_by_role('link',name='Pulihkan lembar sebelumnya').click();await expect(page.locator('[data-lembar-muatan][data-ready="1"]')).to_be_visible()
        assert await page.evaluate('(key)=>JSON.parse(sessionStorage.getItem(key)).drafts',saved['key'])
        await page.get_by_role('button',name='Muatan berbeda dari perintah',exact=True).first.click()
        await expect(page.locator('.mr-table input[data-item]').first).to_have_value('2')
        if width<1000:await page.locator('#buka-laci').click()
        await page.locator('#laci a[href="/muatan"]').click()
        await expect(page.get_by_role('heading',name='Isian belum disimpan')).to_be_visible()
        if width<1000:await page.keyboard.press('Escape')
        await page.get_by_role('button',name='Tetap di halaman ini').click()
        await page.screenshot(path=str(Path(os.environ['PHASE_OUT'])/f'draft-recovery-{width}.png'))
        assert not state['posts'] and await _stok(pg,gudang)==stock
        Path(os.environ['PHASE_OUT'],f'browser-{width}.json').write_text(json.dumps(dict(shell_ms=shell,data_ms=data_ms,origin='/stok' if width==320 else '/pekerjaan',held_response_ms=250,calls=calls,draft_preserved=True,posts=state['posts'],same_chrome=True,fixture_only=True),indent=2))


async def test_company_claim_rejected_before_picker(pg,gudang,monkeypatch):
    from tests.pg.test_ruang_perusahaan import siapkan,aktifkan,konfigurasi,B
    from hmu_identitas.ruang_data import pasang_pagar
    from hmu_identitas import token
    from app.web import security
    await _perintah(pg,gudang,karung=1)
    async with await _klien(pg,gudang['op'],'picker-scope',mode='operator') as c:
        old=c.cookies.get(security.NAMA_COOKIE);r=await siapkan(pg);await aktifkan(pg,r);konfigurasi(monkeypatch,r);pasang_pagar(pg.kw['bind'],wajib=True)
        assert ids(soup(await c.get('/muatan')))
        aid,version=security.baca_token(old)
        foreign=token.buat_token(security._kunci(),akun_id=aid,versi=version,umur_detik=3600,ekstra={'company_id':r.company_id+1,'ruang_id':B})
        c.cookies.set(security.NAMA_COOKIE,foreign)
        for path in ('/muatan','/muatan?cari=Toko','/muatan?pulihkan=1'):
            response=await c.get(path,follow_redirects=False);assert response.status_code in (302,303) and '/masuk' in response.headers['location']
        c.cookies.set(security.NAMA_COOKIE,old);assert ids(soup(await c.get('/muatan')))


async def test_count_page_and_members_share_snapshot(pg,gudang,monkeypatch):
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.database import now_local
    singles,shared=await seed(pg,gudang);old=AsyncSession.scalar;inserted=False
    async def scalar(self,statement,*a,**k):
        nonlocal inserted
        result=await old(self,statement,*a,**k)
        if not inserted and 'count(' in str(statement).lower() and 'outgoing_records' in str(statement):
            inserted=True
            async with pg() as other:
                other.add(OutgoingRecord(kode='SNAP-PICK-NEW',nama_pembeli='New concurrent shipment',status='perintah',tanggal=now_local().date(),waktu=now_local(),input_by=gudang['adm']))
                await other.commit()
        return result
    async with await _klien(pg,gudang['op'],'picker-snapshot',mode='operator') as c:
        monkeypatch.setattr(AsyncSession,'scalar',scalar)
        d=soup(await c.get('/muatan?batas=10',headers={'X-Pindah':'1'}))
        assert inserted and d.select_one('[data-daftar-page]')['data-dl-total']=='26'
        assert ids(d)==[shared[-1].rec.id,*reversed(singles)][:10]
        fresh=soup(await c.get('/muatan?batas=10',headers={'X-Pindah':'1'}));assert fresh.select_one('[data-daftar-page]')['data-dl-total']=='27'
    async with pg() as db:assert await (await db.connection()).get_isolation_level()=='READ COMMITTED'

async def test_browser_stale_and_uncertain_storage(pg,gudang,monkeypatch):
    await seed(pg,gudang,2);state=browser_helper.kondisi();seen=asyncio.Event();release=asyncio.Event();native=browser_helper.app
    async def wrapper(scope,receive,send):
        from starlette.requests import Request
        if scope['type']=='http':
            req=Request(scope)
            if req.url.path=='/muatan' and req.query_params.get('cari')=='OLD-HOLD-UJI':seen.set();await release.wait()
        return await native(scope,receive,send)
    monkeypatch.setattr(browser_helper,'app',wrapper)
    async with await _klien(pg,gudang['op'],'picker-stale',mode='operator') as c:
      async with browser_helper.browser_app(pg,c,390,state) as (page,origin):
        try:
            await page.goto(origin+'/muatan?kembali_kerja=%2Fpekerjaan%3Ftab%3Dcatat');await expect(page.locator('[data-daftar-page]')).to_have_attribute('data-dl-ready','1')
            search=page.locator('[data-dl-filter] input[type=search]');await search.fill('OLD-HOLD-UJI');await search.press('Enter');await asyncio.wait_for(seen.wait(),10)
            await search.fill('Penerima A');await search.press('Enter');await expect(page.locator('[data-dl-row]')).to_have_count(1);await expect(page.locator('[data-dl-row]')).to_contain_text('Penerima B')
            release.set();await asyncio.sleep(.15);await expect(page.locator('[data-dl-row]')).to_have_count(1)
            assert 'kembali_kerja=' in page.url
            assert 'kembali_kerja=' in await page.locator('[data-pilih-kiriman]').get_attribute('href')
            for value in ('{broken',json.dumps({'uncertain':True}),json.dumps({'lastRequest':{'kind':'batch'}})):
                await page.evaluate("""value=>{const root=document.querySelector('[data-muatan-pemilih]');sessionStorage.setItem('lembar-muatan-v1:'+root.dataset.actor+':'+document.querySelector('#formulir-sesi').dataset.token,value)}""",value)
                await page.locator('[data-pilih-kiriman]').click(force=True);await expect(page.locator('[data-muatan-draf]')).to_be_visible();assert 'perintah=' not in page.url
            assert not state['posts']
        finally:release.set()


async def test_search_finds_terminal_member_of_active_group(pg,gudang):
    shared=await _buat(pg,gudang,await _data(pg,gudang,(4,3)))
    async with pg() as db:
        first=await db.get(OutgoingRecord,shared[0].rec.id);first.status='batal';await db.commit()
    async with await _klien(pg,gudang['op'],'picker-terminal-member',mode='operator') as c:
        d=soup(await c.get('/muatan?cari=Penerima+A',headers={'X-Pindah':'1'}))
        assert ids(d)==[shared[-1].rec.id]
        row=d.select_one('[data-dl-row]');assert 'Dibatalkan' in row.text and 'Penerima B' in row.text
        assert d.select_one('[data-daftar-page]')['data-dl-total']=='1'


@pytest.mark.parametrize('outcome',['committed','not_committed','unsaved'])
async def test_browser_recovery_releases_only_reconciled_request(pg,gudang,outcome,monkeypatch):
    from app.services import barang_keluar as bk
    from app.models import User
    shared=await _buat(pg,gudang,await _data(pg,gudang,(4,3)))
    async with await _klien(pg,gudang['op'],'picker-reconcile',mode='operator') as c:
        initial=(await c.get('/api/actions/papan-selesai-muat',params={'perintah':shared[0].rec.id})).json()
        item=initial['kiriman'][0]['pelanggan'][0]['barang'][0]
        if outcome=='committed':
            async with pg() as db:
                rec=await db.get(OutgoingRecord,shared[0].rec.id);snap=await bk.ringkasan_muat(db,rec)
                await bk.muat_semua(db,user=await db.get(User,gudang['op']),rec_id=rec.id,dasar=snap['dasar'])
        stock=await _stok(pg,gudang);before=await _sidik(pg);state=browser_helper.kondisi();native=browser_helper.app;fail=True
        async def wrapper(scope,receive,send):
            nonlocal fail
            from starlette.requests import Request
            from starlette.responses import JSONResponse
            if scope['type']=='http' and Request(scope).url.path=='/api/actions/papan-selesai-muat' and fail:
                fail=False;return await JSONResponse({'detail':'GET uji gagal'},status_code=503)(scope,receive,send)
            return await native(scope,receive,send)
        monkeypatch.setattr(browser_helper,'app',wrapper)
        async with browser_helper.browser_app(pg,c,390,state) as (page,origin):
            await page.goto(origin+'/muatan')
            value=dict(data=initial,selected=initial['kiriman'][0]['kunci'],drafts={str(item['id']):str(item['perintah'] if outcome=='committed' else 1)} if outcome!='not_committed' else {},reasons={},knownRows={str(item['id']):item},uncertain=True,lastRequest={'kind':'all','body':{'perintah':shared[0].rec.id}})
            key=await page.evaluate("""value=>{const root=document.querySelector('[data-muatan-pemilih]'),key='lembar-muatan-v1:'+root.dataset.actor+':'+document.querySelector('#formulir-sesi').dataset.token;sessionStorage.setItem(key,JSON.stringify(value));return key}""",value)
            await page.locator('[data-pilih-kiriman]').first.click(force=True);await expect(page.locator('[data-muatan-draf]')).to_be_visible()
            await page.get_by_role('link',name='Pulihkan lembar sebelumnya').click();await expect(page.get_by_role('button',name='Periksa muatan terbaru',exact=True)).to_be_visible()
            await page.get_by_role('button',name='Periksa muatan terbaru',exact=True).click();await expect(page.locator('[data-galat]')).to_contain_text('GET uji gagal')
            retained=await page.evaluate('key=>JSON.parse(sessionStorage.getItem(key))',key);assert retained['lastRequest'] and retained['uncertain']
            await page.get_by_role('button',name='Periksa muatan terbaru',exact=True).click()
            await expect(page.locator('[data-pesan]')).to_contain_text('Muatan terbaru sudah dibaca')
            retained=await page.evaluate('key=>JSON.parse(sessionStorage.getItem(key))',key);assert retained['lastRequest'] is None and retained['uncertain'] is False
            assert bool(retained['drafts'])==(outcome=='unsaved')
            assert await page.locator('[data-lembar-muatan]').evaluate('(r)=>r.pfCanNavigateRead()')==(outcome!='unsaved')
            # This is explicit navigation with a retained draft, never a Save.
            await page.evaluate("""()=>{const a=document.createElement('a');a.href='/muatan';a.id='fixture-back-picker';a.textContent='Kembali ke pemilih';document.querySelector('[data-lembar-muatan]').append(a)}""")
            await page.locator('#fixture-back-picker').click()
            if outcome=='unsaved':await page.get_by_role('button',name='Lanjut dengan draf tersimpan').click()
            await expect(page.locator('[data-muatan-pemilih]')).to_be_visible()
            await expect(page.locator('[data-muatan-draf]')).to_be_visible() if outcome=='unsaved' else await expect(page.locator('[data-muatan-draf]')).to_be_hidden()
            assert not state['posts'] and await _stok(pg,gudang)==stock
            assert await _sidik(pg)==before


async def test_browser_unchanged_draft_is_clean_changed_and_missing_are_not(pg,gudang):
    await _perintah(pg,gudang,karung=1)
    state=browser_helper.kondisi()
    async with await _klien(pg,gudang['op'],'picker-clean-draft',mode='operator') as c:
        async with browser_helper.browser_app(pg,c,390,state) as (page,origin):
            await page.goto(origin+'/muatan');await page.locator('[data-pilih-kiriman]').click();await expect(page.locator('[data-lembar-muatan][data-ready="1"]')).to_be_visible()
            await page.get_by_role('button',name='Muatan berbeda dari perintah',exact=True).click()
            field=page.locator('.mr-table input[data-item]').first;await field.fill('1');await field.fill('0')
            assert await page.locator('[data-lembar-muatan]').evaluate('(r)=>r.pfCanNavigateRead()')
            saved=await page.evaluate("""()=>{const r=document.querySelector('[data-lembar-muatan]'),key='lembar-muatan-v1:'+r.dataset.actor+':'+document.querySelector('#formulir-sesi').dataset.token;return {key,value:sessionStorage.getItem(key)}}""")
            await page.locator('[data-muatan-cancel]').click();await expect(page.locator('[data-muatan-pemilih]')).to_be_visible();await expect(page.locator('[data-muatan-draf]')).to_be_hidden()
            assert await page.evaluate('(key)=>sessionStorage.getItem(key)',saved['key'])==saved['value']
            # Blank, changed and missing rows still match native dirty().
            original=json.loads(saved['value']);item_id=next(iter(original['drafts']))
            for drafts in ({item_id:''},{item_id:'1'},{'2147483647':'0'}):
                value={**original,'drafts':drafts}
                await page.evaluate('(x)=>sessionStorage.setItem(x.key,JSON.stringify(x.value))',dict(key=saved['key'],value=value))
                before=page.url;await page.locator('[data-pilih-kiriman]').click(force=True);assert page.url==before
                await expect(page.locator('[data-muatan-draf]')).to_be_visible()
            assert not state['posts']
