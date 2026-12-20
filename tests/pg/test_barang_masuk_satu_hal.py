"""Unified incoming UI delta only, real app/PG18.6/WebKit; no live fixture."""
import os,json,uuid
from pathlib import Path
from bs4 import BeautifulSoup
from sqlalchemy import select
import pytest
from hmu_core import Perusahaan,ProdukAplikasiPerusahaan as CP,IntegrasiProdukPerusahaan as CI
from hmu_identitas.produk import INTEGRASI
from app.services import barang_masuk_daftar as reader
from tests.pg.test_konsolidasi_pekerjaan import lengkap,stok_lengkap,sosoh_jasa
from tests.pg.test_tiket_antrean_produksi import _klien
from tests.pg.test_barang_masuk_pencarian import seed
from tests.pg.test_barang_masuk_bertahap_browser import peramban
from playwright.async_api import expect

pytestmark=pytest.mark.asyncio

@pytest.fixture(autouse=True)
def fixture_space(monkeypatch):
    if not os.environ.get('HMU_COMPANY_ID'):
        monkeypatch.setenv('HMU_COMPANY_ID','141')
        monkeypatch.setenv('HMU_RUANG_DATA',str(uuid.uuid4()))
        monkeypatch.setenv('HMU_SESI_LAMA_SAMPAI','0')
async def mode(pg,enabled):
    cid=int(os.environ['HMU_COMPANY_ID'])
    async with pg() as db:
        db.add_all([Perusahaan(id=cid,kode='fixture-own',nama='Perusahaan fixture'),Perusahaan(id=cid+10,kode='fixture-foreign',nama='Perusahaan asing fixture')])
        await db.flush()
        for co in (cid,cid+10):
            db.add_all([CP(company_id=co,produk=k,aktif=True,warisan=True) for k in ('padiflow','teraflow')])
            db.add(CI(company_id=co,kode=INTEGRASI,aktif=enabled if co==cid else not enabled))
        from hmu_core import LokasiPabrik,PenempatanGudang,Warehouse
        site=LokasiPabrik(company_id=cid,kode='fixture-site',nama='Lokasi fixture');db.add(site);await db.flush()
        for wid in await db.scalars(select(Warehouse.id)):
            db.add(PenempatanGudang(company_id=cid,lokasi_pabrik_id=site.id,warehouse_id=wid))
        await db.flush()
        from app.models import SetelanPabrik
        from hmu_identitas.ruang_data import RuangData
        ruang=RuangData.lingkungan(wajib=True)
        value=json.dumps({**ruang.klaim(),'sesi_lama_sampai':ruang.sesi_lama_sampai})
        row=await db.get(SetelanPabrik,'ruang_data_perusahaan')
        if row is None:db.add(SetelanPabrik(kunci='ruang_data_perusahaan',nilai=value))
        else:row.nilai=value
        await db.commit()
    return cid
def soup(r):assert r.status_code==200,r.text[-1000:];return BeautifulSoup(r.text,'html.parser')
async def fingerprint(pg):
    from tests.pg.test_masuk_detail_timbang import sidik
    async with pg() as db:
        return await sidik(db)

async def test_mode_local_and_metadata_failure_not_standalone(pg,lengkap,monkeypatch):
    cid=await mode(pg,False)
    from app.web.barang_masuk_mode import terintegrasi
    async with pg() as db:
        assert await terintegrasi(db) is False
        row=await db.get(CI,(cid,INTEGRASI));row.aktif=True;await db.commit()
        assert await terintegrasi(db) is True
        (await db.get(CP,(cid,'teraflow'))).aktif=False;await db.commit()
        from hmu_identitas.produk import ProdukDitolak
        with pytest.raises(ProdukDitolak):await terintegrasi(db)
    async with await _klien(pg,role='admin') as c:
        r=await c.get('/barang-masuk');assert r.status_code==503
        assert 'Daftar penerimaan gagal dimuat' in r.text and 'data-bm-pending' not in r.text

