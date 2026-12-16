"""Synthetic editor entry points: available choices, stale submit, original detail."""
from uuid import uuid4
import pytest
from sqlalchemy import select,func
from app.models import User,OutgoingRecord,DrafKeluar
from app.services import barang_keluar as bk
from app.web import csrf
from tests.pg.formulir import cap_formulir
from tests.pg.test_barang_keluar import gudang,_klien,_armada_uji,_perintah,_stok
from tests.pg.test_kiriman_pelanggan import _data,_buat
pytestmark=pytest.mark.asyncio

@pytest.mark.parametrize('status',['perintah','dimuat','selesai'])
async def test_editor_api_tiket_tertaut_dan_draf_basi_tetap_aman(pg,gudang,status):
    data=await _data(pg,gudang);rs=await _buat(pg,gudang,data)
    other=await _perintah(pg,gudang,pembeli='Penerima lain')
    tid=await _armada_uji(pg,'KLR-EDITOR-TERTAUT',None)
    free=await _armada_uji(pg,'KLR-EDITOR-BEBAS',None)
    before=await _stok(pg,gudang)
    async with await _klien(pg,gudang['adm'],'editor-ticket') as c:
        headers={csrf.NAMA_HEADER:cap_formulir(c)}
        first=await c.get('/api/actions/tiket-armada');assert first.status_code==200
        assert str(tid) in [o['value'] for o in first.json()]
        bind=await c.post('/api/actions/pilih-tiket-armada',json={'perintah':str(rs[0].rec.id),'tiket_armada':str(tid)},headers=headers)
        assert bind.status_code==200,bind.text
        async with pg() as db:
            for result in rs:(await db.get(OutgoingRecord,result.rec.id)).status=status
            await db.commit()
        for query in ['',f'?induk={rs[0].rec.id}',f'?induk={other.rec.id}']:
            available=await c.get('/api/actions/tiket-armada'+query);assert available.status_code==200
            assert str(tid) not in [o['value'] for o in available.json()]
            assert str(free) in [o['value'] for o in available.json()]
        for result in rs:
            detail=await c.get('/barang-keluar/'+str(result.rec.id));assert detail.status_code==200
            assert 'KLR-EDITOR-TERTAUT' in detail.text
        stale=await c.post('/api/actions/pilih-tiket-armada',json={'perintah':str(other.rec.id),'tiket_armada':str(tid)},headers=headers)
        assert stale.status_code==400 and 'sudah dipilih' in stale.json()['detail']
        # The draft publishing endpoint used by the actual editor also rejects
        # a value that was still free when the form was first opened.
        ident=uuid4();draft={**data,'tiket_armada':str(tid)}
        saved=await c.put('/api/actions/draf-perintah/'+str(ident),json={'revisi':0,'kiriman':str(uuid4()),'isi':draft},headers=headers)
        assert saved.status_code==200,saved.text
        published=await c.post('/api/actions/draf-perintah/'+str(ident)+'/terbitkan',json={'revisi':1},headers=headers)
        assert published.status_code==400 and 'sudah dipilih' in published.json()['detail']
    async with pg() as db:
        linked=list(await db.scalars(select(OutgoingRecord).where(OutgoingRecord.timbangan_transaksi_id==tid)))
        assert len(linked)==2 and {r.kiriman_id for r in linked}=={rs[0].rec.kiriman_id}
        assert (await db.get(OutgoingRecord,other.rec.id)).timbangan_transaksi_id is None
        assert await db.scalar(select(func.count()).select_from(OutgoingRecord))==3
        d=await db.get(DrafKeluar,str(ident));assert d.isi==draft and d.perintah_id is None
    assert await _stok(pg,gudang)==before

async def test_daftar_armada_tetap_menolak_operator(pg,gudang):
    async with await _klien(pg,gudang['op'],'editor-ticket-operator',mode='operator') as c:
        response=await c.get('/api/actions/tiket-armada')
        assert response.status_code==403
