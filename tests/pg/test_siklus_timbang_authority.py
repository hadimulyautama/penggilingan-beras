"""Authority PadiFlow: real HTTP + PG migration, no TeraFlow writer duplicated."""
import asyncio,json,time,importlib.util,os
from uuid import uuid4,UUID
from datetime import timedelta
from pathlib import Path
import pytest
from sqlalchemy import select,func,text
from sqlalchemy.exc import DBAPIError
from app.models import User,OutgoingRecord,ActivityLog
from app.models.siklus_timbang import SiklusTimbang,JejakSiklusTimbang
from app.services import barang_keluar as bk,siklus_timbang as svc
from app.web import internal,csrf
from hmu_core import IntegrasiProdukPerusahaan
from hmu_identitas.model import Akun
from hmu_identitas.ruang_data import RuangData,header_integrasi
from tests.pg.formulir import cap_formulir
from tests.pg.test_barang_keluar import gudang,_perintah,_tiket,_klien,_stok
pytestmark=pytest.mark.asyncio

BASE='/api/actions/siklus-timbang'

async def world(pg,g,monkeypatch,bags=320):
    if 'PADIFLOW_SIKLUS_OPERATOR_V2' not in os.environ:monkeypatch.setenv('PADIFLOW_SIKLUS_OPERATOR_V2','1')
    assert RuangData.lingkungan() is not None,'Use configured synthetic company runner.'
    monkeypatch.setattr(internal.settings,'internal_api_token','synthetic-cycle-authority')
    async with pg() as db:
        db.add(IntegrasiProdukPerusahaan(company_id=svc.company(),kode='padiflow_teraflow',aktif=True))
        await db.execute(text('ALTER TABLE timbangan_transaksi ADD COLUMN IF NOT EXISTS kunci_kiriman varchar(36) UNIQUE'))
        await db.execute(text('ALTER TABLE timbangan_transaksi ADD COLUMN IF NOT EXISTS pengiriman_snapshot json'))
        await db.commit()
    rec=await _perintah(pg,g,karung=bags)
    c=await _klien(pg,g['op'],'cycle-authority-operator',mode='operator')
    admin=await _klien(pg,g['adm'],'cycle-authority-admin')
    c._cycle_admin_cookies=admin.cookies
    await admin.aclose()
    h={csrf.NAMA_HEADER:cap_formulir(c)}
    async with pg() as db:aid=await db.scalar(select(Akun.id).where(Akun.user_id==g['op']))
    machine={**header_integrasi(),'X-Internal-Token':'synthetic-cycle-authority','X-Operator-Akun':str(aid),'X-Operator-Versi':'1'}
    return rec,c,h,machine

async def start(c,h,rid,**extra):
    body=dict(kunci=str(uuid4()),perintah_id=rid,**extra)
    response=await c.post(BASE+'/mulai',headers=h,json=body)
    assert response.status_code==200,response.text
    return response.json()

async def confirm(c,h,cid,kg,bags,item):
    current=(await c.get(BASE+'/'+cid)).json()
    req=dict(kunci=str(uuid4()),versi_sumber=current['versi_sumber'],preview_simpan=current['preview_simpan'],muatan=[dict(item_id=item,berat_kg=str(kg),jumlah_karung=bags)])
    response=await c.post(BASE+'/'+cid+'/konfirmasi-muatan',headers=h,json=req)
    return response,req

async def ticket_for(pg,cid,code='KLR-SIKLUS-FAKE-TF',kg=10014):
    tid=await _tiket(pg,code,barang=kg)
    async with pg() as db:
        await db.execute(text('UPDATE timbangan_transaksi SET kunci_kiriman=:key,timbang1_kg=3780,timbang2_kg=3780+:kg+16,netto_timbangan_kg=:kg+16,total_tara_kg=16,berat_barang_kg=:kg WHERE id=:id'),{'key':cid,'id':tid,'kg':kg})
        await db.commit()
    return tid

