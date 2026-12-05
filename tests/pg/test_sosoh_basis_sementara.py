"""Basis proses aktif dari input diketahui; bukan syarat sisa final."""
from decimal import Decimal
import pytest
from sqlalchemy import event,select
from app.models import PolishingProcess,PolishingSiloUsage
from app.penggilingan.gudang2 import polishing as p
from tests.pg.test_pk_karung import dunia,batch_baru,pindah
from tests.pg.test_riwayat_giling import _klien
from tests.pg.test_form_selesai_penyosohan import fakta
from tests.pg.formulir import cap_formulir
pytestmark=pytest.mark.asyncio

@pytest.fixture
async def ongoing(pg,dunia):
 async with pg() as db:
  user,batch,it=await batch_baru(db,dunia,n=100,w=Decimal('12907.49'))
  await pindah(db,user,it,60,silo='A');await pindah(db,user,it,40,silo='B')
  proc=(await p.mulai_penyosohan(db,user=user,nama_silos=['A','B'])).proc
  await p.catat_output(db,user=user,kode=proc.kode_proses,jenis='premium',berat_kumulatif=5100)
  await db.commit()
  return dict(uid=user.id,kode=proc.kode_proses,pid=proc.id,warehouse='Gudang karung')

@pytest.mark.parametrize('role',['admin','operator','superadmin'])
async def test_bahan_karung_diketahui_sebelum_sisa_final(pg,ongoing,role):
 w=ongoing;before=await fakta(pg);reads=[]
 def readonly(conn,cursor,sql,*_):
  assert sql.lstrip().startswith('SELECT'), 'Membaca neraca tidak menulis data'
  reads.append(sql)
 engine=pg.kw['bind'].sync_engine
 async with await _klien(pg,peran=role,gudang=w['warehouse']) as c:
  event.listen(engine,'before_cursor_execute',readonly)
  try:r=await c.get('/api/actions/sosoh-ringkas/'+w['kode'])
  finally:event.remove(engine,'before_cursor_execute',readonly)
  assert r.status_code==200,r.text
  d=r.json();n=d['neraca_lembar']
  assert d['aktif'] and not d['sisa_lengkap'] and all(u['dinamis'] and u['sisa'] is None for u in d['sumber'])
  assert d['sementara']['bahan']==pytest.approx(12907.49)
  assert n['bahan_kg']==pytest.approx(12907.49) and n['beras_kg']==5100
  assert n['beras_persen']==pytest.approx(5100/12907.49*100)
  assert n['susut_kg']==pytest.approx(7807.49) and n['susut_persen']==pytest.approx(7807.49/12907.49*100)
  assert n['sementara'] and next(h for h in n['hasil'] if h['jenis']=='premium')['persen']==n['beras_persen']
  assert d['rendemen'] is None  # Nilai final tidak dipalsukan demi tampilan.
  assert not d['siap']
  blocked=await c.post('/api/actions/sosoh-ringkas/'+w['kode']+'/selesai/periksa',json={'dasar':d['dasar']},headers={'X-CSRF-Token':cap_formulir(c)})
  assert blocked.status_code==409,blocked.text
  response=await c.post('/api/actions/sosoh-ringkas/'+w['kode']+'/neraca/pratinjau',json={'dasar':d['dasar'],'hasil':[{'jenis':'premium','total':5500}]},headers={'X-CSRF-Token':cap_formulir(c)})
  assert response.status_code==200,response.text
  v=response.json();assert v['bahan_kg']==n['bahan_kg'] and v['beras_kg']==5500 and v['susut_kg']==pytest.approx(7407.49)
  assert v['beras_persen']==pytest.approx(5500/12907.49*100)
 assert await fakta(pg)==before
 async with pg() as db:
  assert (await db.get(PolishingProcess,w['pid'])).status=='proses'
  assert all(u.berat_akhir_kg is None for u in (await db.scalars(select(PolishingSiloUsage).where(PolishingSiloUsage.polishing_process_id==w['pid']))))
