"""Delta konsumen saldo, undo, hak akses dan bentuk retur tipe curah baru."""
from decimal import Decimal as D
import pytest
from sqlalchemy import select
from app.models import User,FinishedGoodsStock,OutgoingRecord
from app.services import barang_keluar as bk
from tests.pg.test_stok_produk_jasa import sosoh_jasa
from tests.pg.test_beras_curah_keluar import siapkan,pesan,saldo
from tests.pg.test_keluar_cepat import payload
from tests.pg.test_barang_keluar import _undo,_klien
pytestmark=pytest.mark.asyncio

async def serahkan(pg,g,r):
    data=await payload(pg,r)
    async with pg() as db:return await bk.konfirmasi_keluar_cepat(db,user=await db.get(User,g['user']),**data)

async def test_semua_pembaca_curah_dan_undo_memakai_saldo_yang_sama(pg,sosoh_jasa):
    from app.services import kepemilikan as kp,transfer_barang_sumber as tf
    g=sosoh_jasa;sku,std,fid=await siapkan(pg,g);r=await pesan(pg,g,sku,std)
    ident={'sku':sku,'std':std}
    async with pg() as db:
        row=await db.get(FinishedGoodsStock,fid)
        assert dict((x.id,n) for x,n in await kp.free_rows(db,'curah_barang',ident,None))[fid]==9
        assert (await kp.balance(db,'curah_barang',ident,None))['kg']==25
        assert await tf.bebas(db,row,'curah_barang')==9
    await serahkan(pg,g,r)
    async with pg() as db:
        row=await db.get(FinishedGoodsStock,fid)
        assert dict((x.id,n) for x,n in await kp.free_rows(db,'curah_barang',ident,None))[fid]==9
        assert (await kp.balance(db,'curah_barang',ident,None))['kg']==9
        assert await tf.bebas(db,row,'curah_barang')==9
    await _undo(pg,g['user']);await _undo(pg,g['user'])
    assert await saldo(pg,sku,std,pending=False)==25
    assert await saldo(pg,sku,std)==9

async def test_operator_tidak_mendapat_katalog_atau_form_penjualan(pg,sosoh_jasa):
    g=sosoh_jasa;await siapkan(pg,g)
    async with pg() as db:
        u=await db.get(User,g['user']);u.role='operator';await db.commit()
    async with await _klien(pg,g['user'],'curah_op',mode='operator') as c:
        assert (await c.get('/api/actions/barang-bisa-keluar')).status_code==403
        assert (await c.get('/barang-keluar/baru')).status_code==403

async def test_retur_curah_kg_bukan_karung_dan_flag_lama_tetap(pg,sosoh_jasa,monkeypatch):
    from app.services import retur_pengajuan as rt
    g=sosoh_jasa;sku,std,_=await siapkan(pg,g);r=await pesan(pg,g,sku,std);await serahkan(pg,g,r)
    async with pg() as db:
        items,used=await rt.sisa_asal(db,r.rec.id);iid=items[0].id
        monkeypatch.setattr(rt,'RETUR_AKTUAL_AKTIF',False)
        with pytest.raises(ValueError):await rt.susun_muatan(db,items,used,{iid:'6'})
        monkeypatch.setattr(rt,'RETUR_AKTUAL_AKTIF',True)
        result=await rt.susun_muatan(db,items,used,{iid:'6'})
        assert len(result)==1
        m=result[0];assert m['item_type']=='fg_curah' and m['sku_id']==sku and m['quality_id']==std
        assert m['jumlah_karung']==0 and D(m['berat_kg'])==6
        with pytest.raises(ValueError):await rt.susun_muatan(db,items,used,{iid:'6'},bentuk_item={iid:'kemasan'})
        with pytest.raises(ValueError):await rt.susun_muatan(db,items,used,{iid:'16.01'})
    assert await saldo(pg,sku,std)==9

