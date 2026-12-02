"""Oracle jumlah tersisa terpisah dari gross; SQL hanya mengembalikan saldo."""
from decimal import Decimal
from datetime import timedelta
import pytest
from sqlalchemy import select,func,insert
from app.database import now_local
from app.models import (User,OutgoingItem,OutgoingRecord,PolishingProcess,
                        PolishingOutputLog,ByproductStock,FinishedGoodsStock)
from app.services import stok_fifo_baca as s
from tests.pg.test_beras_silo_jumlah_karung import stock,sosoh
from tests.pg.test_kemasan_hasil_samping_silo import setup

pytestmark=pytest.mark.asyncio


async def test_karung_keluar_tidak_muncul_lagi_dan_kg_tepat(pg,sosoh):
    row=await stock(pg,sosoh)
    async with pg() as db:
        u=await db.get(User,sosoh['user']);now=now_local()
        std=(await db.get(FinishedGoodsStock,row['id'])).rice_quality_standard_id
        out=OutgoingRecord(kode='OUT-FIFO-180',tanggal=now.date(),waktu=now,input_by=u.id,status='selesai',warehouse_id=u.default_warehouse_id)
        db.add(out);await db.flush()
        db.add(OutgoingItem(outgoing_record_id=out.id,item_type='finished_goods',product_sku_id=row['sku'],
               rice_quality_standard_id=std,jumlah_karung=180,berat_kg=Decimal('8980.11')))
        await db.commit()
        q=s.packed(db,u,'medium',[None],wid=u.default_warehouse_id)
        total=await s.summary(db,q);rows=await s.rows(db,q)
        assert total['quantity']==20 and total['kg']==Decimal('997.79') and total['count']==1
        assert len(rows)==1 and rows[0]['id']==row['id']


@pytest.mark.parametrize('kind',['broken','menir','reject'])
async def test_curah_tidak_menghitung_paket_dua_kali(pg,sosoh,kind):
    fixture=await setup(pg,sosoh,kind)
    async with pg() as db:
        u=await db.get(User,sosoh['user'])
        q=s.bulk(db,u,kind,[None],wid=fixture['wid'])
        total=await s.summary(db,q)
        assert total['quantity']==202 and total['kg']==202
        rows=await s.rows(db,q)
        assert sorted((r['type'],r['available']) for r in rows)==[('curah',Decimal('100')),('proses',Decimal('102'))]


async def test_10000_lot_sepuluhton_hanya_satu_sumber_sisa_satuton(pg,sosoh):
    size=10000;now=now_local()
    async with pg() as db:
        u=await db.get(User,sosoh['user']);wid=u.default_warehouse_id
        values=[dict(kode_proses=f'QA-FIFO-{i:05d}',status='selesai',waktu_mulai=now+timedelta(seconds=i),
                     waktu_selesai=now+timedelta(seconds=i),created_by=u.id) for i in range(size)]
        ids=(await db.scalars(insert(PolishingProcess).returning(PolishingProcess.id),values)).all()
        await db.execute(insert(PolishingOutputLog),[dict(polishing_process_id=pid,jenis='menir',berat_kg=10000,
                            waktu_update=now,input_by=u.id) for pid in ids])
        await db.execute(insert(ByproductStock),[dict(jenis_produk='menir',source_type='polishing',source_id=pid,
            berat_kg=10000,warehouse_id=wid,tanggal=now.date(),waktu=now+timedelta(seconds=i),input_by=u.id)
            for i,pid in enumerate(ids)])
        r=OutgoingRecord(kode='OUT-FIFO-ONLY-1000',tanggal=now.date(),waktu=now,input_by=u.id,status='selesai',warehouse_id=u.default_warehouse_id)
        db.add(r);await db.flush()
        db.add(OutgoingItem(outgoing_record_id=r.id,item_type='byproduct_curah',jenis_byproduct='menir',
            berat_kg=size*10000-1000))
        await db.commit()
        q=s.bulk(db,u,'menir',[None],wid=wid)
        total=await s.summary(db,q);rows=await s.rows(db,q)
        assert total['quantity']==1000 and total['count']==1
        assert len(rows)==1 and rows[0]['type']=='curah' and rows[0]['available']==1000

from tests.pg.test_kepemilikan_koreksi import world

async def test_urutan_tetap_saat_id_curah_dan_fg_sama(pg,world):
    from app.models import ProductSku
    w=world
    async with pg() as db:
        u=await db.get(User,w['user']);sku=await db.get(ProductSku,w['sku']);sku.kategori='menir'
        fg=await db.get(FinishedGoodsStock,w['source']);fg.curah_kemas_ulang=True;fg.jumlah_karung=0;fg.berat_total_kg=100
        raw=await db.get(ByproductStock,w['broken']);raw.jenis_produk='menir';raw.berat_kg=100;raw.waktu=fg.waktu;raw.warehouse_id=w['wh']
        assert raw.id==fg.id
        out=OutgoingRecord(kode='OUT-FIFO-TIE',tanggal=fg.waktu.date(),waktu=fg.waktu,input_by=u.id,status='selesai',warehouse_id=w['wh'])
        db.add(out);await db.flush();db.add(OutgoingItem(outgoing_record_id=out.id,item_type='byproduct_curah',jenis_byproduct='menir',jasa_id=w['owners'][0],berat_kg=50))
        await db.commit()
        query=s.bulk(db,u,'menir',[w['owners'][0]],wid=w['wh'])
        for _ in range(2):
            rows=await s.rows(db,query)
            assert [(r['type'],r['available']) for r in rows]==[('curah',Decimal('50')),('curah_barang',Decimal('100'))]
