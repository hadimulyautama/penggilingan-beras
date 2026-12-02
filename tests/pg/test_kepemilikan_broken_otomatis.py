"""The existing two-way ownership flow includes automatic broken output."""
import copy
import uuid
from decimal import Decimal as D
import pytest
from sqlalchemy import select, func
from app.database import now_local
from app.models import (User, PolishingProcess, PolishingOutputLog, PolishingSiloUsage,
                        Silo, ByproductStock, FinishedGoodsStock, PackagingPurchase, Peristiwa)
from app.services import kepemilikan_otomatis as auto, kepemilikan_detail as native, kepemilikan as old
from tests.pg.test_kepemilikan_koreksi import world, change
pytestmark = pytest.mark.asyncio


async def seed(pg,w,owner=None):
    async with pg() as db:
        now=now_local();silo=await db.scalar(select(Silo).where(Silo.warehouse_id==w['wh']))
        p=PolishingProcess(kode_proses='POL-OWN-AUTO',status='selesai',waktu_mulai=now,waktu_selesai=now,created_by=w['user'],jasa_id=owner)
        db.add(p);await db.flush()
        db.add(PolishingSiloUsage(polishing_process_id=p.id,silo_id=silo.id,berat_awal_kg=5000,berat_akhir_kg=0,berat_terpakai_kg=5000))
        db.add(PolishingOutputLog(polishing_process_id=p.id,jenis='broken',berat_kg=2400,waktu_update=now,input_by=w['user']))
        await db.commit();return p.id


async def body(db,w,p,dest,n='800.00'):
    user=await db.get(User,w['user']);ctx=await auto.konteks(db,user=user,kind=auto.KIND,id=p)
    return dict(destination='pabrik' if dest is None else 'jasa:'+str(dest),quantity=D(n),bulk=D(0),bulk_key='',note='Perpindahan disepakati',baseline=ctx['baseline'],key=uuid.uuid4().hex)


async def save(pg,w,p,dest,n='800.00'):
    async with pg() as db:
        user=await db.get(User,w['user']);b=await body(db,w,p,dest,n)
        pre=await auto.periksa(db,user=user,kind=auto.KIND,id=p,req=b);await db.rollback()
    b.update(review=pre['review'],confirm=True)
    async with pg() as db:
        result=await auto.simpan(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p,req=b);await db.commit()
    return result,b


@pytest.mark.parametrize('direction',['factory_to_customer','customer_to_factory','customer_to_customer'])
async def test_dua_arah_native_dan_koreksi_batal(pg,world,direction):
    w=world;origin=None if direction=='factory_to_customer' else w['owners'][2]
    dest=None if direction=='customer_to_factory' else w['owners'][0]
    p=await seed(pg,w,origin)
    async with pg() as db:
        before=[await auto.saldo(db,x) for x in [origin,dest]]
        packs=[old.raw(r) for r in await db.scalars(select(FinishedGoodsStock))]
        empty=[old.raw(r) for r in await db.scalars(select(PackagingPurchase))]
    result,b=await save(pg,w,p,dest)
    async with pg() as db:
        assert [await auto.saldo(db,x) for x in [origin,dest]]==[before[0]-800,before[1]+800]
        again=await auto.simpan(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p,req=b)
        assert again['retry'] and again['events']==result['events'];await db.commit()
        event=await db.get(Peristiwa,result['events'][0]);assert event.muatan['owners']==[origin] and event.muatan['customer']==dest
        row=await db.get(ByproductStock,event.muatan['lines'][0]['target_id']);assert row.source_id==p and row.warehouse_id==w['wh']
        assert [old.raw(r) for r in await db.scalars(select(FinishedGoodsStock))]==packs
        assert [old.raw(r) for r in await db.scalars(select(PackagingPurchase))]==empty
        assert await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis==auto.OP))==1
        changed=copy.deepcopy(b);changed['quantity']=D('799.00')
        with pytest.raises(old.InventoryError,match='Kunci'):await auto.simpan(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p,req=changed)
        await db.rollback()
    # Corrections and cancellation continue to use the existing native event.
    await change(pg,w,result['events'][0],600)
    await change(pg,w,result['events'][0],700)
    await change(pg,w,result['events'][0],mode='batal')
    async with pg() as db:assert [await auto.saldo(db,x) for x in [origin,dest]]==before


