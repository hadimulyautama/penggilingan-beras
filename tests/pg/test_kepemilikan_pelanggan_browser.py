"""Dropdown tunggal: ketik/pilih, keyboard, dan transaksi native pada fixture."""
import asyncio
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
import httpx,pytest
from sqlalchemy import select,func
from playwright.async_api import expect
from app.models import Pelanggan,Jasa,Peristiwa,FinishedGoodsStock
from app.services import kepemilikan_detail as s
from tests.pg.test_kepemilikan_koreksi import world
from tests.pg.test_riwayat_giling import _klien
from tests.pg.test_pengeringan_desain_browser import browser
pytestmark=pytest.mark.asyncio

@pytest.fixture(autouse=True)
def iphone_profile(monkeypatch):
    monkeypatch.setenv('UJI_IPHONE','1')

@pytest.mark.parametrize('width',[390,1280])
async def test_dropdown_langsung_keyboard_dan_pelanggan_tanpa_pesanan(pg,world,width,tmp_path):
    async with pg() as db:
        customers=[Pelanggan(nama_pelanggan=f'Pelanggan pilihan {i:02}') for i in range(42)];db.add_all(customers);await db.commit();pid=customers[-1].id
    async with await _klien(pg,peran='admin') as c:
      async with browser(c,width) as page:
        await page.goto(f'https://uji/stok/sumber/barang/{world["source"]}?tindakan=pindah')
        combo=page.get_by_role('combobox',name='Pemilik tujuan');await expect(combo).to_be_visible()
        await expect(page.get_by_role('button',name='Cari pelanggan',exact=True)).to_have_count(0)
        await expect(page.get_by_label('Cari pelanggan tujuan')).to_have_count(0)
        await combo.focus();await expect(page.get_by_role('option').first).to_be_visible()
        await expect(page.get_by_role('button',name='Tampilkan pelanggan berikutnya')).to_be_enabled()
        first=await page.get_by_role('option').count()
        await page.get_by_role('button',name='Tampilkan pelanggan berikutnya').click()
        await expect(page.get_by_role('option')).to_have_count(first+20)
        await expect(combo).to_have_attribute('aria-expanded','true')
        if width==390:assert await page.evaluate('/iPhone/.test(navigator.userAgent)')
        await page.screenshot(path=str(tmp_path/f'customer-options-{width}.png'),full_page=True)
        await combo.fill('Pelanggan pilihan 41');await expect(page.get_by_role('option',name='Pelanggan pilihan 41',exact=True)).to_be_visible()
        await expect(combo).to_be_focused();await combo.press('ArrowDown');await combo.press('Enter')
        await expect(combo).to_have_value('Pelanggan pilihan 41');await expect(combo).to_have_attribute('aria-expanded','false')
        await page.locator('input[name=quantity]').fill('10')
        await page.locator('textarea').fill('Kesepakatan fixture, isian dipertahankan')
        await page.get_by_role('button',name='Periksa perpindahan',exact=True).click()
        await expect(page.get_by_role('heading',name='Periksa perpindahan',exact=True)).to_be_visible()
        await expect(page.locator('[data-kod-isi]')).to_contain_text('Catatan kepemilikan pelanggan akan dibuat')
        async with pg() as db:
            assert not await db.scalar(select(Jasa.id).where(Jasa.pelanggan_id==pid))
            assert not await db.scalar(select(Peristiwa.id).where(Peristiwa.jenis==s.OP))
            assert (await db.get(FinishedGoodsStock,world['source'])).jumlah_karung==100
        await page.get_by_role('button',name='Ubah isian',exact=True).click()
        await expect(combo).to_have_value('Pelanggan pilihan 41')
        await combo.fill('Nama bebas bukan pilihan');await expect(page.get_by_role('option')).to_have_count(0)
        assert not await combo.evaluate('(e)=>e.checkValidity()')
        await combo.fill('');assert not await combo.evaluate('(e)=>e.checkValidity()')
        await expect(page.get_by_role('option').first).to_be_visible()
        await combo.press('Escape');await expect(combo).to_have_attribute('aria-expanded','false')
        await page.get_by_role('button',name='Buka daftar pemilik tujuan').click()
        await expect(combo).to_have_attribute('aria-expanded','true')
        await expect(page.locator('input[name=quantity]')).to_have_value('10')
        await combo.fill('Pelanggan pilihan 41');await page.get_by_role('option',name='Pelanggan pilihan 41',exact=True).click()
        assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
        await page.screenshot(path=str(tmp_path/f'customer-picker-{width}.png'),full_page=True)
        await page.get_by_role('button',name='Periksa perpindahan',exact=True).click()
        await page.get_by_role('checkbox').check();await page.get_by_role('button',name='Konfirmasi pindah kepemilikan',exact=True).click()
        await expect(page.locator('[data-kod-status]')).to_contain_text('Kepemilikan dipindahkan')
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(Jasa).where(Jasa.pelanggan_id==pid))==1
        assert (await db.get(FinishedGoodsStock,world['source'])).jumlah_karung==90

