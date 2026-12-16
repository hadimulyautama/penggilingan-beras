"""Curah pabrik terdaftar: sisa kemas ulang asli, reservasi, aktual dan retry."""
import asyncio
from decimal import Decimal as D
import pytest
from sqlalchemy import select
from app.models import User, FinishedGoodsStock, OutgoingRecord, OutgoingItem
from app.services import barang_keluar as bk, kemas_ulang as ku
from app.services import beras_curah_keluar as bc
from app.services.pilihan_barang_keluar import urai
from tests.pg.test_stok_produk_jasa import sosoh_jasa
from tests.pg.test_kemas_ulang import awal
from tests.pg.test_keluar_cepat import payload
from tests.pg.test_barang_keluar import _klien
from hmu_identitas.peran import SUPERADMIN
pytestmark = pytest.mark.asyncio

async def siapkan(pg,g,*,jasa=False):
    req,sku,std=await awal(pg,g,jasa)
    async with pg() as db:
        u=await db.get(User,g['user']);u.role=SUPERADMIN;await db.commit()
        await ku.simpan(db,user=u,**{**req,'ukuran':25,'jumlah_baru':3})
        rows=list((await db.scalars(select(FinishedGoodsStock).where(
            FinishedGoodsStock.curah_kemas_ulang.is_(True),
            FinishedGoodsStock.jasa_id.is_not_distinct_from(g['jasa_id'] if jasa else None)))).all())
        assert len(rows)==1 and D(str(rows[0].berat_total_kg))==25
        return sku,std,rows[0].id

async def saldo(pg,sku,std,**kw):
    async with pg() as db:return sum((n for _,n,_ in await bc.sumber(db,sku,std,**kw)),D(0))

async def pesan(pg,g,sku,std,qty=16):
    async with pg() as db:
        b=await urai(db,f'bc:{sku}|{std or ""}',qty)
        rs=await bk.buat_kiriman(db,user=await db.get(User,g['user']),kelompok=[(g['pelanggan_id'],[b])])
        return rs[0]

async def test_api_reservasi_aktual_retry_saldo_dan_konsumen(pg,sosoh_jasa):
    g=sosoh_jasa;sku,std,fid=await siapkan(pg,g);key=f'bc:{sku}|{std or ""}'
    from app.penggilingan.inventory.finished_goods import hitung_stok_finished_goods
    from app.services.stok import stok_produk
    from tests.pg.formulir import cap_formulir
    from app.web import csrf
    async with pg() as db:
        before=next(k.sisa_kg for k in await stok_produk(db) if k.jenis=='medium')
        packed=await hitung_stok_finished_goods(db,sku,std);assert packed['kg']==175
    async with await _klien(pg,g['user'],'curah16_admin') as c:
        page=await c.get('/barang-keluar/baru');assert page.status_code==200
        headers={csrf.NAMA_HEADER:cap_formulir(c)}
        opts=await c.get('/api/actions/barang-bisa-keluar');assert opts.status_code==200
        options=opts.json();values=[x['value'] for x in options]
        assert key in values and f'bj:{sku}|{std or ""}' in values
        label=next(x['label'] for x in options if x['value']==key)
        assert 'curah' in label and 'biasa 25 kg' not in label
        assert 'cr:medium' not in values and 'cr:beras_putih' not in values
        body={'pelanggan':str(g['pelanggan_id']),'barang':[{'pilih':key,'jumlah':16}]}
        prev=await c.post('/api/actions/pratinjau-kiriman',json=body,headers=headers)
        assert prev.status_code==200,prev.text
        m=prev.json()['sumber'][key];assert m['satuan']=='kg' and m['kg_per_unit']==1 and m['fisik']==m['tersedia']==25
        r=await pesan(pg,g,sku,std)
        assert r.rec.kiriman_id is None and r.rec.timbangan_transaksi_id is None
        assert r.baris[0].item_type=='fg_curah' and await saldo(pg,sku,std)==9
        prev=await c.post('/api/actions/pratinjau-kiriman',json=body,headers=headers)
        assert prev.status_code==200,prev.text
        m=prev.json()['sumber'][key];assert m['fisik']==25 and m['tersedia']==9 and m['terikat']==16
        async with pg() as db:
            assert await hitung_stok_finished_goods(db,sku,std)==packed
            free=next(o for o in await ku.pilihan(db,sku,std,None,g['user']) if o['id']==fid and o['curah'])
            assert D(str(free['jumlah']))==9
        page=await c.get(f'/barang-keluar/{r.rec.id}')
        assert page.status_code==200 and 'Konfirmasi barang keluar' in page.text and 'curah' in page.text
        data=await payload(pg,r);data['perintah']=str(data.pop('rec_id'))
        headers={csrf.NAMA_HEADER:cap_formulir(c)}
        out=await c.post('/api/actions/konfirmasi-keluar-cepat',json=data,headers=headers)
        assert out.status_code==200,out.text
        assert await saldo(pg,sku,std)==9
        retry=await c.post('/api/actions/konfirmasi-keluar-cepat',json=data,headers=headers)
        assert retry.status_code==400,retry.text
        assert await saldo(pg,sku,std)==9
    async with pg() as db:
        rec=await db.get(OutgoingRecord,r.rec.id);assert rec.status=='selesai' and rec.timbangan_transaksi_id is None
        assert D(str((await db.get(FinishedGoodsStock,fid)).berat_total_kg))==25
        it=await db.get(OutgoingItem,r.baris[0].id);assert D(str(it.berat_kg))==16 and not it.jumlah_karung
        assert await hitung_stok_finished_goods(db,sku,std)==packed
        after=next(k.sisa_kg for k in await stok_produk(db) if k.jenis=='medium')
        assert D(str(before))-D(str(after))==16

