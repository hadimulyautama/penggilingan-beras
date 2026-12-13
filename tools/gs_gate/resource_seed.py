"""One synthetic seed test, using canonical source9bb fixtures; never production."""
from pathlib import Path
from datetime import datetime,timedelta,timezone
import json,os,time,uuid
import pytest
from sqlalchemy import select,text,func
from tests.pg.test_riwayat_giling import pabrik,_giling_selesai
from tests.pg.test_riwayat_sosoh import _sosoh_selesai
from tests.pg.test_ruang_perusahaan import siapkan,aktifkan,konfigurasi
from tests.pg.test_tiket_antrean_produksi import _klien
pytestmark=pytest.mark.asyncio
async def test_owned_resource_seed(pg,pabrik,pemakai,monkeypatch):
    from app.models import MillingProcess,PolishingProcess,JedaProses,JedaCatatan,Warehouse
    from app.services.seed import seed_master
    from app.web import security
    from hmu_identitas.ruang_data import RuangData
    from hmu_identitas import token
    owner=os.environ['GS_OWNER'];company=int(os.environ['GS_COMPANY']);shape=json.loads(os.environ['GS_SHAPE'])
    assert company in (141,142) and shape=={'name':'medium','processes_per_kind':8,'jeda_per_process':250}
    await seed_master();codes={'giling':[],'sosoh':[]}
    for _ in range(shape['processes_per_kind']):
        codes['giling'].append(await _giling_selesai(pg,pabrik));codes['sosoh'].append(await _sosoh_selesai(pg,pemakai.id,hasil=(('medium',6500),)))
    ids={}
    async with pg() as db:
        for kind,model in [('giling',MillingProcess),('sosoh',PolishingProcess)]:
            rows=list(await db.scalars(select(model).where(model.kode_proses.in_(codes[kind])).order_by(model.id)))
            assert len(rows)==shape['processes_per_kind'];ids[kind]=rows[0].id
            for proc_number,proc in enumerate(rows):
                year=2021+(proc_number%5)
                proc.waktu_mulai=datetime(year,11,6,tzinfo=timezone.utc);proc.waktu_selesai=datetime(year,11,8,tzinfo=timezone.utc)
                for i in range(shape['jeda_per_process']):
                    at=datetime(year,11,7,5,30,tzinfo=timezone.utc)+timedelta(seconds=i*3)
                    fk={'milling_process_id':proc.id} if kind=='giling' else {'polishing_process_id':proc.id}
                    j=JedaProses(jenis='giling' if kind=='giling' else 'penyosohan',mulai=at,sebab='SYN '+owner+' '+kind+' '+str(i),dicatat_oleh=pemakai.id,created_at=at,**fk)
                    db.add(j);await db.flush()
                    if i%3==0:db.add(JedaCatatan(jeda_id=j.id,aksi='hentikan',waktu_kejadian=at,dicatat_pada=at,sebab=j.sebab,catatan='synthetic',alasan_terlambat='',dicatat_oleh=pemakai.id))
                    if i%11==0:j.dibatalkan_pada=at+timedelta(seconds=1)
        await db.execute(text("SELECT setval(pg_get_serial_sequence('hmu_companies','id'),:n,false)"),{'n':company});await db.commit()
    base=await siapkan(pg);room=RuangData(base.company_id,str(uuid.uuid5(uuid.NAMESPACE_URL,owner+str(company)+shape['name'])),int(time.time())+3600)
    await aktifkan(pg,room);konfigurasi(monkeypatch,room)
    async with pg() as db:warehouses={w.kode_fungsi:w.id for w in await db.scalars(select(Warehouse)) if w.kode_fungsi in ('g1','g2')}
    cookies={}
    for name,role,wid in [('admin','admin',None),('g1','operator',warehouses['g1']),('g2','operator',warehouses['g2'])]:
        c=await _klien(pg,role=role,gudang_id=wid);cookies[name]=c.cookies.get(security.NAMA_COOKIE);await c.aclose()
    aid,ver=security.baca_token(cookies['admin']);cookies['foreign']=token.buat_token(security._kunci(),akun_id=aid,versi=ver,umur_detik=3600,ekstra={'company_id':company+1,'ruang_id':room.ruang_id})
    async with pg() as db:row_counts={'jeda_proses':int(await db.scalar(select(func.count()).select_from(JedaProses))),'jeda_catatan':int(await db.scalar(select(func.count()).select_from(JedaCatatan)))}
    assert row_counts=={'jeda_proses':4000,'jeda_catatan':1344},'fixture exact accepted volume'
    out=Path(os.environ['GS_CFG']);assert out.parent==Path('/proof') and not out.exists()
    out.write_text(json.dumps({'owner':owner,'company':company,'shape':shape,'row_counts':row_counts,'ids':ids,'cookie_name':security.NAMA_COOKIE,'cookies':cookies,'env':{'HMU_COMPANY_ID':str(company),'HMU_RUANG_DATA':room.ruang_id,'HMU_SESI_LAMA_SAMPAI':str(room.sesi_lama_sampai)}}));out.chmod(0o600)