async def test_dropdown_respons_lama_gagal_coba_lagi_tanpa_simpan(pg,world,monkeypatch):
    async with pg() as db:
        db.add_all([Pelanggan(nama_pelanggan=x) for x in ['Pelanggan Lambat','Pelanggan Cepat','Pelanggan Pulih']]);await db.commit()
    async with await _klien(pg,peran='admin') as c:
      request=c.request;entered=asyncio.Event();release=asyncio.Event();failed=False
      async def delayed(method,url,*a,**k):
        nonlocal failed
        parts=urlsplit(str(url));q=parse_qs(parts.query).get('q',[''])[0]
        if parts.path.endswith('/pelanggan'):
            if q=='Lambat':entered.set();await release.wait()
            if q=='Pulih' and not failed:
                failed=True;return httpx.Response(503,json={'detail':'Fixture pembacaan sementara gagal'})
        return await request(method,url,*a,**k)
      monkeypatch.setattr(c,'request',delayed)
      async with browser(c,390) as page:
       try:
        await page.goto(f'https://uji/stok/sumber/barang/{world["source"]}?tindakan=pindah')
        combo=page.get_by_role('combobox',name='Pemilik tujuan')
        await page.locator('input[name=quantity]').fill('12');await page.locator('textarea').fill('Draf utuh')
        await combo.fill('Lambat');await asyncio.wait_for(entered.wait(),5)
        await combo.fill('Cepat');await expect(page.get_by_role('option',name='Pelanggan Cepat',exact=True)).to_be_visible()
        release.set();await expect(page.get_by_role('option',name='Pelanggan Lambat',exact=True)).to_have_count(0)
        await expect(combo).to_be_focused();await combo.fill('Pulih')
        await expect(page.get_by_role('status').filter(has_text='Daftar pelanggan gagal dimuat')).to_be_visible()
        await page.get_by_role('button',name='Coba lagi',exact=True).click()
        await expect(page.get_by_role('option',name='Pelanggan Pulih',exact=True)).to_be_visible()
        await expect(page.locator('input[name=quantity]')).to_have_value('12');await expect(page.locator('textarea')).to_have_value('Draf utuh')
       finally:release.set()
    async with pg() as db:
        assert not await db.scalar(select(Peristiwa.id).where(Peristiwa.jenis==s.OP))

async def test_mengetik_membuang_pagination_lama_sebelum_debounce(pg,world):
    async with pg() as db:
        db.add_all([Pelanggan(nama_pelanggan=f'Pagination lama {i:02}') for i in range(25)])
        db.add(Pelanggan(nama_pelanggan='Tujuan baru'));await db.commit()
    async with await _klien(pg,peran='admin') as c:
      async with browser(c,390) as page:
        await page.goto(f'https://uji/stok/sumber/barang/{world["source"]}?tindakan=pindah')
        combo=page.get_by_role('combobox',name='Pemilik tujuan');await combo.fill('Pagination lama')
        await expect(page.get_by_role('button',name='Tampilkan pelanggan berikutnya')).to_be_visible()
        # Dispatch and inspect in one JS turn, before any debounce timer.
        assert await combo.evaluate("""n=>{n.value='Tujuan baru';n.dispatchEvent(new Event('input',{bubbles:true}));return !n.closest('.kod-picker').querySelector('.kod-picker-footer button')}""")
        await expect(page.get_by_role('option',name='Tujuan baru',exact=True)).to_be_visible()
        await expect(page.get_by_role('option').filter(has_text='Pagination lama')).to_have_count(0)

