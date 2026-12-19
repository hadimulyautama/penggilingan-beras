"""Cancel sample metadata only; result/identity/material preservation and one audit."""
import asyncio,copy,json,os
from datetime import datetime,timezone,timedelta
from decimal import Decimal
import httpx,pytest,pytest_asyncio
from sqlalchemy import select,text
from app.database import now_local
from app.models import User,SampelQcSosoh,PolishingProcess,PolishingOutputLog,ProduksiAkun
from app.services import qc_sosoh as native
from app.web import jeda_kondisi_rust as shared,qc_sosoh_batal_rust as bridge
from tests.pg.test_qc_sosoh_sampel_rust import world as take_world,process_world,proses,gudang2,post as take,rows,snapshot
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.formulir import cap_formulir
pytestmark=pytest.mark.asyncio
async def post(w,p=None,replay=False):return await w['c'].post('/api/actions/batalkan-sampel-qc-sosoh'+('?ulang_batal=1' if replay else ''),json=p or w['payload'])
async def status(w,p=None):return await w['c'].post('/api/actions/status-batalkan-sampel-qc-sosoh',json=p or w['payload'])
async def count(pg):
 async with pg() as db:return [await db.scalar(text(q)) for q in ("SELECT count(*) FROM sampel_qc_sosoh WHERE dibatalkan_pada IS NOT NULL","SELECT count(*) FROM activity_logs WHERE table_name='sampel_qc_sosoh' AND field_name='dibatalkan_pada'")]
@pytest_asyncio.fixture
async def world(pg,take_world,monkeypatch):
 assert shared.siap_qc_sosoh_batal();r=await take(take_world);assert r.status_code==200 and r.headers['x-padiflow-writer'].endswith('qc-sosoh-sampel-v1');w=dict(take_world);w['take_payload']=dict(w['payload']);w['qid']=r.json()['sampel_id'];w['payload']=dict(sampel_id=w['qid'],alasan='  Salah jenis <uji> & 😀\u001c  ');yield w
async def fill(w):
 r=await w['c'].post('/api/actions/qc-sosoh',json=dict(sampel_id=w['qid'],kadar_air='13,455',md='123,456',catatan_lab='Lab <uji>'));assert r.status_code==200 and r.headers['x-padiflow-writer'].endswith('qc-sosoh-hasil-v1')

@pytest.mark.parametrize('filled',[False,True])
async def test_native_oracle_cancel_preserves_identity_lab_and_material(pg,world,filled):
 if filled:await fill(world)
 before=await snapshot(pg);original=(await rows(pg))[0]
 async with pg() as db:
  commit=db.commit;db.commit=db.flush;q=await native.batalkan_sampel(db,user=await db.get(User,world['uid']),**world['payload']);expected={c.name:copy.deepcopy(getattr(q,c.name)) for c in q.__table__.columns if c.name!='dibatalkan_pada'};audit=(await db.execute(text("SELECT action,changed_by,field_name,old_value,new_value,gudang,aksi,alasan_perubahan FROM activity_logs WHERE field_name='dibatalkan_pada'"))).one();await db.rollback();db.commit=commit
 start=now_local();r=await post(world);end=now_local();assert r.status_code==200,r.text;assert r.headers['x-padiflow-writer']=='laravel-rust/0.2.0;qc-sosoh-batal-v1';assert r.json()==dict(ok=True,pesan=f"Sampel #{world['qid']} dibatalkan. Riwayat tetap tersimpan; estimasi mengikuti sampel yang aktif.")
 async with pg() as db:
  q=await db.get(SampelQcSosoh,world['qid']);assert {k:getattr(q,k) for k in expected}==expected;assert start<=q.dibatalkan_pada<=end;assert (await db.execute(text("SELECT action,changed_by,field_name,old_value,new_value,gudang,aksi,alasan_perubahan FROM activity_logs WHERE field_name='dibatalkan_pada'"))).one()==audit
 current=(await rows(pg))[0];assert {k:v for k,v in current.items() if k not in ('dibatalkan_pada','dibatalkan_oleh_id','alasan_batal')}=={k:v for k,v in original.items() if k not in ('dibatalkan_pada','dibatalkan_oleh_id','alasan_batal')};assert await count(pg)==[1,1] and await snapshot(pg)==before;assert (await status(world)).json()==dict(state='saved',hasil=r.json())