async def admin_post(c,path,body):
    import httpx
    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://uji',cookies=c._cycle_admin_cookies) as admin:
        return await admin.post(path,headers={csrf.NAMA_HEADER:cap_formulir(admin)},json=body)

async def bind(c,h,cid,tid):
    current=(await c.get(BASE+'/'+cid)).json()
    response=await admin_post(c,BASE+'/'+cid+'/tautkan-tiket',dict(kunci=str(uuid4()),versi_sumber=current['versi_sumber'],tiket_id=tid))
    assert response.status_code==200,response.text
    return response.json()

async def tf_snapshot_fixture(pg,cid,tid,source):
    # Only counterpart fixture data. Does not claim actual TeraFlow correction executed.
    snapshot=dict(siklus_id=cid,versi_sumber=source['versi_sumber'],sidik_sumber=source['sidik_sumber'])
    async with pg() as db:
        await db.execute(text('UPDATE timbangan_transaksi SET pengiriman_snapshot=CAST(:s AS json) WHERE id=:id'),{'s':json.dumps(snapshot),'id':tid});await db.commit()

async def machine_source(c,m,cid):
    response=await c.get('/internal/pengiriman/v2/siklus/'+cid+'/muatan',headers=m)
    assert response.status_code==200,response.text
    return response
def ack_body(source):return dict(kunci=str(uuid4()),versi_sumber=source['versi_sumber'],sidik_sumber=source['sidik_sumber'],versi_tiket=source['versi_tiket'],tiket_id=source['tiket_id'])

async def test_same_cycle_server_start_retry_concurrency_and_new_cycle_guard(pg,gudang,monkeypatch):
    rec,c,h,m=await world(pg,gudang,monkeypatch)
    async with c:
        req=dict(kunci=str(uuid4()),perintah_id=rec.rec.id)
        responses=await asyncio.gather(*[c.post(BASE+'/mulai',headers=h,json=req) for _ in range(2)])
        assert all(r.status_code==200 for r in responses),[r.text for r in responses]
        first=responses[0].json();assert all(r.json()['receipt']==first['receipt'] for r in responses)
        now=bk.now_local();monkeypatch.setattr(bk,'now_local',lambda:now+timedelta(days=1))
        assert (await c.post(BASE+'/mulai',headers=h,json=req)).json()['siklus_id']==first['siklus_id']
        resumed=await start(c,h,rec.rec.id);assert resumed['siklus_id']==first['siklus_id']
        conflict=await c.post(BASE+'/mulai',headers=h,json={**req,'baru':True})
        assert conflict.status_code==409
        stale=await c.post(BASE+'/mulai',headers=h,json=dict(kunci=str(uuid4()),perintah_id=rec.rec.id,baru=True))
        assert stale.status_code==409
        second=await start(c,h,rec.rec.id,baru=True,siklus_sebelumnya=first['siklus_id'])
        assert second['siklus_id']!=first['siklus_id']
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==2
        assert await db.scalar(select(func.count()).select_from(JejakSiklusTimbang))==3
    assert await _stok(pg,gudang)==10000