@pytest.mark.parametrize('n',['0','-1','0.001','2400.01','NaN','Infinity'])
async def test_jumlah_tidak_sah_tanpa_tulisan(pg,world,n):
    w=world;p=await seed(pg,w)
    async with pg() as db:
        count=await db.scalar(select(func.count()).select_from(ByproductStock));b=await body(db,w,p,w['owners'][0],n)
        with pytest.raises(old.InventoryError):await auto.periksa(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p,req=b)
        await db.rollback();assert await db.scalar(select(func.count()).select_from(ByproductStock))==count


async def test_periksa_dan_batal_tidak_membukukan(pg,world):
    w=world;p=await seed(pg,w)
    async with pg() as db:
        before=await db.scalar(select(func.count()).select_from(ByproductStock));b=await body(db,w,p,w['owners'][0])
        pre=await auto.periksa(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p,req=b)
        assert pre['plan']['parts'][0]['kg']=='800.00'
        await db.commit();assert await db.scalar(select(func.count()).select_from(ByproductStock))==before
        assert await db.scalar(select(func.count()).select_from(Peristiwa))==0


@pytest.mark.parametrize('failure',['stale','denied','warehouse','proof','native_failure'])
async def test_tahan_dan_rollback_seluruh_operasi(pg,world,monkeypatch,failure):
    w=world;p=await seed(pg,w)
    async with pg() as db:
        b=await body(db,w,p,w['owners'][0]);pre=await auto.periksa(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p,req=b);await db.rollback()
        b.update(review=pre['review'],confirm=True)
        before=await db.scalar(select(func.count()).select_from(ByproductStock))
        user=await db.get(User,w['user'])
        if failure=='stale':
            log=await db.scalar(select(PolishingOutputLog).where(PolishingOutputLog.polishing_process_id==p));log.berat_kg=2000;await db.commit()
        if failure=='denied':user.role='operator'
        if failure=='warehouse':
            user.role='operator';user.default_warehouse_id=-1
        if failure=='proof':b['review']='wrong'
        if failure=='native_failure':
            async def fail(*a,**k):raise old.InventoryError('native failure')
            monkeypatch.setattr(native,'simpan',fail)
        with pytest.raises((old.InventoryError,PermissionError)):
            await auto.simpan(db,user=user,kind=auto.KIND,id=p,req=b)
        await db.rollback()
        assert await db.scalar(select(func.count()).select_from(ByproductStock))==before
        assert await db.scalar(select(func.count()).select_from(Peristiwa))==0


