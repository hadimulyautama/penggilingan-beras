"""Urgent threshold: real server/API/UI; owned synthetic PG only."""
import asyncio,json,os
from decimal import Decimal as D
from pathlib import Path
from uuid import uuid4
import pytest
from sqlalchemy import select,text,func
from app.models import User,OutgoingRecord,OutgoingItem,ActivityLog
from app.services import barang_keluar as bk
from app.services import pemeriksaan_pengiriman as pv
from tests.pg.test_barang_keluar import gudang,_perintah,_stok,_tiket,_klien as legacy_client,_bekatul_curah,_pelanggan
from tests.pg.test_kiriman_pelanggan import _data,_buat,_muat,_tiket_armada
from tests.pg.formulir import cap_formulir
from tests.pg.jeda_writer_browser import browser
pytestmark=pytest.mark.asyncio

async def _klien(pg,uid,name,mode='admin'):
    # Existing legacy helper predates mandatory company membership; provide
    # real grants in this owned tenant rather than bypassing authorization.
    from hmu_core import IntegrasiProdukPerusahaan,Perusahaan,ProdukAplikasiPerusahaan,KeanggotaanPerusahaan,AksesProdukAnggota,LokasiPabrik,PenempatanGudang
    from app.models import SetelanPabrik,Warehouse
    from hmu_identitas.ruang_data import RuangData,KUNCI
    from app.models import ProduksiAkun
    async with pg() as db:account=await db.scalar(select(ProduksiAkun).where(ProduksiAkun.user_id==uid))
    if account:
        import httpx
        from app.main import app
        from app.web import security,csrf
        c=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://uji')
        c.cookies.set(security.NAMA_COOKIE,security.buat_token(account));c.cookies.set(csrf.NAMA_COOKIE,csrf.terbitkan_baru())
    else:c=await legacy_client(pg,uid,name,mode)
    company=int(os.environ['HMU_COMPANY_ID'])
    async with pg() as db:
        if not await db.get(Perusahaan,company):
            db.add(Perusahaan(id=company,kode='UJI-TIKET-'+str(company),nama='Perusahaan sintetis',aktif=True));await db.flush()
            db.add(ProdukAplikasiPerusahaan(company_id=company,produk='padiflow',aktif=True,warisan=False))
            # Kewajiban tiket hanya berlaku saat integrasi aktif.
            db.add(ProdukAplikasiPerusahaan(company_id=company,produk='teraflow',aktif=True,warisan=False))
            db.add(IntegrasiProdukPerusahaan(company_id=company,kode='padiflow_teraflow',aktif=True))
        if not await db.get(SetelanPabrik,KUNCI):
            site=LokasiPabrik(company_id=company,kode='uji-tiket',nama='Lokasi sintetis');db.add(site);await db.flush()
            for wid in await db.scalars(select(Warehouse.id)):db.add(PenempatanGudang(warehouse_id=wid,company_id=company,lokasi_pabrik_id=site.id))
            await db.flush()
            db.add(SetelanPabrik(kunci=KUNCI,nilai=json.dumps(RuangData.lingkungan().klaim())))
        if not await db.scalar(select(KeanggotaanPerusahaan.id).where(KeanggotaanPerusahaan.company_id==company,KeanggotaanPerusahaan.user_id==uid)):
            db.add(KeanggotaanPerusahaan(company_id=company,user_id=uid,peran=mode,aktif=True));await db.flush()
            db.add(AksesProdukAnggota(company_id=company,user_id=uid,produk='padiflow',peran=mode,aktif=True))
        await db.commit()
    return c

async def loaded(pg,g,kg):
    await _bekatul_curah(pg,g,3000);pid=await _pelanggan(pg,'Pembeli uji ambang')
    async with pg() as db:
        r=await bk.buat_perintah(db,user=await db.get(User,g['adm']),pelanggan_id=pid,
            baris=[bk.BarisPerintah(tipe='byproduct_curah',jenis='bekatul',berat_kg=float(kg))])
        await bk.muat_semua(db,user=await db.get(User,g['op']),rec_id=r.rec.id)
        return r
async def snapshot(pg):
    async with pg() as db:
        result={}
        for t in ('outgoing_records','outgoing_items','activity_logs','notifications','finished_goods_stock','byproduct_stock','pengiriman_siklus_timbang','jejak_siklus_timbang'):
            # Only known synthetic fixture tables; no fallback to other databases.
            present=await db.scalar(text("SELECT to_regclass(:n)"),{'n':t})
            if present:result[t]=[dict(x) for x in (await db.execute(text('SELECT * FROM '+t+' ORDER BY 1'))).mappings()]
        return json.dumps(result,sort_keys=True,default=str)