async def test_cookie_perusahaan_lain_ditolak_pada_pilihan_curah(pg,sosoh_jasa,monkeypatch):
    from tests.pg.test_ruang_perusahaan import siapkan as ruang_siapan,aktifkan,konfigurasi,B
    from hmu_identitas import token
    from hmu_identitas.ruang_data import pasang_pagar
    from app.web import security
    g=sosoh_jasa;sku,std,_=await siapkan(pg,g)
    async with await _klien(pg,g['user'],'curah_scope') as c:
        old=c.cookies.get(security.NAMA_COOKIE)
        ruang=await ruang_siapan(pg);await aktifkan(pg,ruang);konfigurasi(monkeypatch,ruang)
        async with pg() as db:pasang_pagar(db.bind,wajib=True)
        assert (await c.get('/api/actions/barang-bisa-keluar')).status_code==200
        aid,version=security.baca_token(old)
        wrong=token.buat_token(security._kunci(),akun_id=aid,versi=version,umur_detik=3600,ekstra={'company_id':ruang.company_id+1,'ruang_id':B})
        c.cookies.set(security.NAMA_COOKIE,wrong)
        resp=await c.get('/api/actions/barang-bisa-keluar',follow_redirects=False)
        assert resp.status_code in (401,403,302,303)
        assert 'bc:' not in resp.text

async def test_compat_rollback_menahan_input_baru_tetapi_saldo_lama_tetap9(pg,sosoh_jasa,monkeypatch):
    import inspect,ast
    from sqlalchemy import func
    from app.services import beras_curah_keluar as bc,kepemilikan as kp
    g=sosoh_jasa;sku,std,_=await siapkan(pg,g);r=await pesan(pg,g,sku,std)
    source=inspect.getsource(bk._pastikan_curah_lokal)
    condition='if ada_curah and (jasa or kiriman or tiket or not 0 < total < MUATAN_KECIL_TANPA_TIKET_KG):'
    assert source.count(condition)==1
    ns=dict(bk.__dict__);exec(compile(source.replace(condition,'if ada_curah:'),'<compat-rollback>','exec'),ns)
    monkeypatch.setattr(bk,'_pastikan_curah_lokal',ns['_pastikan_curah_lokal'])
    ns={};exec(compile('async def pilihan(db):\n    return []\n','<compat-rollback>','exec'),ns)
    monkeypatch.setattr(bc,'pilihan',ns['pilihan'])
    async with await _klien(pg,g['user'],'curah_compat') as c:
        opts=await c.get('/api/actions/barang-bisa-keluar');assert opts.status_code==200
        values=[v['value'] for v in opts.json()]
        assert not any(v.startswith('bc:') for v in values)
        assert f'bj:{sku}|{std or ""}' in values
    with pytest.raises(bk.BarangKeluarError):await pesan(pg,g,sku,std,5)
    assert await saldo(pg,sku,std)==9
    await serahkan(pg,g,r)
    assert await saldo(pg,sku,std)==9
    with pytest.raises(bk.BarangKeluarError):await serahkan(pg,g,r)
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(OutgoingRecord))==1
        assert (await kp.balance(db,'curah_barang',{'sku':sku,'std':std},None))['kg']==9


async def test_curah_nonberas_tetap_terbaca_tetapi_bukan_pilihan_beras(pg,sosoh_jasa):
    from app.models import ProductSku
    from app.services import beras_curah_keluar as bc,kemas_ulang as ku,kepemilikan as kp
    g=sosoh_jasa;sku,std,fid=await siapkan(pg,g)
    async with pg() as db:
        product=await db.get(ProductSku,sku);product.kategori='menir'
        for row in await db.scalars(select(FinishedGoodsStock).where(FinishedGoodsStock.product_sku_id==sku)):
            row.rice_quality_standard_id=None
        await db.commit()
    async with pg() as db:
        assert sum(n for _,n,_ in await bc.sumber(db,sku,None))==25
        assert (await kp.balance(db,'curah_barang',{'sku':sku,'std':None},None))['kg']==25
        opts=await ku.pilihan(db,sku,None,None,g['user'])
        assert next(o['jumlah'] for o in opts if o['id']==fid and o['curah'])==25
        assert not any(v['value']==f'bc:{sku}|' for v in await bc.pilihan(db))
    with pytest.raises(bk.BarangKeluarError,match='beras curah'):
        await pesan(pg,g,sku,None)


