"""QC result only: real Rust/PG/session, Native oracle and no material movement."""
import asyncio,copy,json,os
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
import httpx,pytest,pytest_asyncio
from sqlalchemy import select,text
from app.database import now_local
from app.models import User,PolishingProcess,SampelQcSosoh,ProduksiAkun
from app.services import qc_sosoh as native
from app.web import jeda_kondisi_rust as shared,qc_sosoh_hasil_rust as bridge
from tests.pg.test_jeda_hentikan_sosoh_rust import world as process_world,proses,gudang2
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.formulir import cap_formulir
pytestmark=pytest.mark.asyncio
FIELDS=bridge.FIELDS
RESULT=[*FIELDS,'catatan_lab','hasil_pada','pemeriksa_id']
async def snapshot(pg):
 async with pg() as db:
  names=(await db.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename NOT IN ('sampel_qc_sosoh','activity_logs') ORDER BY tablename"))).scalars().all()
  return {n:await db.scalar(text('SELECT jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)::text) FROM "'+n.replace('"','""')+'" t')) for n in names}
async def counts(pg):
 async with pg() as db:return [await db.scalar(text(s)) for s in ("SELECT count(*) FROM sampel_qc_sosoh WHERE hasil_pada IS NOT NULL","SELECT count(*) FROM activity_logs WHERE table_name='sampel_qc_sosoh' AND field_name='hasil_qc'")]
async def post(w,p=None,replay=False):return await w['c'].post('/api/actions/qc-sosoh'+('?ulang_hasil=1' if replay else ''),json=p or w['payload'])
async def status(w,p=None):return await w['c'].post('/api/actions/status-qc-sosoh',json=p or w['payload'])
async def sample(pg,w,kind='medium'):
 async with pg() as db:return await native.ambil_sampel(db,user=await db.get(User,w['uid']),kode_proses=w['kode'],jenis=kind,waktu_sampel=now_local()-timedelta(hours=3))
@pytest_asyncio.fixture
async def world(pg,process_world,monkeypatch):
 w=process_world;monkeypatch.setenv('PADIFLOW_QC_SOSOH_HASIL_RUST','1');assert shared.siap_qc_sosoh_hasil()
 q=await sample(pg,w);w['qid']=q.id;w['payload']=dict(sampel_id=q.id,kadar_air='13,455',broken_persen='9,995',md='123,456',transparant='1,005',whiteness='45,678',catatan_lab='  Lab <uji> & 😀\u001c ');yield w

async def test_native_oracle_all_material_tables_identity_unchanged(pg,world):
 before=await snapshot(pg)
 async with pg() as db:
  q=await db.get(SampelQcSosoh,world['qid']);identity={c.name:copy.deepcopy(getattr(q,c.name)) for c in q.__table__.columns if c.name not in RESULT};commit=db.commit;db.commit=db.flush
  await native.isi_hasil(db,user=await db.get(User,world['uid']),**world['payload']);expected={k:copy.deepcopy(getattr(q,k)) for k in [*FIELDS,'catatan_lab','pemeriksa_id']};audit=(await db.execute(text("SELECT new_value,old_value,changed_by,action,field_name,gudang,aksi,alasan_perubahan FROM activity_logs WHERE field_name='hasil_qc'"))).one();await db.rollback();db.commit=commit
 t=now_local();r=await post(world);end=now_local();assert r.status_code==200,r.text;assert r.headers['x-padiflow-writer']=='laravel-rust/0.2.0;qc-sosoh-hasil-v1';assert r.json()==dict(ok=True,sampel_id=world['qid'],pesan=f"QC sampel #{world['qid']} tersimpan sebagai Medium sesuai pengambilan awal.")
 async with pg() as db:
  q=await db.get(SampelQcSosoh,world['qid']);assert {k:getattr(q,k) for k in expected}==expected;assert {k:getattr(q,k) for k in identity}==identity;assert t<=q.hasil_pada<=end;assert (await db.execute(text("SELECT new_value,old_value,changed_by,action,field_name,gudang,aksi,alasan_perubahan FROM activity_logs WHERE field_name='hasil_qc'"))).one()==audit
 assert await snapshot(pg)==before and await counts(pg)==[1,1];assert (await status(world)).json()==dict(state='saved',hasil=r.json())

async def test_duplicate_parallel_and_canonical_status(pg,world):
 rs=await asyncio.gather(*(post(world) for _ in range(6)));assert sorted(r.status_code for r in rs)==[200,400,400,400,400,400],[r.text for r in rs];assert await counts(pg)==[1,1]
 assert (await post(world)).json()['detail']=='Hasil sampel ini sudah dicatat. Pengiriman kedua tidak menimpa hasil sebelumnya.'
 assert (await status(world)).json()['state']=='saved';assert (await status(world,{**world['payload'],'md':'124'})).status_code==409
 c=await _client(pg,'admin','Gudang 2');c.headers['X-CSRF-Token']=cap_formulir(c)
 try:assert (await c.post('/api/actions/status-qc-sosoh',json=world['payload'])).status_code==409
 finally:await c.aclose()
 assert await counts(pg)==[1,1]

@pytest.mark.parametrize('bad,code',[('unknown',400),('cancelled',400),('empty',400),('percent',422),('negative',422),('huge',422),('identity',422),('note',422),('nan',422)])
async def test_invalid_no_partial_write(pg,world,bad,code):
 p=dict(world['payload'])
 if bad=='unknown':p['sampel_id']=2147483647
 if bad=='cancelled':
  async with pg() as db:await native.batalkan_sampel(db,user=await db.get(User,world['uid']),sampel_id=world['qid'],alasan='Fixture salah jenis')
 if bad=='empty':p={'sampel_id':world['qid']}
 if bad=='percent':p['broken_persen']='100.00001'
 if bad=='negative':p['md']='-.001'
 if bad=='huge':p['md']='10000000000'
 if bad=='identity':p['jenis']='premium'
 if bad=='note':p['catatan_lab']='😀'*501
 if bad=='nan':p['md']='NaN'
 before=await snapshot(pg);r=await post(world,p);assert r.status_code==code,r.text;assert await counts(pg)==[0,0] and await snapshot(pg)==before

@pytest.mark.parametrize('role,warehouse,view,allowed',[('admin','Gudang 2',None,True),('superadmin','Gudang 2',None,True),('admin','Gudang 1 - Uji',None,True),('operator','Gudang 2',None,False),('admin','Gudang 2','operator:g2',False)])
async def test_role_exact_native_financial_permission(pg,world,role,warehouse,view,allowed):
 from app.web.lihat_sebagai import NAMA_KUKI
 c=await _client(pg,'admin' if role=='superadmin' else role,warehouse)
 if role=='superadmin':
  async with pg() as db:
   account=await db.scalar(select(ProduksiAkun).order_by(ProduksiAkun.id.desc()));u=await db.get(User,account.user_id);u.role='superadmin';await db.commit()
 if view:c.cookies.set(NAMA_KUKI,view)
 c.headers['X-CSRF-Token']=cap_formulir(c)
 try:r=await c.post('/api/actions/qc-sosoh',json=world['payload']);assert r.status_code==(200 if allowed else 403),r.text
 finally:await c.aclose()
 assert await counts(pg)==([1,1] if allowed else [0,0])

async def test_closed_process_note_only_and_custom_kind_unchanged(pg,world):
 async with pg() as db:p=await db.get(PolishingProcess,world['pid']);p.status='selesai';p.waktu_selesai=now_local();await db.commit()
 before=await snapshot(pg);world['payload']={'sampel_id':world['qid'],'catatan_lab':'😀'*500};r=await post(world);assert r.status_code==200,r.text;assert await snapshot(pg)==before and await counts(pg)==[1,1]

async def test_lost_commit_status_no_native_fallback(pg,world,monkeypatch):
 before=await snapshot(pg);real=shared._KLIEN.post
 async def lost(*a,**kw):
  r=await real(*a,**kw)
  if a[0]=='/api/v1/qc-sosoh/hasil' and r.status_code==200:raise httpx.ReadError('Synthetic lost response after commit')
  return r
 async def never(*a,**kw):raise AssertionError('Native may not run after dispatch')
 with monkeypatch.context() as m:m.setattr(shared._KLIEN,'post',lost);m.setattr(native,'isi_hasil',never);assert (await post(world)).status_code==503
 assert (await status(world)).json()['state']=='saved';assert (await post(world,replay=True)).status_code==400;assert await counts(pg)==[1,1] and await snapshot(pg)==before

async def test_image_flag_rollback_and_replay_fail_closed(pg,world,monkeypatch):
 before=await snapshot(pg);assert (await post(world)).status_code==200
 monkeypatch.setenv('PADIFLOW_QC_SOSOH_HASIL_RUST','0');assert not shared.siap_qc_sosoh_hasil() and shared.siap_hentikan_giling();assert (await status(world)).json()['state']=='saved'
 async def never(*a,**kw):raise AssertionError('Replay must not invoke Native')
 with monkeypatch.context() as m:m.setattr(native,'isi_hasil',never);assert (await post(world,replay=True)).status_code==503
 q=await sample(pg,world,'premium');world['payload']={**world['payload'],'sampel_id':q.id};r=await post(world);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers
 monkeypatch.setenv('PADIFLOW_QC_SOSOH_HASIL_RUST','1');assert (await status(world)).json()['state']=='saved';assert await counts(pg)==[2,2] and await snapshot(pg)==before

async def test_old_binary_capability_fallback_then_new_status(pg,world,monkeypatch):
 new=os.environ['PADIFLOW_JEDA_KONDISI_BIN'];await shared.tutup();monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_BIN',os.environ['UJI_JEDA_OLD_BIN']);await shared.mulai();assert not shared.siap_qc_sosoh_hasil() and shared.siap_lanjutkan_pengeringan()
 async def never(*a,**kw):raise AssertionError('No QC RPC without capability')
 with monkeypatch.context() as m:m.setattr(bridge,'_rpc',never);assert (await post(world)).status_code==200
 await shared.tutup();monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_BIN',new);await shared.mulai();assert shared.siap_qc_sosoh_hasil();assert (await status(world)).json()['state']=='saved' and await counts(pg)==[1,1]

@pytest.mark.parametrize('value',['-0.00','1E-1001'])
async def test_special_decimal_preserves_native_before_send(pg,world,monkeypatch,value):
 world['payload']={'sampel_id':world['qid'],'md':value}
 async def never(*a,**kw):raise AssertionError('Native special decimal is NOT_SENT')
 with monkeypatch.context() as m:m.setattr(bridge,'_rpc',never);r=await post(world);assert r.status_code==200 and 'x-padiflow-writer' not in r.headers;assert (await status(world)).json()['state']=='saved'

async def test_audit_failure_rolls_back_all_result_fields(pg,world):
 before=await snapshot(pg)
 async with pg() as db:await db.execute(text("CREATE FUNCTION uji_fail_qc() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.field_name='hasil_qc' THEN RAISE EXCEPTION 'synthetic audit failure'; END IF; RETURN NEW; END $$"));await db.execute(text('CREATE TRIGGER uji_fail_qc BEFORE INSERT ON activity_logs FOR EACH ROW EXECUTE FUNCTION uji_fail_qc()'));await db.commit()
 try:
  r=await post(world);assert r.status_code==503,r.text;assert (await status(world)).json()['state']=='absent';assert await counts(pg)==[0,0]
  async with pg() as db:q=await db.get(SampelQcSosoh,world['qid']);assert not any(getattr(q,k) for k in RESULT)
 finally:
  async with pg() as db:await db.execute(text('DROP TRIGGER uji_fail_qc ON activity_logs'));await db.execute(text('DROP FUNCTION uji_fail_qc()'));await db.commit()
 assert await snapshot(pg)==before;assert (await post(world,replay=True)).status_code==200 and await counts(pg)==[1,1]

async def test_company_csrf_revocation_and_feature_flag(pg,world,monkeypatch):
 from app.web.aksi_qc_sosoh import HasilReq
 from app.web import security
 from starlette.requests import Request
 req=HasilReq(**world['payload']);request=Request({'type':'http','method':'POST','path':'/','headers':[(b'cookie','; '.join(c.name+'='+c.value for c in world['c'].cookies.jar).encode())]});user=(await security.akun_opsional(request)).user;data=await bridge._input(request,user,req);raw=shared._b64(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode());url='/api/v1/qc-sosoh/hasil'
 assert (await shared._KLIEN.post(url,json={'payload':raw},headers=shared._headers(raw,user.id))).status_code==403
 from hmu_identitas import ruang_data
 original=ruang_data.klaim_sesi
 with monkeypatch.context() as m:m.setattr(ruang_data,'klaim_sesi',lambda:{**original(),'company_id':999999});assert (await shared._KLIEN.post(url,json={'payload':raw},headers=bridge._headers(raw,user.id))).status_code==403
 assert (await world['c'].post('/api/actions/qc-sosoh',json=world['payload'],headers={'X-CSRF-Token':'invalid'})).status_code==403
 async with pg() as db:await db.execute(text("INSERT INTO setelan_pabrik(kunci,nilai) VALUES('fitur_mutu','0') ON CONFLICT(kunci) DO UPDATE SET nilai='0'"));await db.commit()
 assert (await post(world)).status_code==400;assert (await shared._KLIEN.post(url,json={'payload':raw},headers=bridge._headers(raw,user.id))).status_code==400
 async with pg() as db:await db.execute(text("UPDATE setelan_pabrik SET nilai='1' WHERE kunci='fitur_mutu'"));await db.execute(text("UPDATE hmu_member_products SET aktif=false WHERE user_id=:u AND produk='padiflow'"),{'u':world['uid']});await db.commit()
 assert (await shared._KLIEN.post(url,json={'payload':raw},headers=bridge._headers(raw,user.id))).status_code==403 and await counts(pg)==[0,0]

async def test_qc_only_flag_starts_lifecycle(pg,world,monkeypatch):
 await shared.tutup()
 for flag in ['PADIFLOW_JEDA_KONDISI_RUST','PADIFLOW_JEDA_KONDISI_SOSOH_RUST','PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST','PADIFLOW_JEDA_HENTIKAN_GILING_RUST','PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST','PADIFLOW_JEDA_LANJUTKAN_GILING_RUST','PADIFLOW_JEDA_LANJUTKAN_SOSOH_RUST','PADIFLOW_JEDA_HENTIKAN_PENGERINGAN_RUST','PADIFLOW_JEDA_LANJUTKAN_PENGERINGAN_RUST']:monkeypatch.setenv(flag,'0')
 await shared.mulai();assert shared.siap_qc_sosoh_hasil() and not shared.siap_hentikan_giling();assert (await post(world)).status_code==200

async def test_full_web_qc_four_workers(pg,world):
    import socket,subprocess,sys,time,psutil
    from app.web import security
    from hmu_identitas import token
    # New fixture token uses a known synthetic-only key shared by the four web processes.
    from app.config import settings
    from unittest.mock import patch
    secret='uji-jeda-writer-synthetic-only'
    async with pg() as db:
        a=await db.scalar(select(ProduksiAkun).where(ProduksiAkun.user_id==world['uid']))
        with patch.object(settings,'secret_key',secret):session=security.buat_token(a)
    await shared.tutup()
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    env={**os.environ,'SECRET_KEY':secret,'PERAN_PROSES':'web','PADIFLOW_PELANGGAN_RUST':'0','PADIFLOW_RIWAYAT_RUST':'0'}
    out=Path(os.environ['BUKTI_JEDA_WRITER']).parent;out.mkdir(parents=True,exist_ok=True)
    logpath=out/'web-four-workers.log'
    with logpath.open('wb') as log:
        proc=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port),'--workers','4','--log-level','warning'],env=env,stdout=log,stderr=log)
        tracked=[]
        try:
            async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}',trust_env=False,timeout=5) as c:
                c.cookies.update({x.name:x.value for x in world['c'].cookies.jar});c.cookies.set(security.NAMA_COOKIE,session)
                from app.web import csrf
                with patch.object(settings,'secret_key',secret):
                    c.headers['X-CSRF-Token']=csrf.untuk_sesi(c.cookies.get(csrf.NAMA_COOKIE),(a.id,a.token_version),'')
                deadline=time.monotonic()+30
                while time.monotonic()<deadline:
                    assert proc.poll() is None,'Web process stopped during startup'
                    async with pg() as db:n=await db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-jeda-kondisi'"))
                    if n==4:break
                    await asyncio.sleep(.1)
                assert n==4,n
                tracked=psutil.Process(proc.pid).children(recursive=True)
                r=await c.get('/health');assert r.status_code==200,r.text
                epoch=Path(os.environ['HMU_CACHE_EPOCH']);old_marker=(epoch.stat().st_ino,epoch.stat().st_mtime_ns) if epoch.exists() else None
                r=await c.post('/api/actions/qc-sosoh',json=world['payload'])
                assert r.status_code==200,r.text
                assert r.headers['x-padiflow-writer']=='laravel-rust/0.2.0;qc-sosoh-hasil-v1'
                assert epoch.exists() and (epoch.stat().st_ino,epoch.stat().st_mtime_ns)!=old_marker
                replies=await asyncio.gather(*(c.post('/api/actions/qc-sosoh',json=world['payload']) for _ in range(8)))
                assert all(r.status_code==400 for r in replies),[r.text for r in replies]
                assert await counts(pg)==[1,1]
                samples=[p.memory_info().rss for p in tracked if p.is_running() and 'padiflow-jeda-kondisi' in p.name()]
                (out/'four-worker-resource.json').write_text(json.dumps({'workers':4,'writers':len(samples),'writer_rss_bytes':samples,'fixture_only':True,'representative_performance_claim':False},indent=2)+'\n')
        finally:
            proc.terminate()
            try:await asyncio.to_thread(proc.wait,15)
            except subprocess.TimeoutExpired:
                for child in tracked:
                    if child.is_running():child.kill()
                proc.kill();await asyncio.to_thread(proc.wait,5)
                raise AssertionError('Graceful shutdown failed')
        await asyncio.sleep(.2)
        async with pg() as db:assert await db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-jeda-kondisi'"))==0
        assert not any(p.is_running() and p.status()!=psutil.STATUS_ZOMBIE for p in tracked)
    await shared.mulai();assert shared.siap_hentikan_giling()
    log=logpath.read_text();assert log.count('Jeda hentikan giling: writer Rust siap')==4
    for k in ('giling','pengeringan','pengeringan'):assert log.count('Jeda kondisi '+k+': writer Rust siap')==4
    assert log.count('Jeda lanjutkan giling: writer Rust siap')==4
    assert log.count('Jeda hentikan penyosohan: writer Rust siap')==4
    assert log.count('Jeda lanjutkan pengeringan: writer Rust siap')==4
    assert log.count('Jeda lanjutkan penyosohan: writer Rust siap')==4
    assert log.count('Jeda hentikan pengeringan: writer Rust siap')==4
    assert json.loads((out/'four-worker-resource.json').read_text())['writers']==4

    assert log.count("QC hasil sosoh: writer Rust siap")==4
