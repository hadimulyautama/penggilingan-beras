"""Catatan sumber: asal PK berizin, tampilan saja, tanpa hitung/mutasi ulang."""
import copy
import json
import os
from pathlib import Path
import pytest
from sqlalchemy import select, text
from app.models import User, PkPurchaseBatch, PkGudang2Intake, Supplier, InternalTransfer
from app.services import koreksi_bahan_berjalan as svc
from app.database import now_local
from tests.pg.test_koreksi_bahan_berjalan import running, dunia
from tests.pg.test_form_hasil_penggilingan import hasil, g1
from tests.pg.test_pengeringan_desain_browser import browser
from tests.pg.test_riwayat_giling import _klien
pytestmark = pytest.mark.asyncio

async def _facts(pg):
    async with pg() as db:
        return {table: (await db.execute(text(
            f"SELECT to_jsonb(t) FROM {table} t ORDER BY id"))).scalars().all()
            for table in ('pk_purchase_batches','pk_gudang2_intakes','pk_tumpukan_to_silo',
                'polishing_silo_usage','polishing_process','polishing_output_logs','peristiwa','activity_logs')}

async def _source(pg, running, kind='ks'):
    uid, code, mid, iid = running
    async with pg() as db:
        intake = await db.get(PkGudang2Intake, iid)
        batch = await db.get(PkPurchaseBatch, intake.pk_purchase_batch_id)
        batch.jenis_pk = kind
        from tests.pg.test_pk_rejection import _tiket
        if batch.timbangan_transaksi_id is None:
            batch.timbangan_transaksi_id = await _tiket(db,'MSK-SUMBER-UJI',nopol='UJI 1234',t1=8000,netto=5000,kosong=3000,supplier_id=batch.supplier_id)
        supplier = await db.get(Supplier, batch.supplier_id)
        supplier.nama_supplier = 'Pemasok <Uji> & Co'
        await db.commit()
    return uid, code, mid, iid

async def _client(pg, role='admin', warehouse=None):
    c = await _klien(pg, peran=role, gudang=warehouse)
    # The isolated database has its own company, membership and server grant.
    from hmu_core import Perusahaan, ProdukAplikasiPerusahaan, KeanggotaanPerusahaan, AksesProdukAnggota
    from app.models import ProduksiAkun
    company = int(os.environ['HMU_COMPANY_ID'])
    async with pg() as db:
        if not await db.get(Perusahaan, company):
            db.add(Perusahaan(id=company,kode=f'UJI-SUMBER-{company}',nama='Perusahaan sintetis',aktif=True))
            await db.flush()
            db.add(ProdukAplikasiPerusahaan(company_id=company,produk='padiflow',aktif=True,warisan=False))
        from app.models import SetelanPabrik
        from hmu_identitas.ruang_data import RuangData, KUNCI
        if not await db.get(SetelanPabrik,KUNCI):
            from app.models import Warehouse
            from hmu_core import LokasiPabrik,PenempatanGudang
            site=LokasiPabrik(company_id=company,kode='uji-sumber',nama='Lokasi sintetis')
            db.add(site);await db.flush()
            for wid in await db.scalars(select(Warehouse.id)):
                db.add(PenempatanGudang(warehouse_id=wid,company_id=company,lokasi_pabrik_id=site.id))
            await db.flush()
            db.add(SetelanPabrik(kunci=KUNCI,nilai=json.dumps(RuangData.lingkungan().klaim())))
        account = await db.scalar(select(ProduksiAkun).order_by(ProduksiAkun.id.desc()).limit(1))
        db.add(KeanggotaanPerusahaan(company_id=company,user_id=account.user_id,peran=role,aktif=True))
        await db.flush()
        db.add(AksesProdukAnggota(company_id=company,user_id=account.user_id,produk='padiflow',peran=role,aktif=True))
        await db.commit()
    return c

@pytest.mark.parametrize('stored,label',[('ks','KS'),('kl','KL'),('campuran','Campuran'),('semi_ks','Semi KS'),(None,None),('tak-dikenal',None)])
async def test_pembelian_asal_jenis_sidik_dan_bobot_tetap(pg,running,monkeypatch,stored,label):
    uid,code,mid,iid = await _source(pg,running,stored)
    async with pg() as db:
        batch = await db.get(PkPurchaseBatch,(await db.get(PkGudang2Intake,iid)).pk_purchase_batch_id)
        supplier = await db.get(Supplier,batch.supplier_id)
        supplier.deleted_at = now_local()  # Historical linked supplier remains traceable.
        await db.commit()
    facts = await _facts(pg)
    async def no_display(*_): pass
    async with pg() as db:
        user = await db.get(User,uid)
        with monkeypatch.context() as patch:
            patch.setattr(svc,'_asal_pk_tampil',no_display)
            baseline = await svc.konteks(db,jenis='sosoh',kode=code,user=user)
        candidate = await svc.konteks(db,jenis='sosoh',kode=code,user=user)
    entry = next(e for e in candidate['entries'] if e['id']==mid)
    assert entry['asal_tampil']==dict(pemasok='Pemasok <Uji> & Co',jenis_pk=label)
    canonical = copy.deepcopy(candidate)
    for e in canonical['entries']: e.pop('asal_tampil',None)
    assert canonical==baseline
    assert await _facts(pg)==facts