async def test_penerimaan_retur_curah_kg_idempoten_dan_saldo_konsisten(pg,sosoh_jasa,monkeypatch):
    from sqlalchemy import text,func
    from app.models import OutgoingItem,CustomerReturn,CustomerReturnItem
    from app.services import retur_pengajuan as rt,retur_penerimaan as rp
    from app.penggilingan.inventory.finished_goods import hitung_stok_finished_goods
    g=sosoh_jasa;sku,std,fid=await siapkan(pg,g);r=await pesan(pg,g,sku,std)
    await serahkan(pg,g,r);assert await saldo(pg,sku,std)==9
    monkeypatch.setattr(rt,'RETUR_AKTUAL_AKTIF',True)
    async with pg() as db:
        iid=await db.scalar(select(OutgoingItem.id).where(OutgoingItem.outgoing_record_id==r.rec.id))
        # Existing return fixture requires the legacy direction column width.
        # This alteration is confined to the disposable synthetic database.
        await db.execute(text('ALTER TABLE timbangan_transaksi ALTER COLUMN arah TYPE varchar(16)'))
        tid=await db.scalar(text("""INSERT INTO timbangan_transaksi
            (kode,tanggal,arah,jenis_kode,timbang1_kg,timbang2_kg,berat_barang_kg,status_tiket,status_transaksi,pelanggan_id)
            VALUES ('RET-CURAH-UJI',CURRENT_DATE,'RETUR_MASUK','RETUR_PELANGGAN',100,94,6,'SELESAI','AKTIF',:pid) RETURNING id"""),{'pid':g['pelanggan_id']})
        proposal=await rt.simpan(db,pengiriman_id=r.rec.id,tiket_id=tid,jumlah={iid:'6'},pelaku_id=g['user'])
        await db.commit();pid=proposal.id
    async with pg() as db:
        receipt=await rp.periksa_dan_terima(db,pid);assert receipt is not None
        await db.commit();receipt_id=receipt.id
    async with pg() as db:
        again=await rp.periksa_dan_terima(db,pid);assert again.id==receipt_id
        await db.commit()
        assert await db.scalar(select(func.count()).select_from(CustomerReturn))==1
        item=await db.scalar(select(CustomerReturnItem).where(CustomerReturnItem.customer_return_id==receipt_id))
        assert item.jumlah_karung==0 and D(str(item.berat_total_kg))==6
        row=await db.get(FinishedGoodsStock,item.finished_goods_stock_id)
        assert row.curah_kemas_ulang and row.jumlah_karung==0 and D(str(row.berat_total_kg))==6
        assert (await hitung_stok_finished_goods(db,sku,std))['kg']==175
    assert await saldo(pg,sku,std)==15


async def perintah_kemasan_selesai(pg,g,sku,std):
    from app.services.pilihan_barang_keluar import urai
    async with pg() as db:
        b=await urai(db,f'bj:{sku}|{std or ""}',1)
        rs=await bk.buat_kiriman(db,user=await db.get(User,g['user']),kelompok=[(g['pelanggan_id'],[b])])
    r=rs[0];await serahkan(pg,g,r);return r