async def test_http_knop_dan_status_simpan(pg,world):
    from tests.pg.test_riwayat_giling import _klien
    from tests.pg.formulir import cap_formulir
    from bs4 import BeautifulSoup
    w=world;p=await seed(pg,w)
    async with await _klien(pg,peran='admin') as client:
        html=await client.get('/stok-produk/detail?jenis=broken')
        assert html.status_code==200
        doc=BeautifulSoup(html.text,'html.parser')
        # Stock detail now enters the shared FIFO form. The signed selection
        # retains the actor/product/owner scope; the old process-specific API
        # below remains covered as a compatibility contract.
        link=doc.select_one('a[href^="/stok/pindah/"]');assert link and 'Pindah kepemilikan' in link.text
        from urllib.parse import urlsplit
        from app.web import security
        from app.models import ProduksiAkun
        from app.services import stok_pindah_fifo
        aid,_=security.baca_token(client.cookies.get(security.NAMA_COOKIE))
        async with pg() as db:
            actor=await db.get(User,(await db.get(ProduksiAkun,aid)).user_id)
            selection=stok_pindah_fifo.unpack(actor,urlsplit(link['href']).path.rsplit('/',1)[-1])
            assert selection['product']=='broken' and selection['form']=='otomatis'
            assert selection['owner'] is None and selection['purpose']=='transfer'
        page=await client.get(link['href']);assert page.status_code==200
        endpoint=f'/api/stok-sumber/{auto.KIND}/{p}'
        ctx=(await client.get(endpoint)).json();assert ctx['can_transfer']
        people=await client.get(endpoint+'/pelanggan?q=Pelanggan');assert people.status_code==200 and people.json()['items']
        b=dict(destination='jasa:'+str(w['owners'][0]),quantity='800.00',bulk=0,bulk_key='',note='uji HTTP',key=uuid.uuid4().hex,baseline=ctx['baseline'])
        headers={'X-CSRF-Token':cap_formulir(client)}
        pre=await client.post(endpoint+'/periksa',json=b,headers=headers);assert pre.status_code==200,pre.text
        b.update(review=pre.json()['review'],confirm=True)
        saved=await client.post(endpoint+'/simpan',json=b,headers=headers);assert saved.status_code==200,saved.text
        status=await client.get('/api/stok-kepemilikan-status/'+b['key']);assert status.status_code==200 and status.json()['recorded']
        assert status.json()['events']==saved.json()['events']
    async with await _klien(pg,peran='operator',gudang='Gudang 1') as client:
        assert (await client.get(endpoint)).status_code==403
        assert (await client.get(endpoint+'/pelanggan')).status_code==403
    async with await _klien(pg,peran='admin') as other:
        assert not (await other.get('/api/stok-kepemilikan-status/'+b['key'])).json()['recorded']


async def test_dua_kiriman_baru_tidak_memakai_preview_basi(pg,world):
    import asyncio
    w=world;p=await seed(pg,w);requests=[]
    for _ in range(2):
        async with pg() as db:
            b=await body(db,w,p,w['owners'][0]);pre=await auto.periksa(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p,req=b)
            b.update(review=pre['review'],confirm=True);requests.append(b);await db.rollback()
    async def worker(b):
        async with pg() as db:
            try:
                r=await auto.simpan(db,user=await db.get(User,w['user']),kind=auto.KIND,id=p,req=b);await db.commit();return r
            except old.InventoryError:
                await db.rollback();return None
    results=await asyncio.gather(*(worker(b) for b in requests))
    assert sum(x is not None for x in results)==1
    async with pg() as db:assert await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis==native.OP))==1


async def test_koreksi_sumber_terikat_tidak_mengambil_stok_pabrik_lain(pg,world):
    w=world;p=await seed(pg,w);result,_=await save(pg,w,p,w['owners'][0])
    await change(pg,w,result['events'][0],600)
    async with pg() as db:
        now=now_local();db.add(ByproductStock(jenis_produk='broken',source_type='retur',source_id=None,
            warehouse_id=w['wh'],berat_kg=5000,tanggal=now.date(),waktu=now,input_by=w['user'],jasa_id=None));await db.commit()
    # Only 200 kg returned by this same event is eligible, despite 5000 kg of
    # unrelated factory stock being available.
    with pytest.raises(old.InventoryError,match='Sumber bebas'):
        await change(pg,w,result['events'][0],900)
    await change(pg,w,result['events'][0],700)
    async with pg() as db:
        unrelated=await db.scalar(select(ByproductStock).where(ByproductStock.source_type=='retur',ByproductStock.jasa_id.is_(None)))
        assert unrelated.berat_kg==5000


async def test_pecahan_kecil_tetap_dua_desimal(pg,world):
    w=world;p=await seed(pg,w)
    result,_=await save(pg,w,p,w['owners'][0],'0.01')
    async with pg() as db:
        event=await db.get(Peristiwa,result['events'][0]);assert D(event.muatan['kg'])==D('.01')
        assert await auto.saldo(db,None)==D('2399.99')