async def test_actual_8_target_add2_confirm10_same_cycle_version_and_tare_unchanged(pg,gudang,monkeypatch):
    rec,c,h,m=await world(pg,gudang,monkeypatch)
    async with c:
        state=await start(c,h,rec.rec.id);cid=state['siklus_id']
        async with pg() as db:await bk.muat_semua(db,user=await db.get(User,gudang['op']),rec_id=rec.rec.id)
        response,cmd=await confirm(c,h,cid,8000,320,rec.baris[0].id)
        assert response.status_code==200,response.text
        old=response.json();assert old['versi_sumber']==1 and old['sumber']['muatan'][0]['berat_kg']=='8000'
        assert old['sumber']['company_id']==svc.company() and old['sumber']['nomor_polisi']=='B 1234 XY'
        tid=await ticket_for(pg,cid);await bind(c,h,cid,tid)
        async with pg() as db:
            physical=(await db.execute(text('SELECT timbang1_kg,timbang2_kg,total_tara_kg,berat_barang_kg FROM timbangan_transaksi WHERE id=:id'),{'id':tid})).one()
            await bk.tambah_baris(db,user=await db.get(User,gudang['adm']),rec_id=rec.rec.id,baris=bk.BarisPerintah(tipe='finished_goods',sku_id=gudang['sku'],std_id=gudang['std'],jumlah_karung=80))
        pending=(await machine_source(c,m,cid)).json()
        assert pending['versi_sumber']==1 and pending['sidik_sumber']==old['sidik_sumber'] and not pending['muatan_siklus_sah']
        assert pending['status']=='menunggu_muatan'
        assert await _stok(pg,gudang)==2000
        held,_=await confirm(c,h,cid,10000,400,rec.baris[0].id);assert held.status_code==409
        async with pg() as db:await bk.muat_semua(db,user=await db.get(User,gudang['op']),rec_id=rec.rec.id)
        assert (await machine_source(c,m,cid)).json()['status']=='menunggu_konfirmasi_muatan'
        new,body=await confirm(c,h,cid,10000,400,rec.baris[0].id);assert new.status_code==200,new.text
        fresh=new.json();assert fresh['siklus_id']==cid and fresh['versi_sumber']==2 and fresh['sidik_sumber']!=old['sidik_sumber']
        assert fresh['sumber']['otoritas_tara']=='teraflow_tersimpan'
        again=await c.post(BASE+'/'+cid+'/konfirmasi-muatan',headers=h,json=body)
        assert again.status_code==200 and again.json()['receipt']==fresh['receipt']
        equivalent={**body,'muatan':[{**body['muatan'][0],'berat_kg':'10000.000'}]}
        same=await c.post(BASE+'/'+cid+'/konfirmasi-muatan',headers=h,json=equivalent)
        assert same.status_code==200 and same.json()['receipt']==fresh['receipt']
        async with pg() as db:
            assert (await db.execute(text('SELECT timbang1_kg,timbang2_kg,total_tara_kg,berat_barang_kg FROM timbangan_transaksi WHERE id=:id'),{'id':tid})).one()==physical
            assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==1
            assert await db.scalar(select(func.count()).select_from(JejakSiklusTimbang).where(JejakSiklusTimbang.operasi=='konfirmasi_muatan'))==2
    assert await _stok(pg,gudang)==0

async def test_two_physical_cycles_same_shipping_allocations_bindings_and_no_stock_double(pg,gudang,monkeypatch):
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=400)
    async with c:
        first=await start(c,h,rec.rec.id);a=first['siklus_id']
        async with pg() as db:await bk.muat_semua(db,user=await db.get(User,gudang['op']),rec_id=rec.rec.id)
        x,_=await confirm(c,h,a,5000,200,rec.baris[0].id);assert x.status_code==200,x.text
        second=await start(c,h,rec.rec.id,baru=True,siklus_sebelumnya=a);b=second['siklus_id']
        too_much,_=await confirm(c,h,b,6000,240,rec.baris[0].id);assert too_much.status_code==409
        y,_=await confirm(c,h,b,5000,200,rec.baris[0].id);assert y.status_code==200,y.text
        ta=await ticket_for(pg,a,'KLR-SIKLUS-A',5000);tb=await ticket_for(pg,b,'KLR-SIKLUS-B',5000)
        await bind(c,h,a,ta);await bind(c,h,b,tb)
        wrong=await admin_post(c,BASE+'/'+a+'/tautkan-tiket',dict(kunci=str(uuid4()),versi_sumber=x.json()['versi_sumber'],tiket_id=tb))
        assert wrong.status_code==409
        for cid,tid in [(a,ta),(b,tb)]:
            source=(await machine_source(c,m,cid)).json();await tf_snapshot_fixture(pg,cid,tid,source)
            source=(await machine_source(c,m,cid)).json();response=await c.post('/internal/pengiriman/v2/siklus/'+cid+'/konfirmasi',headers=m,json=ack_body(source))
            assert response.status_code==200 and response.json()['status']=='selaras',response.text
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==2
        assert await db.scalar(text('SELECT count(*) FROM timbangan_transaksi'))==2
        assert (await db.get(OutgoingRecord,rec.rec.id)).timbangan_transaksi_id is None
    assert await _stok(pg,gudang)==0