async def post(c,r,**kw):
    return await c.post('/api/actions/verifikasi-keluar',json={'perintah':str(r.rec.id),**kw},headers={'X-CSRF-Token':cap_formulir(c)})
async def projection(pg,r):
    async with pg() as db:return await pv.baca(db,await db.get(OutgoingRecord,r.rec.id))

@pytest.mark.parametrize('kg', ['199.99','999.99','999.999','1000','1000.01'])
@pytest.mark.parametrize('ticket',[False,True])
async def test_exact_decimal_total_optional_or_required_no_extra_stock(pg,gudang,kg,ticket):
    r=await loaded(pg,gudang,kg);tid=await _tiket(pg,'KLR-THRESHOLD',barang=float(kg),pembeli='Pembeli uji ambang') if ticket else None
    async with pg() as db:canonical=(await db.get(OutgoingItem,r.baris[0].id)).berat_kg
    before=await snapshot(pg)
    async with await _klien(pg,gudang['adm'],'threshold-admin') as c:
        # Account creation is unrelated; snapshot only after the session exists.
        before=await snapshot(pg)
        choices=await c.get('/api/actions/timbang-keluar-aktif',params={'induk':str(r.rec.id)})
        assert choices.status_code==200
        if tid:assert str(tid) in [x['value'] for x in choices.json()]
        response=await post(c,r,**({'tiket':str(tid)} if tid else {}))
        if canonical>=1000 and not ticket:
            assert response.status_code==400 and '1.000 kg' in response.json()['detail'],response.text
            assert await snapshot(pg)==before
            d=await projection(pg,r);assert not d['boleh_manual'] and '1.000 kg' in d['halangan']
        else:
            assert response.status_code==200,response.text
            after=json.loads(await snapshot(pg));prior=json.loads(before)
            for key in ('outgoing_items','finished_goods_stock','byproduct_stock','pengiriman_siklus_timbang'):
                assert after.get(key)==prior.get(key)
            replay=await post(c,r,**({'tiket':str(tid)} if tid else {}));assert replay.status_code in (400,409)
            async with pg() as db:
                rec=await db.get(OutgoingRecord,r.rec.id);assert rec.status=='selesai' and rec.timbangan_transaksi_id==tid
                assert await db.scalar(select(func.count()).select_from(ActivityLog).where(ActivityLog.aksi=='barang_keluar_verifikasi'))==1
                assert float((await db.get(OutgoingItem,r.baris[0].id)).berat_kg)==float(canonical)

async def test_total_all_rows_and_recipients_not_one_row_and_valid_ticket_parallel(pg,gudang):
    rs=await _buat(pg,gudang,await _data(pg,gudang,(18,18)));await _muat(pg,gudang,rs)
    d=await projection(pg,rs[0]);assert d['total_aktual_kg']==1000 and not d['boleh_manual']
    async with await _klien(pg,gudang['adm'],'multi-admin') as c:
        before=await snapshot(pg)
        for r in rs:
            response=await post(c,r);assert response.status_code==400 and '1.000 kg' in response.json()['detail']
        assert await snapshot(pg)==before
        tid=await _tiket_armada(pg,gudang,rs,1000);stock=await _stok(pg,gudang)
        d=await projection(pg,rs[0]);assert d['boleh_manual']
        answers=await asyncio.gather(post(c,rs[0]),post(c,rs[1]))
        assert sorted(x.status_code for x in answers)==[200,400],[x.text for x in answers]
        assert await _stok(pg,gudang)==stock
        async with pg() as db:
            assert all(r.status=='selesai' for r in await db.scalars(select(OutgoingRecord)))
            assert await db.scalar(select(func.count()).select_from(ActivityLog).where(ActivityLog.aksi=='barang_keluar_verifikasi'))==2

