"""Canonical synthetic drying factories, owned loopback fixture only."""
from pathlib import Path
from datetime import datetime,timedelta,timezone
import json,os,time,uuid
import pytest
from sqlalchemy import select,text,func
pytest_plugins=['tests.pg.conftest']
from tests.pg.test_riwayat_pengeringan import pabrik,_lot_selesai,_ke_silo
from tests.pg.test_ruang_perusahaan import siapkan,aktifkan,konfigurasi
from tests.pg.test_tiket_antrean_produksi import _klien
@pytest.fixture(scope='session')
def _skema_head():
 from tests.pg.conftest import _url
 cfg=json.loads(Path(os.environ['DRYING_FIXTURE_CONFIG']).read_text());url=_url();assert url==cfg['databases'][os.environ['GS_COMPANY']]['url'];return url
@pytest.mark.asyncio
async def test_owned_seed(pg,pabrik,pemakai,monkeypatch):
 from app.models import DryingLot,JedaProses,JedaCatatan,Warehouse
 from app.web import security,csrf
 from hmu_identitas.ruang_data import RuangData
 from hmu_identitas import token
 cfg=json.loads(Path(os.environ['DRYING_FIXTURE_CONFIG']).read_text());company=int(os.environ['GS_COMPANY']);owner=cfg['owner'];assert company in (141,142) and os.environ['UJI_PG_URL']==cfg['databases'][str(company)]['url']
 codes=[]
 for i in range(8):
  code=await _lot_selesai(pg,pabrik,masuk_kg=1000);codes.append(code)
  if i<7:await _ke_silo(pg,pabrik,code)
 async with pg() as db:
  rows=list(await db.scalars(select(DryingLot).where(DryingLot.kode_lot.in_(codes)).order_by(DryingLot.id)));assert len(rows)==8
  ids=[r.id for r in rows]
  for k,lot in enumerate(rows):
   y=2021+(k%5);lot.waktu_mulai_pengeringan=datetime(y,11,6,tzinfo=timezone.utc);lot.waktu_selesai_pengeringan=datetime(y,11,7,8,tzinfo=timezone.utc);lot.waktu_mulai_pendinginan=lot.waktu_selesai_pengeringan;lot.waktu_selesai_pendinginan=datetime(y,11,8,tzinfo=timezone.utc)
   for i in range(250):
    at=datetime(y,11,7,5,30,tzinfo=timezone.utc)+timedelta(seconds=i*3)
    j=JedaProses(jenis='pengeringan',drying_lot_id=lot.id,mulai=at,sebab='SYN '+owner+' drying '+str(k)+'-'+str(i),dicatat_oleh=pemakai.id,created_at=at)
    if i==0:j.selesai=at+timedelta(seconds=1)
    if i%11==0:j.dibatalkan_pada=at+timedelta(seconds=1)
    db.add(j);await db.flush()
    if i%3==0:
     act=['hentikan','lanjutkan','kondisi','akhir_proses','penutupan_lama','catatan_lama'][(i//3)%6]
     db.add(JedaCatatan(jeda_id=j.id,aksi=act,waktu_kejadian=at,dicatat_pada=at+timedelta(seconds=60),sebab=j.sebab,catatan='synthetic' if i%2 else '',alasan_terlambat='synthetic' if i%5==0 else '',dicatat_oleh=pemakai.id))
  pending=DryingLot(kode_lot='SYN-PENDING',dryer_id=rows[-1].dryer_id,status='selesai',created_by=pemakai.id,waktu_mulai_pengeringan=datetime(2021,11,6,tzinfo=timezone.utc),waktu_selesai_pengeringan=datetime(2021,11,7,tzinfo=timezone.utc),waktu_mulai_pendinginan=datetime(2021,11,7,tzinfo=timezone.utc));db.add(pending);await db.flush();pending_id=pending.id
  await db.execute(text("SELECT setval(pg_get_serial_sequence('hmu_companies','id'),:n,false)"),{'n':company});await db.commit()
 base=await siapkan(pg);room=RuangData(base.company_id,str(uuid.uuid5(uuid.NAMESPACE_URL,owner+str(company)+'drying')),int(time.time())+7200);await aktifkan(pg,room);konfigurasi(monkeypatch,room)
 async with pg() as db:wh={w.kode_fungsi:w.id for w in await db.scalars(select(Warehouse)) if w.kode_fungsi in ('g1','g2')}
 cookies={}
 for name,role,wid in [('admin','admin',None),('g1','operator',wh['g1']),('g2','operator',wh['g2'])]:
  client=await _klien(pg,role=role,gudang_id=wid);cookies[name]=client.cookies.get(security.NAMA_COOKIE);assert cookies[name];await client.aclose()
 aid,ver=security.baca_token(cookies['admin']);cookies['foreign']=token.buat_token(security._kunci(),akun_id=aid,versi=ver,umur_detik=3600,ekstra={'company_id':company+1,'ruang_id':room.ruang_id})
 from app.services.riwayat_jeda import riwayat_jeda
 async with pg() as db:
  oracle={str(page):await riwayat_jeda(db,jenis='pengeringan',id_=ids[0],params={'halaman_jeda':str(page)}) for page in (1,2,7,13,999,-1)}
  count=int(await db.scalar(select(func.count()).select_from(JedaProses)));notes=int(await db.scalar(select(func.count()).select_from(JedaCatatan)))
 assert (count,notes)==(2000,672)
 out=Path(os.environ['DRYING_FIXTURE_CONFIG']).parent/('fixture-'+str(company)+'.json');assert not out.exists();out.write_text(json.dumps({'owner':owner,'company':company,'ids':ids,'pending_id':pending_id,'oracle':oracle,'row_counts':{'jeda_proses':count,'jeda_catatan':notes},'cookie_name':security.NAMA_COOKIE,'cookies':cookies,'csrf_cookie_name':csrf.NAMA_COOKIE,'csrf_cookie':csrf.terbitkan_baru(),'env':{'HMU_COMPANY_ID':str(company),'HMU_RUANG_DATA':room.ruang_id,'HMU_SESI_LAMA_SAMPAI':str(room.sesi_lama_sampai)}}));out.chmod(0o600)