async def test_ack_lock_timeout_then_retry_identical_receipt_and_version_guard(pg,gudang,monkeypatch):
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=400)
    async with c:
        state=await start(c,h,rec.rec.id);cid=state['siklus_id']
        async with pg() as db:await bk.muat_semua(db,user=await db.get(User,gudang['op']),rec_id=rec.rec.id)
        await confirm(c,h,cid,10000,400,rec.baris[0].id)
        tid=await ticket_for(pg,cid);await bind(c,h,cid,tid)
        state=(await machine_source(c,m,cid)).json();body=ack_body(state)
        # A fresh version alone is insufficient while TF snapshot is still old.
        mismatch=await c.post('/internal/pengiriman/v2/siklus/'+cid+'/konfirmasi',headers=m,json=body)
        assert mismatch.status_code==409
        await tf_snapshot_fixture(pg,cid,tid,state);state=(await machine_source(c,m,cid)).json();body=ack_body(state)
        async with pg() as locked:
            await locked.execute(text('SELECT id FROM timbangan_transaksi WHERE id=:id FOR UPDATE'),{'id':tid})
            begin=time.perf_counter()
            waiting=await c.post('/internal/pengiriman/v2/siklus/'+cid+'/konfirmasi',headers=m,json=body)
            elapsed=time.perf_counter()-begin
            assert waiting.status_code==409 and 'tertunda' in waiting.json()['detail']
            assert elapsed<5
            await locked.rollback()
        done=await c.post('/internal/pengiriman/v2/siklus/'+cid+'/konfirmasi',headers=m,json=body)
        assert done.status_code==200 and done.json()['status']=='selaras',done.text
        retry=await c.post('/internal/pengiriman/v2/siklus/'+cid+'/konfirmasi',headers=m,json=body)
        assert retry.status_code==200 and retry.json()['receipt']==done.json()['receipt']
        async with pg() as db:
            assert await db.scalar(select(func.count()).select_from(JejakSiklusTimbang).where(JejakSiklusTimbang.operasi=='konfirmasi_sinkron'))==1
            await db.execute(text('UPDATE timbangan_transaksi SET timbang2_kg=timbang2_kg+1 WHERE id=:id'),{'id':tid});await db.commit()
        current=(await machine_source(c,m,cid)).json();assert current['status']=='menunggu_sinkronisasi'
        retry=await c.post('/internal/pengiriman/v2/siklus/'+cid+'/konfirmasi',headers=m,json=body)
        assert retry.status_code==200 and retry.json()['status']=='menunggu_sinkronisasi' and retry.json()['receipt']['status']=='selaras'
        print('CYCLE_AUTHORITY_LOCK '+json.dumps({'wait_ms':round(elapsed*1000,1),'pending_visible':True,'retry_receipts':1,'production_used':False}),flush=True)