@pytest.mark.parametrize('invalid',['masuk','terbuka','batal','absent','another_record','another_cycle'])
async def test_invalid_ticket_rejected_without_side_effect(pg,gudang,invalid):
    r=await loaded(pg,gudang,'1000')
    tid=await _tiket(pg,'KLR-INVALID',barang=1000)
    async with pg() as db:
        if invalid=='masuk':await db.execute(text("UPDATE timbangan_transaksi SET arah='MASUK' WHERE id=:id"),{'id':tid})
        elif invalid=='terbuka':await db.execute(text("UPDATE timbangan_transaksi SET status_tiket='TERBUKA' WHERE id=:id"),{'id':tid})
        elif invalid=='batal':await db.execute(text("UPDATE timbangan_transaksi SET status_transaksi='DIBATALKAN' WHERE id=:id"),{'id':tid})
        await db.commit()
    if invalid in ('another_record','another_cycle'):
        other=await _perintah(pg,gudang,karung=4,pembeli='Pengiriman lain')
        async with await _klien(pg,gudang['adm'],'cycle-fixture-grant'):pass
        async with pg() as db:
            if invalid=='another_record':
                (await db.get(OutgoingRecord,other.rec.id)).timbangan_transaksi_id=tid
            else:
                from app.models.siklus_timbang import SiklusTimbang
                from app.services.siklus_timbang import company
                db.add(SiklusTimbang(id=uuid4(),company_id=company(),perintah_id=other.rec.id,urutan=1,dibuat_oleh=gudang['op'],tiket_id=tid))
            await db.commit()
    if invalid=='absent':tid+=100000
    async with await _klien(pg,gudang['adm'],'invalid-admin') as c:
        before=await snapshot(pg);response=await post(c,r,tiket=str(tid))
        assert response.status_code==400,response.text;assert await snapshot(pg)==before

async def test_cycle_cannot_use_unbound_legacy_ticket(pg,gudang):
    from app.models.siklus_timbang import SiklusTimbang
    from app.services.siklus_timbang import company
    r=await loaded(pg,gudang,'1000');tid=await _tiket(pg,'KLR-UNBOUND',barang=1000)
    async with await _klien(pg,gudang['adm'],'cycle-fixture-grant'):pass
    async with pg() as db:
        db.add(SiklusTimbang(id=uuid4(),company_id=company(),perintah_id=r.rec.id,urutan=1,dibuat_oleh=gudang['op']));await db.commit()
    async with await _klien(pg,gudang['adm'],'cycle-admin') as c:
        before=await snapshot(pg);response=await post(c,r,tiket=str(tid))
        assert response.status_code==400 and 'siklus yang sama' in response.json()['detail']
        assert await snapshot(pg)==before

async def test_order_is_not_loaded_weight_and_stock_unchanged_after_verify(pg,gudang):
    r=await _perintah(pg,gudang,karung=80)
    async with pg() as db:
        await bk.catat_muatan(db,user=await db.get(User,gudang['op']),item_id=r.baris[0].id,jumlah_karung=39)
        await bk.selesai_muat(db,user=await db.get(User,gudang['op']),rec_id=r.rec.id,sebab='Hanya39karung tercatat dimuat, fixture')
    stock=await _stok(pg,gudang);d=await projection(pg,r);assert d['total_aktual_kg']==975 and d['boleh_manual']
    async with await _klien(pg,gudang['adm'],'actual-admin') as c:assert (await post(c,r)).status_code==200
    assert await _stok(pg,gudang)==stock

async def test_permissions_csrf_and_foreign_company_session_never_mutate(pg,gudang,monkeypatch):
    from app.web import security
    r=await loaded(pg,gudang,'1000')
    async with await _klien(pg,gudang['op'],'op-threshold',mode='operator') as c:
        before=await snapshot(pg);assert (await post(c,r)).status_code==403;assert await snapshot(pg)==before
    async with await _klien(pg,gudang['adm'],'csrf-threshold') as c:
        before=await snapshot(pg);assert (await c.post('/api/actions/verifikasi-keluar',json={'perintah':str(r.rec.id)})).status_code==403;assert await snapshot(pg)==before
    original=security.klaim_sesi
    with monkeypatch.context() as m:
        m.setattr(security,'klaim_sesi',lambda:{**original(),'company_id':999999})
        c=await _klien(pg,gudang['adm'],'foreign-threshold')
    async with c:
        before=await snapshot(pg);response=await post(c,r);assert response.status_code in (401,403),response.text;assert await snapshot(pg)==before