async def test_standalone_no_pending_builder_or_global_queue(pg,lengkap,monkeypatch):
    await mode(pg,False)
    ids=await seed(pg,12)
    def forbidden(*a,**k):raise AssertionError('pending reader invoked in standalone')
    monkeypatch.setattr(reader,'dasar_belum',forbidden)
    from app.services import berjalan
    monkeypatch.setattr(berjalan,'untuk',forbidden)
    before=await fingerprint(pg)
    async with await _klien(pg,role='admin') as c:
        # Take baseline after fixture login account creation.
        before=await fingerprint(pg)
        r=await c.get('/barang-masuk?status=belum&halaman=2&cari=TB-CARI&company_id='+str(int(os.environ['HMU_COMPANY_ID'])+10))
        h=soup(r)
        assert not h.select('[data-bm-pending]') and len(h.select('.masuk-baris'))==12
        assert 'Belum diterima' not in h.get_text()
        assert [x.get_text(strip=True) for x in h.select('nav[aria-label="Bagian Barang Masuk"] a')]==['Diterima','Retur ke Supplier']
        assert h.select_one('[data-bm-page]')['data-bm-status']=='diterima'
        assert before==await fingerprint(pg)

@pytest.mark.parametrize('role,wh,expected',[('admin',None,5),('operator','g1',2),('operator','g2',1)])
async def test_integrated_sections_scope_old_urls_and_empty(pg,lengkap,role,wh,expected):
    await mode(pg,True)
    async with await _klien(pg,role=role,gudang_id=lengkap['gudang'].get(wh)) as c:
        for q in ('','?status=belum','?status=diterima','?tab=belum'):
            h=soup(await c.get('/barang-masuk'+q))
            assert len(h.select('[data-bm-pending] [data-bm-ticket]'))==expected
            assert h.select('[data-bm-received]') and 'Belum diterima' not in h.get_text()
        h=soup(await c.get('/barang-masuk?cari=TidakAdaFixture'))
        assert not h.select('[data-bm-pending]')
        assert 'Tidak ada penerimaan yang cocok' in h.get_text()

@pytest.mark.parametrize('width',[390,1280])
async def test_browser_received_temporary_pending_filter_back_and_nojs(pg,lengkap,width):
    await mode(pg,True)
    from app.models import PkPurchaseBatch,Supplier,User
    from app.database import now_local
    tid=lengkap['tiket']['BERAS_PK']
    async with pg() as db:
        sid=await db.scalar(select(Supplier.id).order_by(Supplier.id))
        if sid is None:
            supplier=Supplier(nama_supplier='Pemasok sementara fixture');db.add(supplier);await db.flush();sid=supplier.id
        uid=await db.scalar(select(User.id).order_by(User.id))
        db.add(PkPurchaseBatch(kode_batch='PK-TEMP-UI',supplier_id=sid,berat_total_kg=9750,jenis_pk='ks',tanggal_pembelian=now_local().date(),waktu_pembelian=now_local(),input_by=uid,status_batch='baru',timbangan_transaksi_id=tid,sumber_berat='perkiraan'))
        await db.commit()
    # Native writer/stock-reconciliation oracle is reused, not reexecuted:
    # this seed is only the post-write UI state under test.
    async with await _klien(pg,role='admin') as c:
        before=await fingerprint(pg)
        async with peramban(c,width) as (page,transport):
            import tests.pg.test_barang_masuk_bertahap_browser as bridge
            await page.goto(bridge.BASE+'/barang-masuk?status=belum')
            await expect(page.locator('[data-bm-received] .masuk-baris[data-bm-ticket="'+str(tid)+'"]')).to_be_visible()
            await expect(page.locator('[data-bm-received]')).to_contain_text('Belum final')
            assert await page.locator('[data-bm-pending] [data-bm-ticket="'+str(tid)+'"]').count()==0
            assert await page.get_by_text('Belum diterima',exact=True).count()==0
            initial=Path(os.environ['INCOMING_UI_EVIDENCE']);initial.mkdir(parents=True,exist_ok=True)
            await page.screenshot(path=str(initial/('two-sections-'+str(width)+'.png')),full_page=True)
            ids=await page.locator('[data-bm-pending] [data-bm-ticket]').evaluate_all('(xs)=>xs.map(x=>x.dataset.bmTicket)')
            assert len(ids)==4 and len(set(ids))==4
            await page.get_by_role('searchbox').fill('TRX-391-BERAS_PK')
            await page.get_by_role('button',name='Cari',exact=True).click()
            await expect(page.locator('[data-bm-pending]')).to_have_count(0)
            await expect(page.locator('[data-bm-received] .masuk-baris')).to_have_count(1)
            assert await page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            await page.locator('[data-bm-received] .masuk-baris').click()
            await page.wait_for_url('**/barang-masuk/'+str(tid)+'?**')
            await page.go_back()
            await expect(page.locator('[data-bm-received] .masuk-baris')).to_have_count(1)
            await page.reload()
            await expect(page.locator('[data-bm-received]')).to_contain_text('Belum final')
            await page.emulate_media(media='print')
            assert await page.locator('[data-bm-received]').is_visible()
            await page.emulate_media(media='screen')
            out=Path(os.environ['INCOMING_UI_EVIDENCE']);out.mkdir(parents=True,exist_ok=True)
            await page.screenshot(path=str(out/('received-'+str(width)+'.png')),full_page=True)
            assert not transport['errors'] and all(x=='/monitoring/aktivitas' for x in transport['posts'])
        # no-JS source is the same native GET, not a separate reader.
        h=soup(await c.get('/barang-masuk?status=belum'))
        assert len(h.select('[data-bm-received] .masuk-baris'))==1 and len(h.select('[data-bm-pending] [data-bm-ticket]'))==4
        assert before==await fingerprint(pg)


