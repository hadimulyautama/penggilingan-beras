"""Adapter kartu harus setara ORM; writer/koreksi memakai default lama."""
import asyncio
from datetime import datetime,timezone,timedelta
from decimal import Decimal as D
import json
import pytest
from sqlalchemy import event,select,update,func,text
from app.models import User,Silo,PkPurchaseBatch,PkGudang2Intake,PkTumpukanToSilo
from app.penggilingan.gudang2.service import komposisi_bahan_silo
from app.services.komposisi_pk_baca import gerak_pk_tumpukan
from tests.pg.test_pk_karung import dunia
from tests.pg.test_halaman_bertahap import _sidik
from tests.pg.test_koreksi_bahan_berjalan import running,save
pytestmark=pytest.mark.asyncio
AT=datetime(2026,11,20,8,tzinfo=timezone.utc)


async def prepare(pg,dunia,karung=1,bobot=D('100'),batal=None,n=1,code='01'):
    async with pg()as db:
        u=await db.get(User,dunia[0]);sid=await db.scalar(select(Silo.id).where(Silo.warehouse_id==u.default_warehouse_id).order_by(Silo.id))
        b=PkPurchaseBatch(kode_batch='PKB-BACA-'+code,supplier_id=dunia[1],berat_total_kg=bobot,jumlah_karung=3 if karung is not None else None,
            tanggal_pembelian=AT.date(),waktu_pembelian=AT,input_by=u.id,sumber_berat='manual',warehouse_id=u.default_warehouse_id,
            dibatalkan_pada=AT if batal=='batch'else None)
        db.add(b);await db.flush()
        i=PkGudang2Intake(sumber_tipe='beli_luar',pk_purchase_batch_id=b.id,tujuan='ditumpuk',berat_kg=bobot,
            tanggal_masuk=AT.date(),waktu_masuk=AT,input_by=u.id,warehouse_id=u.default_warehouse_id,dibatalkan_pada=AT if batal=='intake'else None)
        db.add(i);await db.flush();moves=[]
        for index in range(n):
            r=PkTumpukanToSilo(kode_pindah=f'PTS-BACA-{code}-{index:04}',pk_gudang2_intake_id=i.id,silo_id=sid,
                berat_timbang_kg=D('25.01')if karung is None else None,jumlah_karung=karung,
                tanggal=AT.date(),waktu=AT,input_by=u.id,dibatalkan_pada=AT if batal=='pindah'else None)
            db.add(r);moves.append(r)
        await db.commit();return sid,b.id,i.id,[r.id for r in moves]


async def parity(pg,sid,**kw):
    async with pg()as db:a=await komposisi_bahan_silo(db,sid,**kw)
    async with pg()as db:b=await komposisi_bahan_silo(db,sid,baca_ringkas=True,**kw)
    assert json.dumps(a,sort_keys=True)==json.dumps(b,sort_keys=True)
    return a


@pytest.mark.parametrize('karung,bobot,batal',[(None,D('25.01'),None),(1,D('100'),None),(2,D('100'),None),
    (1,None,None),(1,D('100'),'batch'),(1,D('100'),'intake'),(1,D('100'),'pindah'),(None,D('25.01'),'intake')])
async def test_decimal_urutan_filter_cermin_dan_SQL_utama(pg,dunia,karung,bobot,batal):
    sid,*_=await prepare(pg,dunia,karung,bobot,batal,n=8)
    before=await _sidik(pg);queries=[]
    def captured(conn,cursor,statement,params,ctx,many):
        if statement.startswith('SELECT pk_tumpukan_to_silo.jasa_id,'):queries.append((statement,params))
    e=pg.kw['bind'].sync_engine;event.listen(e,'after_cursor_execute',captured)
    try:
        await parity(pg,sid);await parity(pg,sid,sampai=AT-timedelta(seconds=1));await parity(pg,sid,target_kg=5)
    finally:event.remove(e,'after_cursor_execute',captured)
    assert len(queries)==6 and queries[::2]==queries[1::2]
    assert await _sidik(pg)==before


async def test_chunk500_dan_urutan_asli(pg,dunia):
    sid,*_=await prepare(pg,dunia,bobot=D('0.03'),n=1001);before=await _sidik(pg)
    async with pg()as db:expected=[(r.waktu,r.berat_kg)for r in (await db.scalars(select(PkTumpukanToSilo).where(PkTumpukanToSilo.silo_id==sid))).all()]
    params=[]
    def capture(conn,cursor,statement,p,ctx,many):
        if statement.startswith('SELECT pk_tumpukan_to_silo_1.id,'):params.append(p)
    e=pg.kw['bind'].sync_engine;event.listen(e,'after_cursor_execute',capture)
    try:
        async with pg()as db:assert await gerak_pk_tumpukan(db,sid)==expected
    finally:event.remove(e,'after_cursor_execute',capture)
    assert [len(p)for p in params]==[500,500,1]
    assert await _sidik(pg)==before


async def test_tie_bobot_berbeda_karung_dan_kg_tetap_tidak_diurut_ulang(pg,dunia):
    sid,*_=await prepare(pg,dunia,n=3)
    await prepare(pg,dunia,karung=2,bobot=D('0.07'),n=3,code='02')
    await prepare(pg,dunia,karung=None,n=3,code='03')
    before=await _sidik(pg)
    async with pg()as db:
        native=[(r.waktu,r.berat_kg)for r in(await db.scalars(select(PkTumpukanToSilo).where(PkTumpukanToSilo.silo_id==sid))).all()]
    async with pg()as db:assert await gerak_pk_tumpukan(db,sid)==native
    assert len({w for _,w in native})==3
    await parity(pg,sid,target_kg=42.31);assert await _sidik(pg)==before