async def test_respons_simpan_putus_tidak_menggandakan_pelanggan_atau_stok(pg,world):
    from playwright.async_api import async_playwright
    from tests.profil_browser import mesin,konteks
    from tests.pg.test_kepemilikan_broken_browser import server
    async with pg() as db:
        p=Pelanggan(nama_pelanggan='Tujuan respons putus');db.add(p);await db.commit();pid=p.id
    async with await _klien(pg,peran='admin') as c:
      async with server() as (origin,state):
       async with async_playwright() as pw:
        engine=await mesin(pw).launch();context=await engine.new_context(**konteks(pw,390,900),service_workers='allow')
        await context.add_cookies([dict(name=x.name,value=x.value,url=origin) for x in c.cookies.jar]);page=await context.new_page()
        try:
            await page.goto(f'{origin}/stok/sumber/barang/{world["source"]}?tindakan=pindah')
            await page.get_by_role('combobox',name='Pemilik tujuan').fill('Tujuan respons putus')
            await page.get_by_role('option',name='Tujuan respons putus',exact=True).click()
            await page.locator('input[name=quantity]').fill('10')
            await page.get_by_role('button',name='Periksa perpindahan',exact=True).click()
            await page.get_by_role('checkbox').check();state['drop_reply']=True
            await page.get_by_role('button',name='Konfirmasi pindah kepemilikan',exact=True).evaluate('(b)=>{b.click();b.click();}')
            await expect(page.get_by_role('button',name='Periksa status simpan',exact=True)).to_be_visible()
            await page.get_by_role('button',name='Periksa status simpan',exact=True).click()
            await expect(page.locator('[data-kod-status]')).to_contain_text('Kepemilikan dipindahkan')
            assert len([x for x in state['calls'] if x[0]=='POST' and x[1].endswith('/simpan')])==1
        finally:await context.close();await engine.close()
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(Jasa).where(Jasa.pelanggan_id==pid))==1
        assert await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis==s.OP))==1
        assert (await db.get(FinishedGoodsStock,world['source'])).jumlah_karung==90