async def test_ui_pending_to_received_once_and_native_fallback(pg,lengkap):
    await mode(pg,True)
    tid=lengkap['tiket']['GABAH_KERING']
    from tests.pg.formulir import cap_formulir
    from app.models import PurchaseBatch
    from sqlalchemy import func
    async with await _klien(pg,role='operator',gudang_id=lengkap['gudang']['g1']) as c:
        async with peramban(c,390) as (page,transport):
            import tests.pg.test_barang_masuk_bertahap_browser as bridge
            await page.goto(bridge.BASE+'/barang-masuk')
            entry=page.locator('[data-bm-pending] [data-bm-ticket="'+str(tid)+'"]')
            await expect(entry).to_be_visible()
            # Existing card uses native details; expand before using its link.
            summary=entry.locator('summary')
            if await summary.count() and await entry.get_attribute('open') is None:
                await summary.click()
            link=entry.get_by_role('link',name='Detail tiket & penerimaan',exact=True)
            await link.click()
            await expect(page.locator('[data-bm-detail-shell] [data-formulir] form')).to_be_visible()
            form=page.locator('[data-bm-detail-shell] [data-formulir] form')
            await form.locator('[name=warehouse_id]').select_option(str(lengkap['gudang']['g1']))
            await form.locator('[name=tujuan]').select_option('tumpuk')
            await form.get_by_role('button',name='Terima ke tujuan',exact=True).click()
            await expect(page.get_by_role('heading',name='Penerimaan sudah tercatat',exact=True)).to_be_visible()
            assert sum(p=='/api/actions/gabah-masuk' for p in transport['posts'])==1
            await page.goto(bridge.BASE+'/barang-masuk')
            await expect(page.locator('[data-bm-pending] [data-bm-ticket="'+str(tid)+'"]')).to_have_count(0)
            await expect(page.locator('[data-bm-received] .masuk-baris[data-bm-ticket="'+str(tid)+'"]')).to_have_count(1)
            await page.reload()
            await expect(page.locator('[data-bm-received] .masuk-baris[data-bm-ticket="'+str(tid)+'"]')).to_have_count(1)
            assert sum(p=='/api/actions/gabah-masuk' for p in transport['posts'])==1
            # Real WebKit context without JS: supported explicit native link.
            context=await page.context.browser.new_context(java_script_enabled=False,viewport={'width':390,'height':844})
            await context.add_cookies(await page.context.cookies())
            async def native_route(route):
                from urllib.parse import urlsplit
                u=urlsplit(route.request.url)
                if u.netloc!=urlsplit(bridge.BASE).netloc:
                    await route.abort();return
                h=await route.request.all_headers()
                r=await c.get(u.path+('?' + u.query if u.query else ''),headers={k:v for k,v in h.items() if k in {'sec-fetch-mode','sec-fetch-dest','sec-fetch-site','sec-fetch-user'}})
                await route.fulfill(status=r.status_code,body=r.content,headers={k:v for k,v in r.headers.items() if k.lower() not in {'content-length','content-encoding','transfer-encoding','set-cookie'}})
            await context.route('**/*',native_route)
            nojs=await context.new_page()
            await nojs.goto(bridge.BASE+'/barang-masuk?status=belum')
            await nojs.get_by_role('link',name='Buka daftar tanpa JavaScript',exact=True).click()
            await expect(nojs.locator('[data-bm-received] .masuk-baris[data-bm-ticket="'+str(tid)+'"]')).to_be_visible()
            assert await nojs.locator('[data-bm-pending] [data-bm-ticket="'+str(tid)+'"]').count()==0
            await context.close()
            assert not transport['errors']
        async with pg() as db:
            assert await db.scalar(select(func.count()).select_from(PurchaseBatch).where(PurchaseBatch.timbangan_transaksi_id==tid))==1