@pytest.mark.parametrize('state',['move','batch','dirty','new'])
async def test_state_session_tidak_ditimpa(pg,dunia,state):
    sid,bid,_,ids=await prepare(pg,dunia,karung=None);before=await _sidik(pg)
    async with pg()as db:
        if state in ('move','dirty'):
            r=await db.get(PkTumpukanToSilo,ids[0])
            if state=='dirty':r.berat_timbang_kg=D('17.23')
        elif state=='batch':r=await db.get(PkPurchaseBatch,bid)
        else:db.add(Silo(nama_silo='Belum disimpan'))
        with db.no_autoflush:
            assert await gerak_pk_tumpukan(db,sid)is None
            a=await komposisi_bahan_silo(db,sid);b=await komposisi_bahan_silo(db,sid,baca_ringkas=True);assert a==b
        await db.rollback()
    assert await _sidik(pg)==before


@pytest.mark.parametrize('model_name',['pindah','intake','batch'])
async def test_batal_di_antara_dua_baca_setara_nullable_native(pg,dunia,model_name):
    sid,bid,iid,mids=await prepare(pg,dunia)
    model,ident={'pindah':(PkTumpukanToSilo,mids[0]),'intake':(PkGudang2Intake,iid),'batch':(PkPurchaseBatch,bid)}[model_name]
    async with pg()as db:old=await db.scalar(select(model.updated_at).where(model.id==ident))
    e=pg.kw['bind'].sync_engine;values=[]
    for compact in [False,True]:
        fired=[False]
        async def cancel():
            async with pg()as other:
                await other.execute(update(model).where(model.id==ident).values(dibatalkan_pada=AT,updated_at=old));await other.commit()
        def before(conn,cursor,statement,params,ctx,many):
            if not fired[0]and statement.startswith('SELECT pk_tumpukan_to_silo_1.id'):
                fired[0]=True;conn.connection.dbapi_connection.run_async(lambda raw:cancel())
        event.listen(e,'before_cursor_execute',before)
        try:
            async with pg()as db:values.append(await komposisi_bahan_silo(db,sid,baca_ringkas=compact))
            assert fired[0]
        finally:
            event.remove(e,'before_cursor_execute',before)
            async with pg()as db:
                await db.execute(update(model).where(model.id==ident).values(dibatalkan_pada=None,updated_at=old));await db.commit()
    assert values[0]==values[1]


async def test_cancel_lookup_tidak_ada_hasil_parsial_pool_pulih(pg,dunia):
    sid,*_=await prepare(pg,dunia,bobot=D('0.03'),n=501);before=await _sidik(pg);e=pg.kw['bind'].sync_engine;checked=[0]
    def checkout(*a):checked[0]+=1
    def checkin(*a):checked[0]-=1
    event.listen(e.pool,'checkout',checkout);event.listen(e.pool,'checkin',checkin)
    try:
        with pytest.raises(asyncio.CancelledError):
            async with pg()as db:
                original=db.execute;calls=[0]
                async def execute(stmt,*a,**kw):
                    if str(stmt).startswith('SELECT pk_tumpukan_to_silo_1.id'):
                        calls[0]+=1
                        if calls[0]==2:raise asyncio.CancelledError()
                    return await original(stmt,*a,**kw)
                db.execute=execute
                await gerak_pk_tumpukan(db,sid)
        assert checked[0]==0;await parity(pg,sid);assert checked[0]==0
    finally:
        event.remove(e.pool,'checkout',checkout);event.remove(e.pool,'checkin',checkin)
    assert await _sidik(pg)==before


async def test_cancel_driver_saat_lookup_lambat_pool_dapat_dipakai_lagi(pg,dunia):
    sid,*_=await prepare(pg,dunia,n=8);before=await _sidik(pg)
    async def read():
        async with pg()as db:
            original=db.execute
            async def execute(stmt,*a,**kw):
                if str(stmt).startswith('SELECT pk_tumpukan_to_silo_1.id'):
                    # Hanya fixture: perlambat SELECT lookup yang benar di PG.
                    # Tidak mengubah query produk atau menyaring error aktif.
                    stmt=stmt.add_columns(func.pg_sleep(0.5))
                return await original(stmt,*a,**kw)
            db.execute=execute
            await gerak_pk_tumpukan(db,sid)
    task=asyncio.create_task(read());observed=False
    try:
        for _ in range(100):
            async with pg()as db:
                observed=bool(await db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid() AND state='active' AND query LIKE '%pg_sleep%'") ))
            if observed:break
            await asyncio.sleep(0.01)
        assert observed,'Must observe actual in-flight driver query before cancellation'
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):await task
    await parity(pg,sid);assert await _sidik(pg)==before


async def test_dua_koreksi_aktif_dengan_auto_packing_dan_baca_tidak_menulis(pg,running):
    uid,kode,mid,it=running
    async with pg()as db:sid=await db.scalar(select(PkTumpukanToSilo.silo_id).where(PkTumpukanToSilo.id==mid))
    for jumlah,key in [(56,'komposisi-koreksi-pertama'),(54,'komposisi-koreksi-kedua')]:
        await save(pg,uid,kode,bahan=[dict(id=mid,sumber=str(it),jumlah=jumlah)],key=key)
        before=await _sidik(pg);await parity(pg,sid);assert await _sidik(pg)==before
    from app.services import stok
    async with pg()as db:
        broken=next(k for k in await stok.stok_produk(db)if k.jenis=='broken')
        assert broken.sisa_kg==200 and broken.jumlah_karung_otomatis>=0