async def test_tenant_actor_preview_and_database_immutability(pg,gudang,monkeypatch):
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=400)
    async with c:
        state=await start(c,h,rec.rec.id);cid=state['siklus_id']
        assert (await admin_post(c,BASE+'/mulai',dict(kunci=str(uuid4()),perintah_id=rec.rec.id))).status_code==403
        assert (await c.post(BASE+'/'+cid+'/tautkan-tiket',headers=h,json=dict(kunci=str(uuid4()),versi_sumber=0,tiket_id=1))).status_code==403
        assert (await c.post(BASE+'/mulai',headers=h,json=dict(kunci=str(uuid4()),perintah_id=rec.rec.id,company_id=142))).status_code==422
        denied=await c.get('/internal/pengiriman/v2/siklus/'+cid+'/muatan',headers={**m,'X-HMU-Company':'142'})
        assert denied.status_code==403
        assert (await c.get('/internal/pengiriman/v2/siklus/'+cid+'/muatan',headers={**m,'X-Operator-Versi':'2'})).status_code==403
        stale=state['preview_simpan']
        async with pg() as db:await bk.muat_semua(db,user=await db.get(User,gudang['op']),rec_id=rec.rec.id)
        payload=dict(kunci=str(uuid4()),versi_sumber=0,preview_simpan=stale,muatan=[dict(item_id=rec.baris[0].id,berat_kg='10000',jumlah_karung=400)])
        assert (await c.post(BASE+'/'+cid+'/konfirmasi-muatan',headers=h,json=payload)).status_code==409
        ready=(await c.get(BASE+'/'+cid)).json()
        async with pg() as db:
            (await db.get(OutgoingRecord,rec.rec.id)).nama_pembeli='Penerima sintetis diperbarui';await db.commit()
        assert (await c.post(BASE+'/'+cid+'/konfirmasi-muatan',headers=h,json={**payload,'preview_simpan':ready['preview_simpan']})).status_code==409
        response,_=await confirm(c,h,cid,10000,400,rec.baris[0].id);assert response.status_code==200,response.text
        tid=await ticket_for(pg,cid);await bind(c,h,cid,tid)
    async with pg() as db:
        with pytest.raises(DBAPIError):await db.execute(text('UPDATE pengiriman_siklus_timbang SET tiket_id=NULL WHERE id=:id'),{'id':UUID(cid)})
        await db.rollback()
        with pytest.raises(DBAPIError):await db.execute(text('DELETE FROM jejak_siklus_timbang WHERE siklus_id=:id'),{'id':UUID(cid)})
        await db.rollback()
        assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==1

async def test_manual_fallback_does_not_implicitly_match_and_used_schema_cannot_drop(pg,gudang,monkeypatch):
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=400)
    tid=await _tiket(pg,'KLR-NO-IMPLICIT',barang=10000)
    async with c:
        state=await start(c,h,rec.rec.id)
        async with pg() as db:await bk.muat_semua(db,user=await db.get(User,gudang['op']),rec_id=rec.rec.id)
        guessed=await c.get(f'/internal/pengiriman/tiket/{tid}/muatan',headers=m)
        assert guessed.status_code==409 and 'manual' in guessed.json()['detail']
        async with pg() as db:
            (await db.get(OutgoingRecord,rec.rec.id)).timbangan_transaksi_id=tid;await db.commit()
        explicit=await c.get(f'/internal/pengiriman/tiket/{tid}/muatan',headers=m)
        assert explicit.status_code==200,explicit.text
        assert sum(row['berat_kg'] for row in explicit.json()['muatan'])==10000
    file=Path(__file__).resolve().parents[2]/'migrations/versions/0136_siklus_timbang.py'
    spec=importlib.util.spec_from_file_location('migration136',file);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    def attempt(conn):
        from alembic.operations import Operations
        from alembic.migration import MigrationContext
        with Operations.context(MigrationContext.configure(conn)):mod.downgrade()
    async with pg() as db:
        connection=await db.connection()
        with pytest.raises(RuntimeError,match='histori'):await connection.run_sync(attempt)
        await db.rollback()
        assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==1

