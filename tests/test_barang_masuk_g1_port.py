"""Kontrak dispatch/parameter halaman tanpa cluster atau data produksi.

Fake sesi hanya memeriksa panggilan pembaca dan LIMIT; paritas SQL, MVCC dan
RBAC pada PostgreSQL tetap memerlukan fixture native pada gerbang berikutnya.
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from app.services import barang_masuk_daftar as bm

class Hasil:
 def __init__(self,rows):self.rows=rows
 def all(self):return self.rows

class Sesi:
 def __init__(self,count=120):self.count=count;self.sql=[];self.i=0
 async def scalar(self,stmt,params):
  self.sql.append((str(stmt),dict(params)));self.i+=1
  return 7 if self.i==1 else self.count
 async def scalars(self,stmt,params):
  self.sql.append((str(stmt),dict(params)));return Hasil(['Pemasok contoh'])
 async def execute(self,stmt,params):
  self.sql.append((str(stmt),dict(params)))
  ids=list(range(self.count,0,-1))[params['offset']:params['offset']+params['limit']]
  return Hasil([SimpleNamespace(id=i,urut=i,eid=0) for i in ids])

@pytest.fixture
def readers(monkeypatch):
 from app.services import setelan
 monkeypatch.setattr(setelan,'toleransi_nota_persen',AsyncMock(return_value=2))
 async def history(db,**kw):return [{'id':i} for i in kw['ids_tiket']]
 monkeypatch.setattr(bm.masuk,'riwayat',history)
 monkeypatch.setattr(bm.penerimaan_historis,'baca',AsyncMock(return_value=[]))

async def read(db,**kw):
 user=SimpleNamespace(role='operator',default_warehouse_id=11)
 return await bm.daftar(db,g1=True,g2=False,admin=False,status='diterima',user=user,**kw)

@pytest.mark.parametrize('size',[10,20,50,100])
async def test_selected_size_limits_server_rows_and_keeps_totals(readers,size):
 db=Sesi();v=await read(db,batas=size)
 assert len(v['riwayat'])==size and v['batas']==size
 assert [r['id'] for r in v['riwayat']]==list(range(120,120-size,-1))
 assert v['jumlah']==v['total_diterima']==120 and v['nama_saring']==['Pemasok contoh']
 q,params=db.sql[-1];assert params['limit']==size and params['offset']==0
 assert 'halaman_ids AS MATERIALIZED' in q and 'LIMIT :limit OFFSET :offset' in q
 assert all('halaman_ids' not in q for q,_ in db.sql[:-1])
 assert params['lokasi_id']==11

@pytest.mark.parametrize('value',[None,'','bad',-1,0,25,1000,[],{}])
async def test_invalid_size_is_twenty_not_unbounded(readers,value):
 db=Sesi();v=await read(db,batas=value)
 assert v['batas']==20 and len(v['riwayat'])==20 and db.sql[-1][1]['limit']==20

@pytest.mark.parametrize('kw',[dict(halaman=2),dict(halaman=999),dict(cari='nama'),dict(pemasok='Pemasok contoh'),dict(pid=9),dict(jenis='gabah_kering'),dict(pemilik='jasa'),dict(gudang='g1')])
async def test_filtered_or_later_pages_use_native_reader(readers,kw):
 db=Sesi();v=await read(db,**kw)
 q,params=db.sql[-1];assert 'halaman_ids' not in q
 assert params['limit']==20 and params['offset']==(v['halaman']-1)*20
 assert v['jumlah']==120 and v['total_diterima']==120

@pytest.mark.parametrize('size',[10,20,50,100])
@pytest.mark.parametrize('count',[0,9,19,49,99])
async def test_small_scope_has_native_fallback_and_correct_last_page(readers,size,count):
 db=Sesi(count);v=await read(db,batas=size)
 assert len(v['riwayat'])==min(count,size)
 assert v['halaman_akhir']==max(1,(count+size-1)//size)
 assert ('halaman_ids AS MATERIALIZED' in db.sql[-1][0])==(count>=size)
 assert db.sql[-1][1]['limit']==size and v['jumlah']==count