async def test_PWA_draf_lama_upgrade_dan_rollback_writer_off(pg,world,monkeypatch,tmp_path):
    """Normal worker/cache on HTTP; old UI/writer, lifecycle reader retained."""
    import subprocess,hashlib,json
    from starlette.responses import Response
    from playwright.async_api import async_playwright
    from tests.profil_browser import mesin,konteks
    from tests.pg.test_kepemilikan_pelanggan import baseline_detail
    from tests.pg.test_kepemilikan_broken_browser import server
    from app.web import kepemilikan_detail as routes,tampilan
    from app import main
    from app.services import jasa
    base='03055fefe0fe14753ac7ffdd3780c26395ecb2bf'
    assets={name:subprocess.check_output(['git','show',base+':app/web/static/'+name])
            for name in ('kepemilikan-detail.js','kepemilikan-detail.css')}
    original_app=main.app;current_service=routes.s;old_service=baseline_detail()
    async def versioned(scope,receive,send):
        if scope['type']=='http':
            name=scope['path'].removeprefix('/static/')
            if name in assets and b'picker-before' in scope['query_string']:
                await Response(assets[name],media_type='text/css' if name.endswith('.css') else 'application/javascript',
                    headers={'Cache-Control':'public, max-age=31536000, immutable'})(scope,receive,send)
                return
        await original_app(scope,receive,send)
    monkeypatch.setattr(main,'app',versioned)
    def stage(name):
        monkeypatch.setitem(tampilan.templates.env.globals,'VERSI','604-picker-'+name)
        monkeypatch.setattr(routes,'s',old_service if name=='before' else current_service)
    async with pg() as db:
        p=Pelanggan(nama_pelanggan='Tujuan PWA tanpa pesanan');db.add(p);await db.commit();pid=p.id
    evidence=[]
    async with await _klien(pg,peran='admin') as own:
      async with server() as (origin,state):
       async with async_playwright() as pw:
        engine=await mesin(pw).launch();context=await engine.new_context(**konteks(pw,390,900),service_workers='allow')
        await context.add_cookies([dict(name=c.name,value=c.value,url=origin) for c in own.cookies.jar])
        page=await context.new_page();path=f'/stok/sumber/barang/{world["source"]}?tindakan=pindah'
        try:
            stage('before');assert (await page.goto(origin+path,wait_until='load')).status==200
            await page.evaluate('()=>navigator.serviceWorker.ready.then(()=>true)')
            await page.wait_for_function('()=>!!navigator.serviceWorker.controller')
            await page.get_by_label('Cari pelanggan tujuan').fill('Pelanggan B')
            await page.get_by_role('button',name='Cari pelanggan',exact=True).click()
            await expect(page.locator('select[name=destination] option[value="jasa:'+str(world['owners'][2])+'"]').first).to_have_count(1)
            await page.locator('select[name=destination]').select_option('jasa:'+str(world['owners'][2]))
            await page.locator('input[name=quantity]').fill('10');await page.locator('textarea').fill('Draf sebelum upgrade')
            stage('after');await page.reload(wait_until='load')
            combo=page.get_by_role('combobox',name='Pemilik tujuan')
            await expect(combo).to_have_value(__import__('re').compile('Pelanggan B'))
            await expect(page.locator('input[name=quantity]')).to_have_value('10')
            await expect(page.locator('textarea')).to_have_value('Draf sebelum upgrade')
            await combo.fill('Tujuan PWA tanpa pesanan')
            await page.get_by_role('option',name='Tujuan PWA tanpa pesanan',exact=True).click()
            await page.get_by_role('button',name='Periksa perpindahan',exact=True).click()
            await page.get_by_role('checkbox').check();state['drop_reply']=True
            await page.get_by_role('button',name='Konfirmasi pindah kepemilikan',exact=True).click()
            await expect(page.get_by_role('button',name='Periksa status simpan',exact=True)).to_be_visible()
            # Rollback switches UI and the old ownership handler, retaining
            # only lifecycle compatibility for records already committed.
            stage('before');await page.reload(wait_until='load')
            script=await page.locator('script[src*="kepemilikan-detail.js"]').get_attribute('src')
            assert 'picker-before' in script
            response=await context.request.get(origin+script)
            assert await response.body()==assets['kepemilikan-detail.js']
            await page.get_by_role('button',name='Periksa status simpan',exact=True).click()
            await expect(page.locator('[data-kod-status]')).to_contain_text('Kepemilikan dipindahkan')
            stage('after');await page.reload(wait_until='load')
            await expect(page.get_by_role('combobox',name='Pemilik tujuan')).to_be_visible()
            assert len([c for c in state['calls'] if c[0]=='POST' and c[1].endswith('/simpan')])==1
            assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
            await page.screenshot(path=str(tmp_path/'picker-PWA-upgrade-390.png'),full_page=True)
            evidence.append(dict(normal_worker=True,browser_interception=False,user_cache_cleared=False,
                old_draft_preserved=True,lost_reply_status_after_old_writer_rollback=True,one_save=True,
                old_JS_sha256=hashlib.sha256(assets['kepemilikan-detail.js']).hexdigest(),
                rollback_kind='UI/writer-off; lifecycle compatibility retained; not image rollback'))
        finally:
            (tmp_path/'picker-PWA.json').write_text(json.dumps(evidence,indent=2))
            await context.close();await engine.close()
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(Jasa).where(Jasa.pelanggan_id==pid))==1
        order=await db.scalar(select(Jasa).where(Jasa.pelanggan_id==pid))
        assert await jasa.pernah_ada_barang(db,order.id)
        assert not (await jasa.boleh_ditutup(db,order.id))[0]
        assert (await db.get(FinishedGoodsStock,world['source'])).jumlah_karung==90
