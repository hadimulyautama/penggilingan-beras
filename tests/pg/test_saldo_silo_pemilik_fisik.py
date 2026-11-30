"""Saldo operasional semua pemilik mengikuti clamp per kategori native.

Saldo bertanda pada tujuh arus tetap utuh. Jasa adalah satu kategori, bukan
clamp per pesanan. Jalur transaksi tidak boleh mengambil memo halaman lama.
"""
from decimal import Decimal as D
import pytest
from sqlalchemy import select,event
from app.database import now_local
from app.models import (User,Silo,Pelanggan,Jasa,PkGudang2Intake,OutgoingRecord,OutgoingItem)
from app.penggilingan.gudang2 import service as g2
from tests.pg.test_pk_karung import dunia
from tests.pg.test_saldo_silo_berkelompok import halaman
from tests.pg.test_halaman_bertahap import _sidik
pytestmark=pytest.mark.asyncio

async def riwayat(db,actor,sid,amount,owner,code):
    now=now_local()
    db.add(PkGudang2Intake(sumber_tipe='beli_luar',tujuan='silo',silo_id=sid,
        warehouse_id=actor.default_warehouse_id,berat_kg=max(D('10'),D(str(amount))),jasa_id=owner,
        tanggal_masuk=now.date(),waktu_masuk=now,input_by=actor.id))
    out=OutgoingRecord(kode=code,jasa_id=owner,tanggal=now.date(),waktu=now,input_by=actor.id,status='selesai')
    db.add(out);await db.flush()
    db.add(OutgoingItem(outgoing_record_id=out.id,item_type='pk_g2',silo_id=sid,
        berat_kg=max(D('10'),D(str(amount)))-D(str(amount)),jasa_id=owner))
    return out

async def pemilik(db):
    customer=Pelanggan(nama_pelanggan='Pemilik saldo fisik uji');db.add(customer);await db.flush()
    orders=[Jasa(kode=f'JAS-FISIK-{i}',pelanggan_id=customer.id) for i in range(2)]
    db.add_all(orders);await db.flush();return [x.id for x in orders]

@pytest.mark.parametrize('pabrik,jasa',[(40.25,-.25),(-.25,40.25),(0,40.25),(40.25,0),(-.25,-.10),(40.25,10.01)])
@pytest.mark.parametrize('method',['GET','POST'])
async def test_saldo_semua_menjaga_kategori_dan_lokasi(pg,dunia,pabrik,jasa,method):
    async with pg() as db:
        actor=await db.get(User,dunia[0]);sid=(await g2.get_g2_silo(db,'A')).id
        ids=await pemilik(db)
        await riwayat(db,actor,sid,pabrik,None,'OUT-FISIK-PABRIK')
        await riwayat(db,actor,sid,jasa,ids[0],'OUT-FISIK-JASA')
        await db.commit()
    before=await _sidik(pg)
    async with pg() as db:
        async def read():
            result=await g2._saldo_silo_halaman(db,'semua')
            assert result[sid]==pytest.approx(max(0,pabrik)+max(0,jasa))
            assert result[sid]==await g2.hitung_stok_silo(db,sid)
            assert all(v==0 for key,v in result.items() if key!=sid)
            # The signed accounting stream is unchanged, including deficits.
            raw=(await db.execute(select(*g2._kolom_saldo_silo(sid,'semua')))).one()
            assert sum(float(raw[i]) for i in (0,1,2,5,6))-float(raw[3])-float(raw[4])==pytest.approx(pabrik+jasa)
        await halaman(read,method)
    assert await _sidik(pg)==before

async def test_jasa_tetap_satu_kategori_bukan_per_pesanan(pg,dunia):
    async with pg() as db:
        actor=await db.get(User,dunia[0]);sid=(await g2.get_g2_silo(db,'A')).id
        ids=await pemilik(db)
        await riwayat(db,actor,sid,-.25,ids[0],'OUT-JASA-NEGATIF')
        await riwayat(db,actor,sid,40.25,ids[1],'OUT-JASA-POSITIF');await db.commit()
    for method in ('GET','POST'):
        async with pg() as db:
            assert (await halaman(lambda:g2._saldo_silo_halaman(db,'semua'),method))[sid]==40.0

@pytest.mark.parametrize('operation',['new','dirty','deleted'])
async def test_pending_tidak_memakai_memo_lama_dan_rollback(pg,dunia,monkeypatch,operation):
    from app.performa import pasang_penghitung
    # Mesin fixture memasang invalidator INSERT/UPDATE/DELETE runtime yang
    # sama dengan aplikasi, bukan cache atau aturan invalidasi tiruan.
    pasang_penghitung(pg.kw['bind'])
    async with pg() as db:
        actor=await db.get(User,dunia[0]);sid=(await g2.get_g2_silo(db,'A')).id
        ids=await pemilik(db)
        await riwayat(db,actor,sid,-.25,ids[0],'OUT-DIRTY-JASA')
        now=now_local()
        row=PkGudang2Intake(sumber_tipe='beli_luar',tujuan='silo',silo_id=sid,
            warehouse_id=actor.default_warehouse_id,berat_kg=40.25,tanggal_masuk=now.date(),waktu_masuk=now,input_by=actor.id)
        db.add(row);await db.commit();rid=row.id
    before=await _sidik(pg)
    async with pg() as db:
        row=await db.get(PkGudang2Intake,rid)
        async def read():
            assert (await g2._saldo_silo_halaman(db,'semua'))[sid]==40.25
            # Populate owner memo first, then force an unflushed change.
            await g2._saldo_silo_halaman(db,'pabrik');await g2._saldo_silo_halaman(db,'jasa')
            expected=0 if operation=='deleted' else 41.25
            if operation=='new':
                db.add(PkGudang2Intake(sumber_tipe='beli_luar',tujuan='silo',silo_id=sid,
                    warehouse_id=actor.default_warehouse_id,berat_kg=1,tanggal_masuk=now.date(),waktu_masuk=now,input_by=actor.id))
            elif operation=='dirty':row.berat_kg=41.25
            else:await db.delete(row)
            def forbidden(*args):raise AssertionError('Pending native read reached grouped/memo path')
            with monkeypatch.context() as patch:
                patch.setattr(g2,'_query_saldo_silo_berkelompok',forbidden)
                sql=[]
                def count(conn,cursor,statement,parameters,context,many):
                    if statement.lstrip().upper().startswith('SELECT') and 'FROM silo' in statement:sql.append(statement)
                engine=pg.kw['bind'].sync_engine;event.listen(engine,'before_cursor_execute',count)
                try:assert (await g2._saldo_silo_halaman(db,'semua'))[sid]==expected
                finally:event.remove(engine,'before_cursor_execute',count)
                assert len(sql)==1
            assert not db.new and not db.dirty and not db.deleted  # autoflush happened
            assert (await g2._saldo_silo_halaman(db,'semua'))[sid]==expected
        await halaman(read)
        await db.rollback()
    assert await _sidik(pg)==before
    async with pg() as db:assert (await halaman(lambda:g2._saldo_silo_halaman(db,'semua')))[sid]==40.25