@pytest.mark.skipif(os.getenv('UJI_JEDA_BROWSER')!='1',reason='Explicit private browser')
@pytest.mark.parametrize('width',[390,1280])
async def test_admin_existing_verification_ui_required_then_valid_ticket(pg,gudang,width):
    from playwright.async_api import expect
    r=await loaded(pg,gudang,'1000');rid=r.rec.id;stock=await _stok(pg,gudang)
    async with await _klien(pg,gudang['adm'],'browser-threshold-'+str(width)) as c:
        async with browser(c,width) as page:
            page.set_default_timeout(10000)
            await page.goto(page.fixture_base+'/verifikasi-pengiriman?perintah='+str(rid),wait_until='domcontentloaded')
            await expect(page.get_by_role('button',name='Periksa verifikasi manual',exact=True)).to_be_disabled()
            await expect(page.locator('[data-verifikasi-pengiriman]')).to_contain_text('1.000 kg wajib ditautkan')
            before=await snapshot(pg);assert (await post(c,r)).status_code==400;assert await snapshot(pg)==before
            out=Path(os.environ['BUKTI_JEDA_WRITER']);out.mkdir(parents=True,exist_ok=True)
            await page.screenshot(path=str(out/f'required-blocked-{width}.png'),full_page=True)
            tid=await _tiket(pg,'KLR-UI-'+str(width),barang=1000,pembeli='Pembeli uji ambang')
            await page.goto(page.fixture_base+'/pekerjaan?buka=pilih_tiket_armada&nilai='+str(rid),wait_until='domcontentloaded')
            dialog=page.locator('#lembar')
            await expect(dialog.locator('[data-name="perintah"]')).to_have_value(str(rid))
            await dialog.locator('#f_tiket_armada').select_option(str(tid))
            await dialog.locator('#simpan').click()
            await expect(dialog).not_to_be_visible()
            await page.goto(page.fixture_base+'/verifikasi-pengiriman?perintah='+str(rid),wait_until='domcontentloaded')
            await page.get_by_role('button',name='Periksa verifikasi manual',exact=True).click()
            await page.get_by_role('button',name='Verifikasi seluruh kiriman',exact=True).click()
            await expect(page.locator('.sp-status dd').last).to_have_text('Pengiriman terverifikasi')
            assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
            await page.screenshot(path=str(out/f'required-verified-{width}.png'),full_page=True)
            (out/f'required-ui-{width}.json').write_text(json.dumps(dict(engine='WebKit',width=width,total_kg=1000,without_ticket='blocked_before_write',valid_ticket='verified',stock_unchanged=True,synthetic_only=True)))
    assert await _stok(pg,gudang)==stock

@pytest.mark.parametrize('kind',['masuk','used'])
async def test_optional_small_ticket_still_must_be_valid(pg,gudang,kind):
    r=await loaded(pg,gudang,'100');tid=await _tiket(pg,'KLR-OPTIONAL',arah='MASUK' if kind=='masuk' else 'KELUAR',barang=100)
    if kind=='used':
        other=await _perintah(pg,gudang,karung=1,pembeli='Pemilik tautan sah')
        async with pg() as db:(await db.get(OutgoingRecord,other.rec.id)).timbangan_transaksi_id=tid;await db.commit()
    async with await _klien(pg,gudang['adm'],'optional-invalid') as c:
        before=await snapshot(pg);response=await post(c,r,tiket=str(tid))
        assert response.status_code==400,response.text;assert await snapshot(pg)==before

from tests.pg.test_stok_produk_jasa import sosoh_jasa
async def test_quick_loose16_stays_local25_to9_and_no_double_cut(pg,sosoh_jasa):
    from tests.pg.test_beras_curah_keluar import siapkan,pesan,saldo
    from tests.pg.test_keluar_cepat import payload
    g=sosoh_jasa;sku,std,_=await siapkan(pg,g);r=await pesan(pg,g,sku,std)
    assert await saldo(pg,sku,std)==9
    async with await _klien(pg,g['user'],'small-loose') as c:
        body=await payload(pg,r);body['perintah']=str(body.pop('rec_id'))
        headers={'X-CSRF-Token':cap_formulir(c)}
        response=await c.post('/api/actions/konfirmasi-keluar-cepat',json=body,headers=headers);assert response.status_code==200,response.text
        assert await saldo(pg,sku,std)==9
        replay=await c.post('/api/actions/konfirmasi-keluar-cepat',json=body,headers=headers);assert replay.status_code==400
        assert await saldo(pg,sku,std)==9
    async with pg() as db:rec=await db.get(OutgoingRecord,r.rec.id);assert rec.status=='selesai' and rec.timbangan_transaksi_id is None
