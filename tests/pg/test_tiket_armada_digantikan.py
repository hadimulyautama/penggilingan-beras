"""Synthetic source-reference guard; no identity guessing or stock changes."""
import pytest
from sqlalchemy import text,select,func
from app.models import User,OutgoingRecord,OutgoingItem,ActivityLog
from app.services import barang_keluar as bk
from app.services.pilihan_tiket_armada import tiket_yang_digantikan
from app.web import csrf,internal
from fastapi import HTTPException
from hmu_identitas.model import Akun
from tests.pg.formulir import cap_formulir
from tests.pg.test_barang_keluar import gudang,_tiket,_perintah,_klien,_stok
from tests.pg.test_kiriman_pelanggan import _data,_buat
pytestmark=pytest.mark.asyncio

async def reference(pg,tid,code):
    async with pg() as db:
        await db.execute(text("INSERT INTO timbangan_muatan (transaksi_id,urutan,jenis_kode,nomor_acuan,jumlah_karung,tara_per_karung_kg,berat_acuan_kg) VALUES (:id,1,'BERAS',:code,0,0,8000)"),{'id':tid,'code':code})
        await db.commit()

@pytest.mark.parametrize('grouped',[False,True])
@pytest.mark.parametrize('status',['dimuat','selesai'])
async def test_tiket_sumber_bertiket_lain_hilang_dan_post_basi_ditolak(pg,gudang,grouped,status):
    if grouped:origins=await _buat(pg,gudang,await _data(pg,gudang))
    else:origins=[await _perintah(pg,gudang,karung=20)]
    other=await _perintah(pg,gudang,karung=20)
    old=await _tiket(pg,'KLR-UJI-LAMA');new=await _tiket(pg,'KLR-UJI-AKTIF');free=await _tiket(pg,'KLR-UJI-PERJALANAN-LAIN')
    await reference(pg,old,origins[0].rec.kode)
    async with pg() as db:
        await bk.pilih_tiket_armada(db,user=await db.get(User,gudang['adm']),rec_id=origins[0].rec.id,tiket_id=new)
        for o in origins:(await db.get(OutgoingRecord,o.rec.id)).status=status
        await db.commit()
    before=await _stok(pg,gudang)
    async with await _klien(pg,gudang['adm'],'superseded-ticket') as c:
        for path in ['/api/actions/tiket-armada','/api/actions/timbang-keluar-aktif']:
            response=await c.get(path);assert response.status_code==200,response.text
            ids={v['value'] for v in response.json()}
            assert str(old) not in ids and str(new) not in ids and str(free) in ids
        response=await c.post('/api/actions/pilih-tiket-armada',json={'perintah':str(other.rec.id),'tiket_armada':str(old)},headers={csrf.NAMA_HEADER:cap_formulir(c)})
        assert response.status_code==400 and 'digantikan' in response.json()['detail']
        detail=await c.get('/barang-keluar/'+str(origins[0].rec.id))
        assert detail.status_code==200 and 'KLR-UJI-AKTIF' in detail.text
    async with pg() as db:
        with pytest.raises(bk.BarangKeluarError,match='digantikan'):await bk._tiket_keluar(db,old)
        assert (await db.get(OutgoingRecord,other.rec.id)).timbangan_transaksi_id is None
        for o in origins:assert (await db.get(OutgoingRecord,o.rec.id)).timbangan_transaksi_id==new
        assert (await db.execute(text('SELECT status_transaksi FROM timbangan_transaksi WHERE id=:id'),{'id':old})).scalar_one()=='AKTIF'
    assert await _stok(pg,gudang)==before

@pytest.mark.parametrize('state',['tanpa_tautan','asal_batal'])
async def test_acuan_tanpa_pengganti_aktif_tetap_bisa_dipilih(pg,gudang,state):
    origin=await _perintah(pg,gudang,karung=20);old=await _tiket(pg,'KLR-UJI-TETAP-BEBAS');new=await _tiket(pg,'KLR-UJI-BATAL')
    await reference(pg,old,origin.rec.kode)
    async with pg() as db:
        source=await db.get(OutgoingRecord,origin.rec.id)
        if state=='asal_batal':source.status='batal';source.timbangan_transaksi_id=new
        await db.commit()
        assert not await tiket_yang_digantikan(db,[old])
        assert await bk._tiket_keluar(db,old)
    async with await _klien(pg,gudang['adm'],'not-superseded') as c:
        for path in ['/api/actions/tiket-armada','/api/actions/timbang-keluar-aktif']:
            assert str(old) in {o['value'] for o in (await c.get(path)).json()}