async def test_cancelled_anchor_does_not_create_replacement_physical_identity(pg,gudang,monkeypatch):
    from app.models import KirimanKeluar
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=200)
    second=await _perintah(pg,gudang,karung=200,pembeli='Penerima kedua sintetis')
    async with pg() as db:
        shipment=KirimanKeluar(no_polisi='B 1234 XY');db.add(shipment);await db.flush()
        for rid in (rec.rec.id,second.rec.id):(await db.get(OutgoingRecord,rid)).kiriman_id=shipment.id
        await db.commit()
    async with c:
        first=await start(c,h,rec.rec.id)
        assert (await start(c,h,second.rec.id))['siklus_id']==first['siklus_id']
        async with pg() as db:
            (await db.get(OutgoingRecord,rec.rec.id)).status='batal';await db.commit()
        result=await c.post(BASE+'/mulai',headers=h,json=dict(kunci=str(uuid4()),perintah_id=second.rec.id))
        assert result.status_code==409
    async with pg() as db:assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==1

async def test_new_cycle_and_legacy_writers_cannot_steal_bindings(pg,gudang,monkeypatch):
    from app.models import KirimanKeluar
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=200)
    other=await _perintah(pg,gudang,karung=200,pembeli='Penerima kontrol')
    async with c:
        state=await start(c,h,rec.rec.id);cid=state['siklus_id']
        async with pg() as db:
            for rid in (rec.rec.id,other.rec.id):await bk.muat_semua(db,user=await db.get(User,gudang['op']),rec_id=rid)
        response,_=await confirm(c,h,cid,5000,200,rec.baris[0].id);assert response.status_code==200,response.text
        tid=await ticket_for(pg,cid,'KLR-CYCLE-LEGACY-GUARD',5000)
        async with pg() as db:
            (await db.get(OutgoingRecord,other.rec.id)).timbangan_transaksi_id=tid;await db.commit()
        held=await admin_post(c,BASE+'/'+cid+'/tautkan-tiket',dict(kunci=str(uuid4()),versi_sumber=1,tiket_id=tid))
        assert held.status_code==409 and 'manual' in held.json()['detail']
        # Undo only this deliberately invalid synthetic precondition.
        async with pg() as db:
            (await db.get(OutgoingRecord,other.rec.id)).timbangan_transaksi_id=None;await db.commit()
        await bind(c,h,cid,tid)
        import httpx
        from app.main import app
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://uji',cookies=c._cycle_admin_cookies) as admin:
            free=await _tiket(pg,'KLR-LEGACY-CONTROL',barang=5000)
            for path in ('/api/actions/tiket-armada','/api/actions/timbang-keluar-aktif'):
                response=await admin.get(path);assert response.status_code==200,response.text
                ids={r['value'] for r in response.json()};assert str(tid) not in ids and str(free) in ids
            blocked=await admin.post('/api/actions/pilih-tiket-armada',headers={csrf.NAMA_HEADER:cap_formulir(admin)},json=dict(perintah=str(other.rec.id),tiket_armada=str(tid)))
            assert blocked.status_code==400 and 'siklus' in blocked.json()['detail']
        async with pg() as db:
            before=await db.scalar(select(func.count()).select_from(ActivityLog))
            with pytest.raises(bk.BarangKeluarError,match='siklus'):
                await bk.verifikasi(db,user=await db.get(User,gudang['adm']),rec_id=other.rec.id,timbangan_transaksi_id=tid)
            await db.rollback()
            assert await db.scalar(select(func.count()).select_from(ActivityLog))==before
            assert (await db.get(OutgoingRecord,other.rec.id)).timbangan_transaksi_id is None
            # Legacy no-ID ticket remains manual; it does not get a guessed UUID.
            (await db.get(OutgoingRecord,other.rec.id)).timbangan_transaksi_id=free;await db.commit()
        held=await c.post(BASE+'/mulai',headers=h,json=dict(kunci=str(uuid4()),perintah_id=other.rec.id))
        assert held.status_code==409 and 'manual' in held.json()['detail']
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==1
        assert await db.scalar(text('SELECT count(*) FROM timbangan_transaksi'))==2
    assert await _stok(pg,gudang)==0
