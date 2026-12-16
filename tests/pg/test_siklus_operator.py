"""Delta operator existing routes; no mocked TeraFlow writer claim."""
import pytest
from sqlalchemy import select,func
from app.models import User,OutgoingRecord,OutgoingItem,ActivityLog
from app.models.siklus_timbang import SiklusTimbang,JejakSiklusTimbang
from app.services import barang_keluar as bk,siklus_timbang as cycle
from tests.pg.test_barang_keluar import gudang,_stok,_tiket
from tests.pg.test_siklus_timbang_authority import world,machine_source,ticket_for,bind,start
pytestmark=pytest.mark.asyncio

async def snapshot(c,rid):
    response=await c.get('/api/actions/papan-selesai-muat',params={'perintah':rid})
    assert response.status_code==200,response.text
    k=response.json()['kiriman'][0];p=next(p for p in k['pelanggan'] if p['id']==rid)
    return k,p

async def all_body(c,rid):
    k,p=await snapshot(c,rid)
    return dict(perintah=str(rid),kiriman_id=k['id'],pelanggan_id=p['pelanggan_id'],dasar=p['dasar'])

async def test_operator_normal_save_8_order2_actual10_retry_and_read_only_preview(pg,gudang,monkeypatch):
    monkeypatch.setenv('PADIFLOW_SIKLUS_OPERATOR_V2','1')
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=320)
    async with c:
        started=await start(c,h,rec.rec.id)
        body=await all_body(c,rec.rec.id)
        preview=await c.post('/api/actions/periksa-catat-muatan',headers=h,json={**body,'semua':True})
        assert preview.status_code==200,preview.text
        async with pg() as db:assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==1
        assert await _stok(pg,gudang)==10000
        done=await c.post('/api/actions/muat-semua',headers=h,json=body)
        assert done.status_code==200,done.text
        s=done.json()['siklus'];cid=s['siklus_id'];assert s['versi_sumber']==1 and s['sumber']['muatan'][0]['berat_kg']=='8000'
        assert await _stok(pg,gudang)==2000
        async with pg() as db:count=await db.scalar(select(func.count()).select_from(ActivityLog))
        stale=await c.post('/api/actions/muat-semua',headers=h,json=body);assert stale.status_code in (400,409)
        async with pg() as db:assert await db.scalar(select(func.count()).select_from(ActivityLog))==count
        tid=await ticket_for(pg,cid);await bind(c,h,cid,tid)
        async with pg() as db:
            await bk.tambah_baris(db,user=await db.get(User,gudang['adm']),rec_id=rec.rec.id,baris=bk.BarisPerintah(tipe='finished_goods',sku_id=gudang['sku'],std_id=gudang['std'],jumlah_karung=80))
        pending=(await machine_source(c,m,cid)).json()
        assert pending['versi_sumber']==1 and not pending['muatan_siklus_sah']
        fresh=await all_body(c,rec.rec.id)
        done=await c.post('/api/actions/muat-semua',headers=h,json=fresh)
        assert done.status_code==200,done.text
        s=done.json()['siklus'];assert s['siklus_id']==cid and s['versi_sumber']==2
        assert s['sumber']['muatan'][0]['berat_kg']=='10000' and s['tiket_id']==tid
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==1
    assert await _stok(pg,gudang)==0

async def test_operator_batch_then_existing_finish_confirms_same_cycle(pg,gudang,monkeypatch):
    monkeypatch.setenv('PADIFLOW_SIKLUS_OPERATOR_V2','1')
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=400)
    async with c:
        started=await start(c,h,rec.rec.id)
        k,p=await snapshot(c,rec.rec.id)
        body=dict(perintah_id=rec.rec.id,kiriman_id=k['id'],konteks=[dict(perintah_id=p['id'],pelanggan_id=p['pelanggan_id'],dasar=p['dasar'])],barang=[dict(perintah_id=p['id'],item_id=rec.baris[0].id,jumlah=200)])
        plan=await c.post('/api/actions/periksa-lembar-muatan',headers=h,json=body)
        assert plan.status_code==200,plan.text
        done=await c.post('/api/actions/simpan-lembar-muatan',headers=h,json={**body,'pemeriksaan':plan.json()['pemeriksaan']})
        assert done.status_code==200,done.text
        state=done.json()['siklus'];cid=state['siklus_id']
        assert state['versi_sumber']==0 and state['sumber'] is None
        assert await _stok(pg,gudang)==5000
        close=await all_body(c,rec.rec.id);close.update(item_ids=[rec.baris[0].id],sebab='Hanya 200 karung benar-benar dimuat, fixture sintetis')
        assert (await c.post('/api/actions/periksa-selesai-muat',headers=h,json=close)).status_code==200
        done=await c.post('/api/actions/selesai-muat',headers=h,json=close)
        assert done.status_code==200,done.text
        state=done.json()['siklus'];assert state['siklus_id']==cid and state['versi_sumber']==1
        assert state['sumber']['muatan'][0]['berat_kg']=='5000'
    assert await _stok(pg,gudang)==5000