async def test_parallel_duplicate_and_conflicting_status(pg,world):
 rs=await asyncio.gather(*(post(world) for _ in range(6)));assert sorted(r.status_code for r in rs)==[200,400,400,400,400,400],[r.text for r in rs];assert await count(pg)==[1,1]
 assert (await post(world)).json()['detail']=='Sampel tidak ditemukan atau sudah dibatalkan.';assert (await status(world)).json()['state']=='saved';assert (await status(world,{**world['payload'],'alasan':'Lain'})).status_code==409
 c=await _client(pg,'admin','Gudang 2');c.headers['X-CSRF-Token']=cap_formulir(c)
 try:assert (await c.post('/api/actions/status-batalkan-sampel-qc-sosoh',json=world['payload'])).status_code==409
 finally:await c.aclose()
 assert await count(pg)==[1,1]

@pytest.mark.parametrize('bad,code',[('unknown',400),('whitespace',400),('empty',422),('long',422),('identity',422)])
async def test_invalid_cancel_no_partial_write(pg,world,bad,code):
 p=dict(world['payload'])
 if bad=='unknown':p['sampel_id']=2147483647
 if bad=='whitespace':p['alasan']=' \u001c  '
 if bad=='empty':p['alasan']=''
 if bad=='long':p['alasan']='😀'*501
 if bad=='identity':p['jenis']='premium'
 before=await snapshot(pg);qr=await rows(pg);r=await post(world,p);assert r.status_code==code,r.text;assert await count(pg)==[0,0] and await rows(pg)==qr and await snapshot(pg)==before

async def test_result_cancel_concurrency_one_each_or_rejected_lab(pg,world):
 a,b=await asyncio.gather(post(world),world['c'].post('/api/actions/qc-sosoh',json=dict(sampel_id=world['qid'],kadar_air='14')));assert a.status_code==200 and b.status_code in (200,400),(a.text,b.text);q=(await rows(pg))[0];assert q['dibatalkan_pada'] and (q['kadar_air']=='14.00' if isinstance(q['kadar_air'],str) else q['kadar_air']==14) if b.status_code==200 else q['kadar_air'] is None;assert await count(pg)==[1,1]
 async with pg() as db:n=await db.scalar(text("SELECT count(*) FROM activity_logs WHERE field_name='hasil_qc'"));assert n==(1 if b.status_code==200 else 0)

async def test_lost_commit_status_no_native_fallback(pg,world,monkeypatch):
 real=shared._KLIEN.post
 async def lost(*args,**kw):
  r=await real(*args,**kw)
  if args[0]=='/api/v1/qc-sosoh/batal' and r.status_code==200:raise httpx.ReadError('Synthetic cancellation response lost after commit')
  return r
 async def never(*a,**k):raise AssertionError('No Native cancellation after RPC')
 with monkeypatch.context() as m:m.setattr(shared._KLIEN,'post',lost);m.setattr(native,'batalkan_sampel',never);assert (await post(world)).status_code==503
 assert (await status(world)).json()['state']=='saved';assert (await post(world,replay=True)).status_code==400 and await count(pg)==[1,1]

async def test_image_package_flag_rollback_and_status(pg,world,monkeypatch):
 assert (await post(world)).status_code==200
 for f in ('PADIFLOW_QC_SOSOH_SAMPEL_RUST','PADIFLOW_QC_SOSOH_BATAL_RUST'):monkeypatch.setenv(f,'0')
 assert shared.siap_qc_sosoh_hasil() and not shared.siap_qc_sosoh_batal();assert (await status(world)).json()['state']=='saved'
 take_world={**world,'payload':world['take_payload']};from tests.pg.test_qc_sosoh_sampel_rust import status as take_status
 assert (await take_status(take_world)).json()['state']=='saved'
 async def never(*a,**kw):raise AssertionError('No Native replay on rollback')
 with monkeypatch.context() as m:
  m.setattr(native,'ambil_sampel',never);m.setattr(native,'batalkan_sampel',never);assert (await post(world,replay=True)).status_code==503;assert (await take(take_world,replay=True)).status_code==503
 take_world['payload']={**take_world['payload'],'kunci_kiriman':'native-before-send'};r=await take(take_world);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers;cp=dict(sampel_id=r.json()['sampel_id'],alasan='Native cancellation before send');r=await post(world,cp);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers
 for f in ('PADIFLOW_QC_SOSOH_SAMPEL_RUST','PADIFLOW_QC_SOSOH_BATAL_RUST'):monkeypatch.setenv(f,'1')
 assert (await status(world,cp)).json()['state']=='saved' and (await take_status(take_world)).json()['state']=='saved';assert await count(pg)==[2,2]