async def test_internal_pakai_klasifikasi_giling_bukan_pemasok_batch_lama(pg,running,hasil):
    uid,code,mid,iid = running
    _,proc,_ = hasil
    async with pg() as db:
        it = await db.get(PkGudang2Intake,iid)
        transfer = InternalTransfer(kode_transfer='TRF-UJI-SUMBER',milling_process_id=proc.id,
            berat_kg=5000,lokasi_tujuan='ditumpuk',waktu=now_local(),created_by=uid,
            asal_warehouse_id=proc.warehouse_id,tujuan_warehouse_id=it.warehouse_id,status='terkirim')
        db.add(transfer);await db.flush()
        it.sumber_tipe='transfer_internal';it.internal_transfer_id=transfer.id;it.pk_purchase_batch_id=None
        await db.commit()
    facts=await _facts(pg)
    async with pg() as db:
        ctx=await svc.konteks(db,jenis='sosoh',kode=code,user=await db.get(User,uid))
    assert next(e for e in ctx['entries'] if e['id']==mid)['asal_tampil']==dict(pemasok=None,jenis_pk='KL')
    assert await _facts(pg)==facts

async def test_hubungan_kosong_ambigu_dan_sumber_lain_tidak_ditebak(pg):
    entries=[dict(sumber=k) for k in ('1','2','beras:3','4')]
    sources={
      '1':dict(raw=dict(sumber_tipe='beli_luar',pk_purchase_batch_id=1),batch=None),
      '2':dict(raw=dict(sumber_tipe='beli_luar',pk_purchase_batch_id=1),batch=dict(id=2,supplier_id=9,jenis_pk='ks')),
      'beras:3':dict(raw={},jenis='medium'),
      '4':dict(raw=dict(sumber_tipe='beli_luar',pk_purchase_batch_id=4,internal_transfer_id=8),batch=dict(id=4,supplier_id=9,jenis_pk='kl'))}
    before=copy.deepcopy(entries)
    async with pg() as db: await svc._asal_pk_tampil(db,entries,sources)
    assert entries==before

async def test_api_pintu_asli_dan_hak_tetap(pg,running,monkeypatch):
    uid,code,mid,iid=await _source(pg,running,'kl')
    async with await _client(pg) as c:
        facts=await _facts(pg)
        page=await c.get('/proses-aktif/sosoh/'+code)
        assert page.status_code==200
        response=await c.get('/api/actions/koreksi-bahan/sosoh/'+code)
        assert response.status_code==200 and response.headers['cache-control']=='no-store'
        assert next(e for e in response.json()['entries'] if e['id']==mid)['asal_tampil']['jenis_pk']=='KL'
        assert await _facts(pg)==facts
        denied=await c.get('/api/actions/koreksi-bahan/sosoh/'+code,headers={'X-HMU-Company':'999'})
        # A client-supplied company header cannot route the session to another DB.
        assert denied.status_code==200 and denied.json()==response.json()
        from app.web import security
        from app.models import ProduksiAkun
        async with pg() as db:
            account=await db.scalar(select(ProduksiAkun).order_by(ProduksiAkun.id.desc()).limit(1))
            with monkeypatch.context() as patch:
                patch.setenv('HMU_COMPANY_ID','999')
                patch.setenv('HMU_RUANG_DATA','00000000-0000-4000-8000-000000000999')
                foreign=security.buat_token(account)
        c.cookies.set(security.NAMA_COOKIE,foreign)
        denied=await c.get('/api/actions/koreksi-bahan/sosoh/'+code)
        assert denied.status_code in (401,403)
    async with await _client(pg,'operator','Gudang 2') as c:
        assert (await c.get('/api/actions/koreksi-bahan/sosoh/'+code)).status_code==200
    async with await _client(pg,'operator','Gudang 1') as c:
        assert (await c.get('/api/actions/koreksi-bahan/sosoh/'+code)).status_code==403

@pytest.mark.parametrize('width,role,warehouse',[(1280,'admin',None),(390,'admin',None),(1280,'operator','Gudang 2'),(390,'operator','Gudang 2')])
async def test_browser_catatan_masuk_supplier_jenis_tanpa_mutasi(pg,running,g1,width,role,warehouse):
    from playwright.async_api import expect
    uid,code,mid,iid=await _source(pg,running)
    async with await _client(pg,role,warehouse) as c:
        facts=await _facts(pg)
        async with browser(c,width) as page:
            page.set_default_timeout(10000)
            await page.goto('https://uji/pekerjaan?tab=berjalan')
            link=page.locator('a[href^="/proses-aktif/sosoh/'+code+'"]')
            await link.first.wait_for()
            await link.first.click()
            await page.locator('.sr-redesign').wait_for()
            if role=='admin': await page.locator('[data-sr-tab="bahan"]').click()
            else: await page.locator('[data-sr-cycle-details]').first.locator('summary').first.click()
            sources=page.locator('[data-sr-source-details]')
            await sources.first.locator('summary').first.click()
            entry=page.locator('[data-kb-entry="'+str(mid)+'"]')
            await expect(entry).to_contain_text('Pemasok: Pemasok <Uji> & Co')
            await expect(entry).to_contain_text('PK · KS')
            await expect(entry).to_contain_text('60 karung')
            await expect(entry.get_by_role('link',name='Buka catatan asal')).to_be_visible()
            await expect(entry.get_by_role('button',name='Ubah',exact=True)).to_be_visible()
            assert await entry.locator('script,img').count()==0
            assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
            out=Path(os.environ['BUKTI_SUMBER_PK']);out.mkdir(parents=True,exist_ok=True)
            await entry.scroll_into_view_if_needed()
            await entry.screenshot(path=str(out/f'entri-{role}-{width}.png'))
            await page.screenshot(path=str(out/f'catatan-{role}-{width}.png'),full_page=True)
        assert await _facts(pg)==facts