async def test_8t_tambah_perintah_2t_baru_sah_setelah_aktual_dan_retry(pg,gudang,monkeypatch):
    monkeypatch.setattr(internal.settings,'internal_api_token','uji-muatan-versi')
    rec=await _perintah(pg,gudang,karung=320);tid=await _tiket(pg,'KLR-UJI-SATU-PERJALANAN',barang=10010)
    async with pg() as db:
        await bk.pilih_tiket_armada(db,user=await db.get(User,gudang['adm']),rec_id=rec.rec.id,tiket_id=tid)
        await bk.muat_semua(db,user=await db.get(User,gudang['op']),rec_id=rec.rec.id)
        a=Akun(user_id=gudang['op'],username='uji-muatan-timbang',password_hash='synthetic',status='aktif');db.add(a);await db.commit();aid=a.id
    initial=await internal.pengiriman_muatan_tiket(tid,'uji-muatan-versi')
    assert sum(float(i['berat_kg']) for i in initial['muatan'])==8000
    async with pg() as db:
        original=(await db.execute(text('SELECT timbang1_kg,timbang2_kg,berat_barang_kg,total_tara_kg FROM timbangan_transaksi WHERE id=:id'),{'id':tid})).one()
        await bk.tambah_baris(db,user=await db.get(User,gudang['adm']),rec_id=rec.rec.id,baris=bk.BarisPerintah(tipe='finished_goods',sku_id=gudang['sku'],std_id=gudang['std'],jumlah_karung=80))
        assert await db.scalar(select(func.sum(OutgoingItem.berat_kg)).where(OutgoingItem.outgoing_record_id==rec.rec.id))==8000
        assert await db.scalar(select(func.sum(OutgoingItem.berat_perintah_kg)).where(OutgoingItem.outgoing_record_id==rec.rec.id))==10000
    with pytest.raises(HTTPException) as held:
        await internal.pengiriman_muatan_tiket(tid,'uji-muatan-versi')
    assert held.value.status_code==409
    assert await _stok(pg,gudang)==2000
    async with pg() as db:await bk.muat_semua(db,user=await db.get(User,gudang['op']),rec_id=rec.rec.id)
    latest=await internal.pengiriman_muatan_tiket(tid,'uji-muatan-versi')
    assert latest['kode_perintah']==initial['kode_perintah'] and latest['sidik_sumber']!=initial['sidik_sumber']
    assert sum(float(i['berat_kg']) for i in latest['muatan'])==10000
    with pytest.raises(HTTPException) as stale:
        await internal.verifikasi_pengiriman_tiket(tid,aid,'uji-muatan-versi',internal.VerifikasiTiketReq(sidik_sumber=initial['sidik_sumber']))
    assert stale.value.status_code==409
    done=await internal.verifikasi_pengiriman_tiket(tid,aid,'uji-muatan-versi',internal.VerifikasiTiketReq(sidik_sumber=latest['sidik_sumber']))
    assert done['selesai']
    async with pg() as db:events=await db.scalar(select(func.count()).select_from(ActivityLog))
    again=await internal.verifikasi_pengiriman_tiket(tid,aid,'uji-muatan-versi',internal.VerifikasiTiketReq(sidik_sumber=latest['sidik_sumber']))
    assert again['selesai']
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(ActivityLog))==events
        assert (await db.get(OutgoingRecord,rec.rec.id)).timbangan_transaksi_id==tid
        assert await db.scalar(text('SELECT count(*) FROM timbangan_transaksi'))==1
        assert (await db.execute(text('SELECT timbang1_kg,timbang2_kg,berat_barang_kg,total_tara_kg FROM timbangan_transaksi WHERE id=:id'),{'id':tid})).one()==original
    assert await _stok(pg,gudang)==0
