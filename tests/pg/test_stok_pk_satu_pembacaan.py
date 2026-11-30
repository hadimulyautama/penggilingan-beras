"""Saldo/label use one native observation; no cross-call/request cache."""
from decimal import Decimal as D
import pytest
from sqlalchemy import event,select
from app import performa
from app.models import PkGudang2Intake,PkTumpukanToSilo
from app.penggilingan.gudang2 import service as g2
from app.services import stok
from tests.pg.test_pk_karung import dunia,batch_baru,pindah
from tests.pg.test_saldo_silo_berkelompok import halaman
from tests.pg.test_halaman_bertahap import _sidik
pytestmark=pytest.mark.asyncio

@pytest.mark.parametrize('n,w,sumber,expected',[(10,500,'timbangan',D('400')),(10,None,'perkiraan',None),(None,D('10.25'),'timbangan',D('8'))])
async def test_metadata_saldo_karung_kg_dan_bobot_belum_ada(pg,dunia,n,w,sumber,expected):
    async with pg() as db:
        u,b,it=await batch_baru(db,dunia,n=n,w=w,sumber=sumber)
        if n:await pindah(db,u,it,2)
        else:await g2.pindah_tumpukan_ke_silo(db,user=u,intake_id=it.id,nama_silo='A',berat=D('2.25'))
        iid=it.id
    before=await _sidik(pg)
    async with pg() as db:
        it=await db.get(PkGudang2Intake,iid)
        saldo,gerak=await g2.sisa_tumpukan_dan_gerak_banyak(db,[it])
        assert saldo=={iid:expected}
        assert gerak=={iid:(2,D(0)) if n else (0,D('2.25'))}
        assert await g2.sisa_tumpukan_banyak(db,[it])==saldo
    assert await _sidik(pg)==before

async def test_sumber_kosong_tanpa_query_dan_stok_kosong(pg,dunia):
    queries=[];engine=pg.kw['bind'].sync_engine
    def observe(*args):queries.append(args[2])
    async with pg() as db:
        event.listen(engine,'before_cursor_execute',observe)
        try:
            assert await g2.sisa_tumpukan_banyak(db,[])=={}
            assert await g2.sisa_tumpukan_dan_gerak_banyak(db,[])==({},{})
            assert queries==[]
        finally:event.remove(engine,'before_cursor_execute',observe)
        assert await stok.pk_gudang2(db)==[]

@pytest.mark.parametrize('operation',['new','dirty','deleted'])
async def test_pembacaan_get_tetap_segar_setelah_flush_dan_rollback(pg,dunia,operation):
    async with pg() as db:
        u,b,it=await batch_baru(db,dunia,n=10,w=500);await pindah(db,u,it,2)
        iid=it.id;sid=(await g2.get_g2_silo(db,'A')).id
        mid=await db.scalar(select(PkTumpukanToSilo.id).where(PkTumpukanToSilo.pk_gudang2_intake_id==iid))
    before=await _sidik(pg)
    async with pg() as db:
        it=await db.get(PkGudang2Intake,iid);move=await db.get(PkTumpukanToSilo,mid)
        async def read():
            first=await g2.sisa_tumpukan_dan_gerak_banyak(db,[it]);assert first==({iid:D(400)},{iid:(2,D(0))})
            if operation=='new':
                from app.database import now_local
                db.add(PkTumpukanToSilo(kode_pindah='PTS-READ-PENDING',pk_gudang2_intake_id=iid,silo_id=sid,jumlah_karung=1,berat_kg=None,tanggal=now_local().date(),waktu=now_local(),input_by=dunia[0]))
            elif operation=='dirty':move.jumlah_karung=3
            else:await db.delete(move)
            expected=({iid:D(500)},{}) if operation=='deleted' else ({iid:D(350)},{iid:(3,D(0))})
            assert await g2.sisa_tumpukan_dan_gerak_banyak(db,[it])==expected
            await db.flush()
            assert await g2.sisa_tumpukan_dan_gerak_banyak(db,[it])==expected
            assert first==({iid:D(400)},{iid:(2,D(0))})  # returned values stay an observation
            await db.rollback();await db.refresh(it)
            assert await g2.sisa_tumpukan_dan_gerak_banyak(db,[it])==first
        await halaman(read)
    assert await _sidik(pg)==before