async def test_dua_pemesanan_tidak_mengambil_kg_yang_sama(pg,sosoh_jasa):
    g=sosoh_jasa;sku,std,_=await siapkan(pg,g)
    rs=await asyncio.gather(pesan(pg,g,sku,std),pesan(pg,g,sku,std),return_exceptions=True)
    assert sum(isinstance(x,bk.HasilPerintah) for x in rs)==1,rs
    assert sum(isinstance(x,bk.BarangKeluarError) for x in rs)==1,rs
    assert await saldo(pg,sku,std)==9
    async with pg() as db:
        with pytest.raises(bk.BarangKeluarError):
            await bk.buat_perintah(db,user=await db.get(User,g['user']),pelanggan_id=g['pelanggan_id'],
                baris=[bk.BarisPerintah(tipe='fg_curah',sku_id=sku,std_id=std,berat_kg=5)]*2)

async def test_titipan_tidak_ditawarkan_untuk_penjualan_pabrik(pg,sosoh_jasa):
    g=sosoh_jasa;sku,std,_=await siapkan(pg,g,jasa=True)
    assert await saldo(pg,sku,std)==0 and await saldo(pg,sku,std,jasa_id=g['jasa_id'])==25
    async with pg() as db:
        assert not await bc.pilihan(db)
        with pytest.raises(bk.BarangKeluarError):await bk.buat_kiriman(db,user=await db.get(User,g['user']),
            kelompok=[(g['pelanggan_id'],[bk.BarisPerintah(tipe='fg_curah',sku_id=sku,std_id=std,berat_kg=16)])])

@pytest.mark.parametrize('value,qty',[('bc:0|',16),('bc:-1|',16),('bc:1|bad',16),('bc:1|2|3',16),('bc:1|',0),('bc:1|',-1),('bc:1|',float('nan')),('bc:1|',16.001)])
async def test_tolak_pilihan_tidak_sah(pg,value,qty):
    async with pg() as db:
        with pytest.raises((bk.BarangKeluarError,ValueError)):await urai(db,value,qty)

async def test_mutu_lokasi_dan_saldo_fisik_dijaga(pg,sosoh_jasa):
    g=sosoh_jasa;sku,std,_=await siapkan(pg,g)
    from app.models import Warehouse
    async with pg() as db:
        b=bk.BarisPerintah(tipe='fg_curah',sku_id=sku,std_id=std,berat_kg=16)
        assert (await bk.tersedia(db,b))[0]==25
        assert (await bk.tersedia(db,bk.BarisPerintah(tipe='fg_curah',sku_id=sku,std_id=2147483647,berat_kg=16)))[0]==0
        other=Warehouse(nama_gudang='Gudang uji terpisah',kode_fungsi=None);db.add(other);await db.flush()
        assert (await bk.tersedia(db,b,warehouse_id=other.id))[0]==0
    with pytest.raises(bk.BarangKeluarError):await pesan(pg,g,sku,std,25.1)

@pytest.mark.parametrize('total,kw',[(200,{}),(16,{'kiriman':True}),(16,{'tiket':True}),(16,{'jasa':True})])
async def test_curah_baru_hanya_jalur_lokal(total,kw):
    with pytest.raises(bk.BarangKeluarError):bk._pastikan_curah_lokal(True,total,**kw)
    bk._pastikan_curah_lokal(False,total,**kw)