async def test_operator_cycle_failure_rolls_back_stock_record_and_receipts(pg,gudang,monkeypatch):
    monkeypatch.setenv('PADIFLOW_SIKLUS_OPERATOR_V2','1')
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=400)
    async def fail(*a,**kw):raise cycle.Konflik('Fixture gagal setelah writer aktual sebelum commit')
    monkeypatch.setattr(cycle,'konfirmasi_muatan',fail)
    async with pg() as db:before=await db.scalar(select(func.count()).select_from(ActivityLog))
    async with c:
        started=await start(c,h,rec.rec.id)
        done=await c.post('/api/actions/muat-semua',headers=h,json=await all_body(c,rec.rec.id))
        assert done.status_code==409,done.text
    assert await _stok(pg,gudang)==10000
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==1
        assert await db.scalar(select(func.count()).select_from(JejakSiklusTimbang))==1
        assert await db.scalar(select(func.count()).select_from(ActivityLog))==before
        assert (await db.get(OutgoingRecord,rec.rec.id)).status=='perintah'
        assert float((await db.get(OutgoingItem,rec.baris[0].id)).berat_kg)==0

@pytest.mark.parametrize('mode',['off','small','manual'])
async def test_operator_legacy_fallback_and_flag_off_unchanged(pg,gudang,monkeypatch,mode):
    monkeypatch.setenv('PADIFLOW_SIKLUS_OPERATOR_V2','0' if mode=='off' else '1')
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=4 if mode=='small' else 320)
    if mode=='manual':
        tid=await _tiket(pg,'KLR-LEGACY-MANUAL-UNCHANGED',barang=8000)
        async with pg() as db:
            (await db.get(OutgoingRecord,rec.rec.id)).timbangan_transaksi_id=tid;await db.commit()
    async with c:
        done=await c.post('/api/actions/muat-semua',headers=h,json=await all_body(c,rec.rec.id))
        assert done.status_code==200,done.text
        assert 'siklus' not in done.json()
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==0
        if mode=='manual':assert (await db.get(OutgoingRecord,rec.rec.id)).timbangan_transaksi_id==tid
    assert await _stok(pg,gudang)==(9900 if mode=='small' else 2000)

async def test_operator_per_item_then_full_save_keeps_cycle_and_permissions(pg,gudang,monkeypatch):
    from tests.pg.test_siklus_timbang_authority import admin_post
    monkeypatch.setenv('PADIFLOW_SIKLUS_OPERATOR_V2','1')
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=320)
    async with c:
        started=await start(c,h,rec.rec.id)
        body=await all_body(c,rec.rec.id)
        assert (await admin_post(c,'/api/actions/muat-semua',body)).status_code==403
        done=await c.post('/api/actions/muat-barang',headers=h,json={**body,'baris':str(rec.baris[0].id),'jumlah':160})
        assert done.status_code==200,done.text
        state=done.json()['siklus'];cid=state['siklus_id']
        assert state['sumber'] is None and state['versi_sumber']==0
        assert await _stok(pg,gudang)==6000
        done=await c.post('/api/actions/muat-semua',headers=h,json=await all_body(c,rec.rec.id))
        assert done.status_code==200,done.text
        assert done.json()['siklus']['siklus_id']==cid and done.json()['siklus']['versi_sumber']==1
    assert await _stok(pg,gudang)==2000

async def test_operator_two_explicit_cycles_never_guess_aggregate_allocation(pg,gudang,monkeypatch):
    from tests.pg.test_siklus_timbang_authority import start
    monkeypatch.setenv('PADIFLOW_SIKLUS_OPERATOR_V2','1')
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=400)
    async with c:
        first=await start(c,h,rec.rec.id)
        second=await start(c,h,rec.rec.id,baru=True,siklus_sebelumnya=first['siklus_id'])
        done=await c.post('/api/actions/muat-semua',headers=h,json=await all_body(c,rec.rec.id))
        assert done.status_code==200,done.text
        assert done.json()['siklus']==dict(status='alokasi_siklus_eksplisit',otomatis=False)
        for state in (first,second):
            current=(await machine_source(c,m,state['siklus_id'])).json()
            assert current['sumber'] is None and not current['muatan_siklus_sah']
    async with pg() as db:assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==2
    assert await _stok(pg,gudang)==0