async def test_two_pagers_old_pending_page_filter_and_read_failure(pg,lengkap,monkeypatch):
    await mode(pg,True)
    await seed(pg,27)
    from tests.pg.test_tiket_antrean_produksi import _tiket
    async with pg() as db:
        for i in range(27):await _tiket(db,'PAGE-PENDING-'+str(i).zfill(3),'GABAH_KERING')
        await db.commit()
    original=reader.daftar
    calls=[]
    async def tracked(db,**kw):
        calls.append(dict(status=kw['status'],batas=kw.get('batas'),hitung_menunggu=kw.get('hitung_menunggu',True)))
        return await original(db,**kw)
    monkeypatch.setattr(reader,'daftar',tracked)
    async with await _klien(pg,role='admin') as c:
        before=await fingerprint(pg)
        h=soup(await c.get('/barang-masuk?status=belum&halaman=2&batas=10'))
        assert len(h.select('[data-bm-pending] [data-bm-ticket]'))==10
        assert len(h.select('[data-bm-received] .masuk-baris'))==10
        assert h.select_one('[data-bm-page]')['data-bm-page-number']=='1'
        assert 'Halaman 2' in h.select_one('[data-bm-pending]').get_text()
        assert calls==[dict(status='diterima',batas='10',hitung_menunggu=False),dict(status='belum',batas='10',hitung_menunggu=True)]
        assert all('halaman_menunggu=' in x['href'] for x in h.select('[data-bm-pending] nav a'))
        h=soup(await c.get('/barang-masuk?status=diterima&halaman=2&halaman_menunggu=3&batas=10&cari=PAGE-PENDING'))
        assert len(h.select('[data-bm-pending] [data-bm-ticket]'))==7
        assert not h.select('[data-bm-received] .masuk-baris')
        assert 'Halaman 3' in h.select_one('[data-bm-pending]').get_text()
        from sqlalchemy.exc import SQLAlchemyError
        async def unavailable(db,**kw):
            if kw['status']=='belum':raise SQLAlchemyError('synthetic pending failure')
            return await original(db,**kw)
        monkeypatch.setattr(reader,'daftar',unavailable)
        r=await c.get('/barang-masuk')
        assert r.status_code==503 and 'Daftar penerimaan gagal dimuat' in r.text
        assert 'Tidak ada penerimaan yang cocok' not in r.text and 'Belum ada penerimaan' not in r.text
        err=BeautifulSoup(r.text,'html.parser')
        assert all(x.has_attr('disabled') for x in err.select('[data-bm-cetak],[data-lk-cetak]'))
        assert before==await fingerprint(pg)

async def test_foreign_session_denied_before_reader(pg,lengkap,monkeypatch):
    cid=await mode(pg,True)
    from app.web import security
    from hmu_identitas.model import Akun
    async with await _klien(pg,role='admin') as c:
        async with pg() as db:a=await db.scalar(select(Akun).order_by(Akun.id.desc()))
        with monkeypatch.context() as m:
            m.setenv('HMU_COMPANY_ID',str(cid+10))
            m.setenv('HMU_RUANG_DATA',str(uuid.uuid4()))
            foreign=security.buat_token(a)
        def forbidden(*a,**kw):raise AssertionError('foreign cookie reached incoming reader')
        monkeypatch.setattr(reader,'daftar',forbidden)
        r=await c.get('/barang-masuk',headers={'Cookie':security.NAMA_COOKIE+'='+foreign})
        assert r.status_code in (303,401,403)
        if r.status_code==303:assert r.headers['location'].startswith('/masuk')

@pytest.mark.parametrize('integrated',[False,True])
async def test_browser_print_both_sections_and_standalone(pg,lengkap,integrated):
    await mode(pg,integrated)
    await seed(pg,1)
    async with await _klien(pg,role='admin') as c:
        before=await fingerprint(pg)
        async with peramban(c,1280) as (page,transport):
            import tests.pg.test_barang_masuk_bertahap_browser as bridge
            await page.goto(bridge.BASE+'/barang-masuk')
            await expect(page.locator('[data-bm-received] .masuk-baris')).to_have_count(1)
            await expect(page.locator('.bm-jumlah')).to_contain_text('1 diterima')
            await expect(page.locator('[data-bm-pending]')).to_have_count(1 if integrated else 0)
            await page.emulate_media(media='print')
            assert await page.locator('[data-bm-received]').is_visible()
            if integrated:assert await page.locator('[data-bm-pending]').is_visible()
            await page.emulate_media(media='screen')
            assert not transport['errors']
            assert all(x=='/monitoring/aktivitas' for x in transport['posts'])
        assert before==await fingerprint(pg)