async def test_old_176_binary_cancel_capability_fallback(pg,world,monkeypatch):
 new=os.environ['PADIFLOW_JEDA_KONDISI_BIN'];await shared.tutup();monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_BIN',os.environ['UJI_JEDA_OLD_BIN']);await shared.mulai();assert shared.siap_qc_sosoh_hasil() and not shared.siap_qc_sosoh_batal()
 async def never(*a,**k):raise AssertionError('No cancellation RPC without capability')
 with monkeypatch.context() as m:m.setattr(bridge,'_rpc',never);assert (await post(world)).status_code==200
 await shared.tutup();monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_BIN',new);await shared.mulai();assert (await status(world)).json()['state']=='saved' and await count(pg)==[1,1]

async def test_cancel_audit_failure_rolls_back_metadata(pg,world):
 before=await rows(pg)
 async with pg() as db:await db.execute(text("CREATE FUNCTION uji_fail_qc_cancel() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.field_name='dibatalkan_pada' THEN RAISE EXCEPTION 'synthetic cancellation audit failure'; END IF; RETURN NEW; END $$"));await db.execute(text('CREATE TRIGGER uji_fail_qc_cancel BEFORE INSERT ON activity_logs FOR EACH ROW EXECUTE FUNCTION uji_fail_qc_cancel()'));await db.commit()
 try:assert (await post(world)).status_code==503;assert (await status(world)).json()['state']=='absent';assert await rows(pg)==before and await count(pg)==[0,0]
 finally:
  async with pg() as db:await db.execute(text('DROP TRIGGER uji_fail_qc_cancel ON activity_logs'));await db.execute(text('DROP FUNCTION uji_fail_qc_cancel()'));await db.commit()
 assert (await post(world,replay=True)).status_code==200 and await count(pg)==[1,1]

@pytest.mark.parametrize('role,view,allowed',[('admin',None,True),('superadmin',None,True),('operator',None,False),('admin','operator:g2',False)])
async def test_cancel_permission_no_overgrant(pg,world,role,view,allowed):
 from app.web.lihat_sebagai import NAMA_KUKI
 c=await _client(pg,'admin' if role=='superadmin' else role,'Gudang 2')
 if role=='superadmin':
  async with pg() as db:a=await db.scalar(select(ProduksiAkun).order_by(ProduksiAkun.id.desc()));u=await db.get(User,a.user_id);u.role='superadmin';await db.commit()
 if view:c.cookies.set(NAMA_KUKI,view)
 c.headers['X-CSRF-Token']=cap_formulir(c)
 try:r=await c.post('/api/actions/batalkan-sampel-qc-sosoh',json=world['payload']);assert r.status_code==(200 if allowed else 403),r.text
 finally:await c.aclose()
 assert await count(pg)==([1,1] if allowed else [0,0])