async def test_daftar_sumber_dan_sesi_tidak_berbagi_hasil(pg,dunia):
    async with pg() as db:
        u,b,a=await batch_baru(db,dunia,n=10,w=500,kode='PKB-READ-A');await pindah(db,u,a,2)
        u,b,b=await batch_baru(db,dunia,n=10,w=1000,kode='PKB-READ-B');await pindah(db,u,b,1,'B')
        aid,bid=a.id,b.id
        mid=await db.scalar(select(PkTumpukanToSilo.id).where(PkTumpukanToSilo.pk_gudang2_intake_id==aid))
    async with pg() as one,pg() as two:
        a=await one.get(PkGudang2Intake,aid);b=await one.get(PkGudang2Intake,bid)
        other=await two.get(PkGudang2Intake,aid)
        async def read():
            assert (await g2.sisa_tumpukan_dan_gerak_banyak(one,[a]))[0]=={aid:D(400)}
            assert (await g2.sisa_tumpukan_dan_gerak_banyak(one,[b]))[0]=={bid:D(900)}
            move=await one.get(PkTumpukanToSilo,mid);move.jumlah_karung=3;await one.flush()
            assert (await g2.sisa_tumpukan_dan_gerak_banyak(one,[a]))[0]=={aid:D(350)}
            assert (await g2.sisa_tumpukan_dan_gerak_banyak(two,[other]))[0]=={aid:D(400)}
        await halaman(read);await one.rollback();await two.rollback()

async def test_native_write_commit_dan_batal_terlihat_di_get_berikutnya(pg,dunia):
    from app.services.undo import _undo_pindah_tumpukan
    async with pg() as db:
        u,b,it=await batch_baru(db,dunia,n=10,w=500);iid=it.id
        await pindah(db,u,it,2)
        mid=await db.scalar(select(PkTumpukanToSilo.id).where(PkTumpukanToSilo.pk_gudang2_intake_id==iid))
    async def read():
        async with pg() as db:
            it=await db.get(PkGudang2Intake,iid)
            return await halaman(lambda:g2.sisa_tumpukan_dan_gerak_banyak(db,[it]))
    first=await read();assert first==({iid:D(400)},{iid:(2,D(0))})
    async with pg() as db:
        await _undo_pindah_tumpukan(db,mid);await db.commit()
    assert await read()==({iid:D(500)},{})
    assert first==({iid:D(400)},{iid:(2,D(0))})

async def test_kartu_karung_tidak_menjumlah_ulang_untuk_label(pg,dunia):
    async with pg() as db:
        u,b,it=await batch_baru(db,dunia,n=10,w=500);await pindah(db,u,it,2);iid=it.id
    sql=[];engine=pg.kw['bind'].sync_engine
    def observe(conn,cursor,statement,params,ctx,many):
        if statement.startswith('SELECT pk_tumpukan_to_silo.pk_gudang2_intake_id,') and 'sum(pk_tumpukan_to_silo.jumlah_karung)' in statement:sql.append(statement)
    async with pg() as db:
        event.listen(engine,'before_cursor_execute',observe)
        try:cards=await halaman(lambda:stok.pk_gudang2(db))
        finally:event.remove(engine,'before_cursor_execute',observe)
    card=next(c for c in cards if c.intake_id==iid)
    assert card.tersedia==400 and '8 karung' in card.ringkasan_karung
    assert len(sql)==1 and sql[0].count('sum(')==2
    assert 'pk_tumpukan_to_silo.dibatalkan_pada IS NULL' in sql[0]
