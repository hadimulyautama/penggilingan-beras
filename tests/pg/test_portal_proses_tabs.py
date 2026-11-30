"""Four process families retain scoped native data in a flat customer read."""
import pytest
from bs4 import BeautifulSoup
from tests.pg.test_portal_alur_hp import alur,portal,catatan,transaksi,qc  # noqa: F401
from tests.pg.test_portal_pelanggan import client
from tests.pg.test_halaman_bertahap import _sidik

pytestmark=pytest.mark.asyncio


async def test_active_process_panels_visible_without_outer_disclosure(pg,portal,alur):
    before=await _sidik(pg)
    async with client(portal.accounts[0]) as own:
        for kind in ('pengeringan','pendinginan','giling','sosoh'):
            response=await own.get(alur[kind]);assert response.status_code==200
            doc=BeautifulSoup(response.text,'html.parser')
            root=doc.select_one('[data-portal-proses]')
            assert root and root['data-portal-proses']==kind
            nav=root.select_one('.portal-proses-tabs')
            assert nav.parent is root and not nav.find_parent('details')
            assert nav.get('class')==['portal-proses-tabs']
            assert not root.select('#panel-ringkasan .pengeringan-tahap')
            if kind in ('pengeringan','pendinginan'):
                assert len(root.select('#panel-riwayat .portal-proses-tahap li'))==4
                legend=root.select_one('[data-portal-ringkas=berat]')
                if legend:
                    assert legend.summary.get_text()=='Dasar angka berat'
                    assert legend.select_one('.pelanggan-proses-catatan').get_text(strip=True)
            else:
                assert not root.select('[data-portal-ringkas=berat]')
            assert not root.select('.pelanggan-proses-lanjutan')
            tabs=nav.select('[role=tab]');assert len(tabs)==4
            assert len(root.select('[role=tabpanel]'))==4
            for tab in tabs:
                assert root.find(id=tab['aria-controls'])
                assert 'pelanggan_id=' not in tab['href']
                assert not tab.has_attr('aria-disabled')
            assert len(root.select('h1'))==1
            assert not root.select('form[method=post],[data-post],[data-aksi],dialog')
            assert 'Rahasia Pelanggan B' not in root.get_text()
        response=await own.get('/pelanggan/proses-aktif/giling/LOT-RAHASIA-B')
        assert response.status_code==404
    assert await _sidik(pg)==before


async def test_process_skeleton_has_real_panels_but_no_customer_data_or_write():
    from app.web.tampilan import templates
    doc=BeautifulSoup(templates.env.get_template('portal/_proses_kerangka.html').render(),'html.parser')
    assert len(doc.select('template'))==4
    for template in doc.select('template'):
        fragment=BeautifulSoup(template.decode_contents(),'html.parser')
        root=fragment.select_one('[data-portal-proses][data-portal-menunggu]')
        assert root and len(root.select('[role=tab]'))==4
        assert len(root.select('[role=tabpanel]'))==4
        assert all(a.get('aria-disabled')=='true' for a in root.select('[role=tab]'))
        assert not root.select('form,input,[data-post],[data-aksi],script')
        assert '0 kg' not in root.get_text() and 'Tidak ada' not in root.get_text()


async def test_conditional_read_skips_composer_only_after_fresh_scope(pg,portal,alur,monkeypatch):
    import hashlib,json
    from app.web import layar_berjalan
    from app.web.portal import pembaruan_proses
    from app.models import DryingLot
    from app.database import SessionLocal
    from sqlalchemy import select
    # Keep real HTTP authentication, ownership and revocation checks. Native
    # WAL may change for unrelated commits, so this fast-path contract needs a
    # deterministic fixture version. The native stamp is tested separately.
    async def version_fixture(request,reader):
        code=request.url.path.rsplit('/',1)[1]
        async with SessionLocal() as db:
            value=await db.scalar(select(DryingLot.target_kadar_air).where(DryingLot.kode_lot==code))
        query=sorted((k,v) for k,v in request.query_params.multi_items() if k!='tab_detail')
        payload=[reader.account_id,reader.pelanggan_id,request.url.path,query,value]
        return '"fixture-'+hashlib.sha256(json.dumps(payload,default=str).encode()).hexdigest()+'"'
    monkeypatch.setattr(pembaruan_proses,'penanda',version_fixture)
    original=layar_berjalan.detail_proses_aktif
    calls=[]
    async def compose(*args,**kwargs):
        calls.append(1)
        return await original(*args,**kwargs)
    monkeypatch.setattr(layar_berjalan,'detail_proses_aktif',compose)
    path=alur['pengeringan']
    async with client(portal.accounts[0]) as own,client(portal.accounts[1]) as other:
        first=await own.get(path);assert first.status_code==200
        tag=first.headers['etag'];calls.clear()
        unchanged=await own.get(path,headers={'If-None-Match':tag})
        assert unchanged.status_code==304 and not unchanged.content and not calls
        assert unchanged.headers['cache-control']=='no-store, private'
        assert (await other.get(path,headers={'If-None-Match':tag})).status_code==404
        # The same four panels do not become different data on a tab click.
        assert (await own.get(path+'?tab_detail=bahan',headers={'If-None-Match':tag})).status_code==304
        # A real committed native record change invalidates the old stamp.
        async with pg() as db:
            lot=await db.scalar(select(DryingLot).where(DryingLot.kode_lot==path.rsplit('/',1)[1]))
            lot.target_kadar_air=12.75
            await db.commit()
        changed=await own.get(path,headers={'If-None-Match':tag})
        assert changed.status_code==200 and len(calls)==1
        assert changed.headers['etag']!=tag and '12,75' in changed.text
        # Session generation is rechecked before any conditional response.
        from app.models.portal import PortalAccount
        async with pg() as db:
            account=await db.get(PortalAccount,portal.accounts[0].id)
            account.token_version+=1
            await db.commit()
        assert (await own.get(path,headers={'If-None-Match':changed.headers['etag']})).status_code==401


async def test_change_during_render_does_not_issue_stamp(pg,portal,alur,monkeypatch):
    from app.web.portal import pembaruan_proses
    native=pembaruan_proses.penanda
    stamps=[]
    async def record_stamp(request,reader):
        stamp=await native(request,reader)
        stamps.append(stamp)
        return stamp
    monkeypatch.setattr(pembaruan_proses,'penanda',record_stamp)
    from app.web import layar_berjalan
    from app.models import DryingLot
    from sqlalchemy import select
    original=layar_berjalan.detail_proses_aktif
    path=alur['pengeringan']
    async def concurrent_change(*args,**kwargs):
        response=await original(*args,**kwargs)
        async with pg() as db:
            lot=await db.scalar(select(DryingLot).where(DryingLot.kode_lot==path.rsplit('/',1)[1]))
            lot.target_kadar_air=12.5
            await db.commit()
        return response
    monkeypatch.setattr(layar_berjalan,'detail_proses_aktif',concurrent_change)
    async with client(portal.accounts[0]) as own:
        response=await own.get(path)
        assert response.status_code==200 and 'etag' not in response.headers
        assert len(stamps)==2 and all(stamps) and stamps[0]!=stamps[1]