async def test_cancel_source_namespace_csrf_grant_feature(pg,world,monkeypatch):
 from app.web.aksi_qc_sosoh import BatalReq
 from app.web import security
 from starlette.requests import Request
 req=BatalReq(**world['payload']);request=Request({'type':'http','method':'POST','path':'/','headers':[(b'cookie','; '.join(c.name+'='+c.value for c in world['c'].cookies.jar).encode())]});user=(await security.akun_opsional(request)).user;data=await bridge._input(request,user,req);raw=shared._b64(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode());url='/api/v1/qc-sosoh/batal'
 assert (await shared._KLIEN.post(url,json={'payload':raw},headers=shared._headers(raw,user.id))).status_code==403
 from hmu_identitas import ruang_data
 original=ruang_data.klaim_sesi
 with monkeypatch.context() as m:m.setattr(ruang_data,'klaim_sesi',lambda:{**original(),'company_id':999999});assert (await shared._KLIEN.post(url,json={'payload':raw},headers=bridge._headers(raw,user.id))).status_code==403
 assert (await world['c'].post('/api/actions/batalkan-sampel-qc-sosoh',json=world['payload'],headers={'X-CSRF-Token':'invalid'})).status_code==403
 async with pg() as db:await db.execute(text("INSERT INTO setelan_pabrik(kunci,nilai) VALUES('fitur_mutu','0') ON CONFLICT(kunci) DO UPDATE SET nilai='0'"));await db.commit()
 assert (await post(world)).status_code==400;assert (await shared._KLIEN.post(url,json={'payload':raw},headers=bridge._headers(raw,user.id))).status_code==400
 async with pg() as db:await db.execute(text("UPDATE setelan_pabrik SET nilai='1' WHERE kunci='fitur_mutu'"));await db.execute(text("UPDATE hmu_member_products SET aktif=false WHERE user_id=:u AND produk='padiflow'"),{'u':world['uid']});await db.commit()
 assert (await shared._KLIEN.post(url,json={'payload':raw},headers=bridge._headers(raw,user.id))).status_code==403 and await count(pg)==[0,0]

async def test_cancel_only_flag_starts_lifecycle(pg,world,monkeypatch):
 await shared.tutup()
 for f in ('PADIFLOW_JEDA_KONDISI_RUST','PADIFLOW_JEDA_KONDISI_SOSOH_RUST','PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST','PADIFLOW_JEDA_HENTIKAN_GILING_RUST','PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST','PADIFLOW_JEDA_HENTIKAN_PENGERINGAN_RUST','PADIFLOW_JEDA_LANJUTKAN_GILING_RUST','PADIFLOW_JEDA_LANJUTKAN_SOSOH_RUST','PADIFLOW_JEDA_LANJUTKAN_PENGERINGAN_RUST','PADIFLOW_QC_SOSOH_HASIL_RUST','PADIFLOW_QC_SOSOH_SAMPEL_RUST'):monkeypatch.setenv(f,'0')
 await shared.mulai();assert shared.siap_qc_sosoh_batal() and not shared.siap_qc_sosoh_sampel() and not shared.siap_qc_sosoh_hasil();assert (await post(world)).status_code==200

async def test_cancellation_projection_matches_native_actual_weights_unchanged(pg,world):
 from dataclasses import is_dataclass,asdict
 from fractions import Fraction
 def clean(v):
  if hasattr(v,'__table__'):return {c.name:(bool(getattr(v,c.name)) if c.name=='dibatalkan_pada' else clean(getattr(v,c.name))) for c in v.__table__.columns}
  if is_dataclass(v):return clean(asdict(v))
  if isinstance(v,dict):return {k:clean(x) for k,x in v.items()}
  if isinstance(v,(list,tuple)):return [clean(x) for x in v]
  if isinstance(v,datetime):return v.astimezone(timezone.utc).isoformat()
  if isinstance(v,(Decimal,Fraction)):return str(v)
  return v
 await fill(world)
 for kind,hour in [('premium',2),('medium',1)]:
  w={**world,'payload':{**world['take_payload'],'jenis':kind,'waktu_sampel':(now_local()-timedelta(hours=hour)).isoformat(),'kunci_kiriman':'projection-'+kind}};assert (await take(w)).status_code==200
 async with pg() as db:
  p=await db.get(PolishingProcess,world['pid']);p.status='selesai';p.waktu_selesai=now_local()-timedelta(minutes=1)
  for kind,kg in [('medium',5000),('premium',2000)]:db.add(PolishingOutputLog(polishing_process_id=world['pid'],jenis=kind,berat_kg=kg,cara_input='tambahan',waktu_update=now_local()-timedelta(minutes=2),input_by=world['uid']))
  await db.commit()
 before=await snapshot(pg)
 async with pg() as db:
  commit=db.commit;db.commit=db.flush;await native.batalkan_sampel(db,user=await db.get(User,world['uid']),**world['payload']);expected=clean(await native.data_proses(db,await db.get(PolishingProcess,world['pid'])));await db.rollback();db.commit=commit
 assert (await post(world)).status_code==200
 async with pg() as db:actual=clean(await native.data_proses(db,await db.get(PolishingProcess,world['pid'])));assert actual==expected
 assert await snapshot(pg)==before and await count(pg)==[1,1]