@pytest.mark.parametrize('batas',['tiket','kiriman','200kg'])
async def test_koreksi_curah_tetap_lokal_dan_tidak_mutasi(pg,sosoh_jasa,batas):
    from uuid import uuid4
    from sqlalchemy import func
    from app.models import KirimanKeluar,OutgoingItem,KoreksiPengiriman
    from app.web import csrf
    from tests.pg.formulir import cap_formulir
    from tests.pg.test_barang_keluar import _tiket
    from tests.pg.test_koreksi_pengiriman_selesai import request
    g=sosoh_jasa;sku,std,_=await siapkan(pg,g)
    r=await perintah_kemasan_selesai(pg,g,sku,std)
    if batas=='tiket':
        tid=await _tiket(pg,'CURAH-KOREKSI-TIKET',barang=25)
        async with pg() as db:
            rec=await db.get(OutgoingRecord,r.rec.id);rec.timbangan_transaksi_id=tid;await db.commit()
    elif batas=='kiriman':
        async with pg() as db:
            parent=KirimanKeluar();db.add(parent);await db.flush()
            rec=await db.get(OutgoingRecord,r.rec.id);rec.kiriman_id=parent.id;await db.commit()
    qty=200 if batas=='200kg' else 16
    req=await request(pg,r.rec.id,jumlah=qty,pilih=f'bc:{sku}|{std or ""}')
    async with await _klien(pg,g['user'],'curah_koreksi_'+batas) as c:
        headers={csrf.NAMA_HEADER:cap_formulir(c)}
        for aksi in ('periksa','simpan'):
            body=dict(req,kunci=uuid4().hex)
            if aksi=='simpan':body['dasar']='stale-test-proof'
            response=await c.post(f'/api/actions/koreksi-pengiriman/{r.rec.id}/{aksi}',json=body,headers=headers)
            assert response.status_code==409,response.text
            assert 'PadiFlow' in response.json()['detail']
    assert await saldo(pg,sku,std)==25
    async with pg() as db:
        item=await db.scalar(select(OutgoingItem).where(OutgoingItem.outgoing_record_id==r.rec.id))
        assert item.item_type=='finished_goods' and D(str(item.berat_kg))==25
        assert await db.scalar(select(func.count()).select_from(KoreksiPengiriman))==0


async def test_koreksi_curah_lokal_sah_tetap_bisa_disimpan(pg,sosoh_jasa):
    from uuid import uuid4
    from app.web import csrf
    from tests.pg.formulir import cap_formulir
    from tests.pg.test_koreksi_pengiriman_selesai import request
    g=sosoh_jasa;sku,std,_=await siapkan(pg,g)
    r=await perintah_kemasan_selesai(pg,g,sku,std)
    req=await request(pg,r.rec.id,jumlah=16,pilih=f'bc:{sku}|{std or ""}')
    async with await _klien(pg,g['user'],'curah_koreksi_lokal') as c:
        headers={csrf.NAMA_HEADER:cap_formulir(c)};body=dict(req,kunci=uuid4().hex)
        result=await c.post(f'/api/actions/koreksi-pengiriman/{r.rec.id}/periksa',json=body,headers=headers)
        assert result.status_code==200,result.text
        body['dasar']=result.json()['dasar']
        saved=await c.post(f'/api/actions/koreksi-pengiriman/{r.rec.id}/simpan',json=body,headers=headers)
        assert saved.status_code==200,saved.text
    assert await saldo(pg,sku,std)==9


@pytest.mark.parametrize('jumlah_curah',[None,'0'])
async def test_retur_kemasan_campuran_lolos_saat_flag_curah_mati(pg,sosoh_jasa,monkeypatch,jumlah_curah):
    from app.services import retur_pengajuan as rt
    from app.services.pilihan_barang_keluar import urai
    g=sosoh_jasa;sku,std,_=await siapkan(pg,g)
    async with pg() as db:
        rice=await urai(db,f'bc:{sku}|{std or ""}',16)
        bag=await urai(db,f'bj:{sku}|{std or ""}',1)
        rs=await bk.buat_kiriman(db,user=await db.get(User,g['user']),kelompok=[(g['pelanggan_id'],[rice,bag])])
    r=rs[0];await serahkan(pg,g,r)
    monkeypatch.setattr(rt,'RETUR_AKTUAL_AKTIF',False)
    async with pg() as db:
        items,used=await rt.sisa_asal(db,r.rec.id)
        curah=next(i for i in items if i.item_type=='fg_curah');bag=next(i for i in items if i.item_type=='finished_goods')
        jumlah={bag.id:'1'}
        if jumlah_curah is not None:jumlah[curah.id]=jumlah_curah
        result=await rt.susun_muatan(db,items,used,jumlah)
        assert len(result)==1 and result[0]['item_type']=='finished_goods'
        assert result[0]['jumlah_karung']==1 and D(result[0]['berat_kg'])==25
        with pytest.raises(ValueError):await rt.susun_muatan(db,items,used,{curah.id:'1'})
    assert await saldo(pg,sku,std)==9
