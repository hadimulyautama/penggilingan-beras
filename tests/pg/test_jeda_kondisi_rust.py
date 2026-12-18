"""Writer Laravel for Rust: real HTTP, transaksi PG, sesi kanonis, replay."""
import asyncio, copy, json, os, uuid
from datetime import timedelta
from pathlib import Path
import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select, text, func
from app.database import now_local
from app.models import User,MillingProcess,JedaProses,JedaCatatan,ProduksiAkun
from app.penggilingan.gudang1.services import jeda as native
from app.web import jeda_kondisi_rust as bridge
from tests.pg.test_form_hasil_penggilingan import hasil,g1
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.formulir import cap_formulir
pytestmark=pytest.mark.asyncio

async def facts(pg):
    async with pg() as db:
        tables=['milling_process','milling_progress_logs','milling_process_sources','silos','silo_storages','peristiwa']
        actual=set((await db.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'"))).scalars())
        return {t:(await db.execute(text(f'SELECT to_jsonb(t) FROM {t} t ORDER BY id'))).scalars().all() for t in tables if t in actual}

async def counts(pg):
    async with pg() as db:
        return [await db.scalar(text(sql)) for sql in (
            "SELECT count(*) FROM jeda_catatan WHERE aksi='kondisi'",
            "SELECT count(*) FROM activity_logs WHERE aksi='jeda_kondisi'",
            "SELECT count(*) FROM jeda_proses")]

@pytest_asyncio.fixture
async def world(pg,hasil,monkeypatch):
    _,proc,_=hasil
    async with pg() as db:
        p=await db.get(MillingProcess,proc.id);p.waktu_mulai=now_local()-timedelta(days=2)
        await db.commit()
        u=await db.get(User,hasil[0].id)
        await native.hentikan(db,user=u,jenis='giling',kode=proc.kode_proses,sebab='Listrik padam',
            waktu_kejadian=now_local()-timedelta(hours=1),alasan_terlambat='Fixture sintetis')
    c=await _client(pg,'admin','Gudang 1')
    c.headers['X-CSRF-Token']=cap_formulir(c)
    monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_RUST','1')
    await bridge.mulai()
    assert bridge.siap(), 'Writer Rust harus benar-benar siap; fallback bukan bukti'
    async with pg() as db:
        a=await db.scalar(select(ProduksiAkun).order_by(ProduksiAkun.id.desc()))
        uid=a.user_id
        basis=(await native.ringkasan_jeda(db,jenis='giling',kode=proc.kode_proses))['dasar']
    payload=dict(proses='giling:'+proc.kode_proses,sebab='Mesin giling rusak',sebab_lain=None,
        waktu_mode='sekarang',waktu_kejadian=None,alasan_terlambat='',catatan='Motor diperiksa',dasar=basis,kunci_kiriman=str(uuid.uuid4()))
    try:yield dict(c=c,proc=proc,payload=payload,uid=uid)
    finally:await bridge.tutup();await c.aclose()

async def post(w,p=None):
    return await w['c'].post('/api/actions/ubah-kondisi-jeda',json=p or w['payload'])

async def test_commit_replay_status_and_no_stock(pg,world):
    before=await facts(pg)
    r=await post(world);assert r.status_code==200,r.text
    assert r.headers['x-padiflow-writer']=='laravel-rust/0.2.0;jeda-kondisi-v1'
    assert r.json()=={'ok':True,'pesan':'Kondisi jeda diperbarui. Mesin tetap dijeda; riwayat penyebab sebelumnya tersimpan.'}
    assert await counts(pg)==[1,1,1]
    assert (await post(world)).json()==r.json()
    status=await world['c'].post('/api/actions/status-kondisi-jeda',json=world['payload'])
    assert status.status_code==200,status.text
    assert status.json()['state']=='saved'
    assert await counts(pg)==[1,1,1] and await facts(pg)==before
    changed={**world['payload'],'catatan':'Payload berbeda'}
    assert (await post(world,changed)).status_code==409
    assert await counts(pg)==[1,1,1]

async def test_native_oracle_actual_unicode(pg,world):
    p=world['payload'];p.update(sebab='Lainnya',sebab_lain='  Sabuk <uji> 😀  ',catatan='  Pemeriksaan & catatan  ',
        waktu_mode='aktual',waktu_kejadian=(now_local()-timedelta(minutes=20)).isoformat(),alasan_terlambat='  Sedang perbaikan  ')
    from datetime import datetime
    async with pg() as db:
        original=db.commit;db.commit=db.flush
        expected=await native.perbarui_kondisi(db,user=await db.get(User,world['uid']),jenis='giling',kode=world['proc'].kode_proses,
            sebab=p['sebab'],sebab_lain=p['sebab_lain'],catatan=p['catatan'],waktu_kejadian=datetime.fromisoformat(p['waktu_kejadian']),
            alasan_terlambat=p['alasan_terlambat'],dasar=p['dasar'],kunci_kiriman=p['kunci_kiriman'])
        e=await db.scalar(select(JedaCatatan).where(JedaCatatan.aksi=='kondisi'))
        attrs=['sebab','catatan','alasan_terlambat','waktu_kejadian','sidik_payload','hasil','asal_lama','dicatat_oleh']
        canonical={k:copy.deepcopy(getattr(e,k)) for k in attrs}
        audit=await db.scalar(text("SELECT new_value FROM activity_logs WHERE aksi='jeda_kondisi'"))
        await db.rollback();db.commit=original
    r=await post(world);assert r.status_code==200,r.text
    async with pg() as db:
        e=await db.scalar(select(JedaCatatan).where(JedaCatatan.aksi=='kondisi'))
        assert {k:getattr(e,k) for k in attrs}==canonical
        assert await db.scalar(text("SELECT new_value FROM activity_logs WHERE aksi='jeda_kondisi'"))==audit

@pytest.mark.parametrize('change',[
    {'dasar':'stale'}, {'sebab':'Mesin dryer rusak'}, {'sebab':'Listrik padam','catatan':'  '},
    {'sebab':'Lainnya','sebab_lain':' '}, {'sebab':'Lainnya','sebab_lain':'x'*121},
    {'waktu_mode':'aktual','waktu_kejadian':(now_local()+timedelta(days=1)).isoformat(),'alasan_terlambat':'Uji'},
    {'waktu_mode':'aktual','waktu_kejadian':(now_local()-timedelta(days=3)).isoformat(),'alasan_terlambat':'Uji'},
    {'waktu_mode':'aktual','waktu_kejadian':(now_local()-timedelta(hours=2)).isoformat(),'alasan_terlambat':'Uji'},
    {'waktu_mode':'aktual','waktu_kejadian':(now_local()-timedelta(minutes=5)).isoformat(),'alasan_terlambat':''},
])
async def test_rejection_without_write(pg,world,change):
    before=await facts(pg)
    r=await post(world,{**world['payload'],**change});assert r.status_code==409,r.text
    assert await counts(pg)==[0,0,1] and await facts(pg)==before

async def test_parallel_same_key_one_commit(pg,world):
    results=await asyncio.gather(post(world),post(world))
    assert [r.status_code for r in results]==[200,200],[r.text for r in results]
    assert await counts(pg)==[1,1,1]

async def test_parallel_different_key_stale(pg,world):
    other={**world['payload'],'kunci_kiriman':str(uuid.uuid4()),'catatan':'Permintaan kedua'}
    results=await asyncio.gather(post(world),post(world,other))
    assert sorted(r.status_code for r in results)==[200,409],[r.text for r in results]
    assert await counts(pg)==[1,1,1]

async def test_lost_response_canonical_status_no_fallback(pg,world,monkeypatch):
    real=bridge._KLIEN.post
    async def lose(*args,**kwargs):
        r=await real(*args,**kwargs)
        assert r.status_code==200,r.text
        raise httpx.ReadError('Sintetis: response lost AFTER real commit')
    def forbidden(*args,**kwargs):raise AssertionError('Native fallback after send forbidden')
    with monkeypatch.context() as m:
        m.setattr(bridge._KLIEN,'post',lose);m.setattr(native,'perbarui_kondisi',forbidden)
        r=await post(world);assert r.status_code==503,r.text
    assert await counts(pg)==[1,1,1]
    r=await world['c'].post('/api/actions/status-kondisi-jeda',json=world['payload'])
    assert r.status_code==200 and r.json()['state']=='saved',r.text
    assert (await post(world)).status_code==200
    assert await counts(pg)==[1,1,1]

async def test_auth_permissions_and_tampered_proof(pg,world):
    async with await _client(pg,'operator','Gudang 1') as c:
        c.headers['X-CSRF-Token']=cap_formulir(c)
        r=await c.post('/api/actions/ubah-kondisi-jeda',json=world['payload'])
        assert r.status_code==200,r.text
    async with await _client(pg,'operator','Gudang 2') as c:
        c.headers['X-CSRF-Token']=cap_formulir(c)
        r=await c.post('/api/actions/ubah-kondisi-jeda',json={**world['payload'],'kunci_kiriman':str(uuid.uuid4())})
        assert r.status_code==403,r.text
    r=await bridge._KLIEN.post('/api/v1/jeda-kondisi/giling',json={'payload':'invalid'})
    assert r.status_code in (400,403,422),r.text
    assert await counts(pg)==[1,1,1]

async def test_flag_rollback_cross_writer_replay(pg,world,monkeypatch):
    assert (await post(world)).status_code==200
    monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_RUST','0')
    assert (await post(world)).status_code==200
    status=await world['c'].post('/api/actions/status-kondisi-jeda',json=world['payload'])
    assert status.json()['state']=='saved',status.text
    async with pg() as db:world['payload']['dasar']=(await native.ringkasan_jeda(db,jenis='giling',kode=world['proc'].kode_proses))['dasar']
    world['payload'].update(kunci_kiriman=str(uuid.uuid4()),catatan='Kondisi ulang pada jalur lama')
    assert (await post(world)).status_code==200
    monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_RUST','1')
    assert (await post(world)).status_code==200
    assert await counts(pg)==[2,2,1]

async def test_audit_failure_rolls_back_entire_transaction(pg,world):
    async with pg() as db:
        await db.execute(text("CREATE FUNCTION uji_fail_jeda_audit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.aksi='jeda_kondisi' THEN RAISE EXCEPTION 'synthetic audit failure'; END IF; RETURN NEW; END $$"))
        await db.execute(text("CREATE TRIGGER uji_fail_jeda BEFORE INSERT ON activity_logs FOR EACH ROW EXECUTE FUNCTION uji_fail_jeda_audit()"));await db.commit()
    before=await facts(pg)
    try:
        r=await post(world);assert r.status_code==503,r.text
        assert await counts(pg)==[0,0,1]
        async with pg() as db:assert (await db.scalar(select(JedaProses))).sebab=='Listrik padam'
        assert await facts(pg)==before
    finally:
        async with pg() as db:
            await db.execute(text('DROP TRIGGER uji_fail_jeda ON activity_logs'))
            await db.execute(text('DROP FUNCTION uji_fail_jeda_audit()'));await db.commit()
    assert (await post(world)).status_code==200
    assert await counts(pg)==[1,1,1]

async def test_lock_timeout_absent_then_exact_replay(pg,world):
    async with pg() as db:
        await db.execute(select(MillingProcess).where(MillingProcess.id==world['proc'].id).with_for_update())
        r=await post(world);assert r.status_code==503,r.text
        await db.rollback()
    status=await world['c'].post('/api/actions/status-kondisi-jeda',json=world['payload'])
    assert status.status_code==200 and status.json()['state']=='absent',status.text
    assert await counts(pg)==[0,0,1]
    assert (await post(world)).status_code==200
    assert await counts(pg)==[1,1,1]

async def test_legacy_pause_no_event_retains_original(pg,world):
    async with pg() as db:
        await db.execute(text('DELETE FROM jeda_catatan'));await db.commit()
        world['payload']['dasar']=(await native.ringkasan_jeda(db,jenis='giling',kode=world['proc'].kode_proses))['dasar']
    assert (await post(world)).status_code==200
    async with pg() as db:
        events=(await db.scalars(select(JedaCatatan).order_by(JedaCatatan.id))).all()
        assert [(e.aksi,e.asal_lama,e.sebab) for e in events]==[('hentikan',True,'Listrik padam'),('kondisi',False,'Mesin giling rusak')]
    assert await counts(pg)==[1,1,1]

async def test_session_revocation(pg,world):
    from hmu_core import AksesProdukAnggota
    async with pg() as db:
        grant=await db.scalar(select(AksesProdukAnggota).where(AksesProdukAnggota.user_id==world['uid']))
        grant.aktif=False;await db.commit()
    r=await post(world);assert r.status_code==403,r.text
    assert await counts(pg)==[0,0,1]

@pytest.mark.parametrize('case',['foreign_company','actor_mismatch','changed_signature'])
async def test_direct_internal_proof_denies_without_mutation(pg,world,case):
    import hashlib,hmac,time
    from hmu_identitas.ruang_data import klaim_sesi
    async with pg() as db:
        a=await db.scalar(select(ProduksiAkun).where(ProduksiAkun.user_id==world['uid']))
        u=await db.get(User,a.user_id)
        body=dict(auth=dict(actor=u.id,account_id=a.id,session_version=a.token_version,base_role='admin',admin=True,warehouse=u.default_warehouse_id,warehouse_filter=None),kode=world['proc'].kode_proses,sebab='Mesin giling rusak',sebab_lain=None,waktu=None,alasan='',catatan='uji',dasar=world['payload']['dasar'],kunci=world['payload']['kunci_kiriman'],zone='Asia/Jakarta')
    payload=bridge._b64(json.dumps(body,separators=(',',':')).encode())
    claims={**klaim_sesi(),'actor':u.id,'exp':int(time.time())+2,'path':'/jeda-kondisi/giling#simpan-v1:'+hashlib.sha256(payload.encode()).hexdigest(),'contract':1,'ability':'jeda-kondisi:simpan'}
    if case=='foreign_company':claims['company_id']+=1
    if case=='actor_mismatch':claims['actor']+=1
    proof=bridge._b64(json.dumps(claims,separators=(',',':')).encode())
    sig=bridge._b64(hmac.new(bridge._KUNCI,proof.encode(),hashlib.sha256).digest())
    if case=='changed_signature':sig='x'+sig[1:]
    r=await bridge._KLIEN.post('/api/v1/jeda-kondisi/giling',json={'payload':payload},headers={'x-reader-proof':proof,'x-reader-signature':sig})
    assert r.status_code==403,r.text
    assert await counts(pg)==[0,0,1]

@pytest.mark.parametrize('width,role',[(390,'admin'),(1280,'operator')])
@pytest.mark.skipif(os.getenv('UJI_JEDA_BROWSER')!='1',reason='Browser delta eksplisit')
async def test_operator_ui_existing_entry_and_recovery(pg,world,monkeypatch,width,role):
    from tests.pg.jeda_writer_browser import browser
    from playwright.async_api import expect
    c=world['c'] if role=='admin' else await _client(pg,role,'Gudang 1')
    before=await facts(pg);responses=[]
    try:
        async with browser(c,width) as page:
            page.on('response',lambda r:responses.append((r.url,r.status,r.headers.get('x-padiflow-writer'))))
            await page.goto(page.fixture_base+'/pekerjaan')
            await page.locator('section[aria-label="Pekerjaan"] a[href*="tab=berjalan"]').first.click()
            target=page.locator('a[href^="/proses-aktif/giling/'+world['proc'].kode_proses+'"]').first
            await target.wait_for();await target.click()
            root=page.locator('[data-giling-ringkas]');await expect(root).to_have_attribute('data-ready','1')
            await page.get_by_role('button',name='Perbarui kondisi jeda',exact=True).click()
            await page.get_by_label('Sebab berhenti',exact=True).select_option('Mesin giling rusak')
            await page.get_by_label('Catatan kondisi (opsional)',exact=True).fill('Uji UI '+role)
            await page.get_by_role('button',name='Periksa sebelum simpan',exact=True).click()
            await page.get_by_role('heading',name='Periksa sebelum konfirmasi',exact=True).wait_for()
            out=Path(os.environ['BUKTI_JEDA_WRITER']);out.mkdir(parents=True,exist_ok=True)
            await page.screenshot(path=str(out/f'konfirmasi-{width}.png'),full_page=True)
            if width==390:
                real=bridge._KLIEN.post
                async def lose(*args,**kwargs):
                    r=await real(*args,**kwargs)
                    if '/giling' in args[0] and r.status_code==200:raise httpx.ReadError('Sintetis respons hilang setelah commit')
                    return r
                with monkeypatch.context() as m:
                    m.setattr(bridge._KLIEN,'post',lose)
                    await page.get_by_role('button',name='Konfirmasi pencatatan',exact=True).click()
                    await expect(root.locator('[data-galat]')).to_contain_text('Status penyimpanan belum dapat dipastikan')
                await expect(page.get_by_label('Sebab berhenti',exact=True)).to_be_disabled()
                await root.locator('[data-terbaru]').click()
                await expect(root.locator('[data-pesan]')).to_contain_text('telah terkonfirmasi')
            else:
                await page.get_by_role('button',name='Konfirmasi pencatatan',exact=True).click()
                await expect(root.locator('[data-pesan]')).to_contain_text('Kondisi jeda diperbarui')
                assert any('/ubah-kondisi-jeda' in u and s==200 and marker=='laravel-rust/0.2.0;jeda-kondisi-v1' for u,s,marker in responses)
            assert await counts(pg)==[1,1,1]
            await page.get_by_role('tab',name='Riwayat',exact=True).click()
            await expect(root.get_by_text('Mesin giling rusak · Uji UI '+role,exact=True)).to_be_visible()
            assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
            await page.screenshot(path=str(out/f'tersimpan-{width}.png'),full_page=True)
            await page.reload();await expect(page.locator('[data-giling-ringkas]')).to_have_attribute('data-ready','1')
            assert await counts(pg)==[1,1,1] and await facts(pg)==before
    finally:
        if c is not world['c']:await c.aclose()

async def test_unavailable_binary_only_falls_back_before_send(pg,world,monkeypatch):
    binary=os.environ['PADIFLOW_JEDA_KONDISI_BIN']
    await bridge.tutup()
    monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_BIN','/nonexistent/uji-jeda-writer')
    await bridge.mulai();assert not bridge.siap()
    assert (await post(world)).status_code==200
    monkeypatch.setenv('PADIFLOW_JEDA_KONDISI_BIN',binary)
    await bridge.mulai();assert bridge.siap()
    assert (await post(world)).status_code==200
    assert await counts(pg)==[1,1,1]

async def test_all_other_rows_unchanged(pg,world):
    async def snapshot():
        async with pg() as db:
            tables=(await db.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename NOT IN ('jeda_proses','jeda_catatan','activity_logs') ORDER BY tablename"))).scalars().all()
            return {name:await db.scalar(text('SELECT jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)::text) FROM "'+name.replace('"','""')+'" t')) for name in tables}
    before=await snapshot();assert (await post(world)).status_code==200
    assert await snapshot()==before

async def test_full_web_lifecycle_four_workers(pg,world):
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
    await bridge.tutup()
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
                r=await c.post('/api/actions/ubah-kondisi-jeda',json=world['payload'])
                assert r.status_code==200,r.text
                assert r.headers['x-padiflow-writer']=='laravel-rust/0.2.0;jeda-kondisi-v1'
                replies=await asyncio.gather(*(c.post('/api/actions/ubah-kondisi-jeda',json=world['payload']) for _ in range(8)))
                assert all(r.status_code==200 for r in replies),[r.text for r in replies]
                assert await counts(pg)==[1,1,1]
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
    await bridge.mulai();assert bridge.siap()

async def test_legacy_grant_normalized_role_preserved(pg,world):
    from hmu_core import AksesProdukAnggota,ProdukAplikasiPerusahaan
    async with pg() as db:
        grant=await db.scalar(select(AksesProdukAnggota).where(AksesProdukAnggota.user_id==world['uid']))
        await db.delete(grant)
        product=await db.scalar(select(ProdukAplikasiPerusahaan).where(ProdukAplikasiPerusahaan.produk=='padiflow'))
        product.warisan=True
        user=await db.get(User,world['uid']);user.role=' Admin '
        await db.commit()
    r=await post(world);assert r.status_code==200,r.text
    assert r.headers['x-padiflow-writer']=='laravel-rust/0.2.0;jeda-kondisi-v1'
    assert await counts(pg)==[1,1,1]

@pytest.mark.skipif(os.getenv('UJI_JEDA_BROWSER')!='1',reason='Browser delta eksplisit')
async def test_offline_presend_same_intent_ui(pg,world):
    from tests.pg.jeda_writer_browser import browser
    from playwright.async_api import expect
    async with browser(world['c'],390) as page:
        await page.goto(page.fixture_base+'/proses-aktif/giling/'+world['proc'].kode_proses)
        await page.get_by_role('button',name='Perbarui kondisi jeda',exact=True).click()
        await page.get_by_label('Sebab berhenti',exact=True).select_option('Mesin giling rusak')
        await page.get_by_label('Catatan kondisi (opsional)',exact=True).fill('Fixture luring sebelum kirim')
        await page.get_by_role('button',name='Periksa sebelum simpan',exact=True).click()
        await page.context.set_offline(True)
        await page.get_by_role('button',name='Konfirmasi pencatatan',exact=True).click()
        await expect(page.locator('[data-galat]')).to_contain_text('Status penyimpanan belum dapat dipastikan')
        assert await counts(pg)==[0,0,1]
        await page.context.set_offline(False)
        await page.locator('[data-terbaru]').click()
        await expect(page.locator('[data-pesan]')).to_contain_text('telah terkonfirmasi')
        assert await counts(pg)==[1,1,1]

async def test_long_note_native_before_send_only(pg,world,monkeypatch):
    async def no_rpc(*args,**kwargs):raise AssertionError('Oversized command must not be sent')
    monkeypatch.setattr(bridge,'_rpc',no_rpc)
    world['payload']['catatan']='Catatan panjang lama '+('x'*32768)
    r=await post(world);assert r.status_code==200,r.text
    assert 'x-padiflow-writer' not in r.headers
    assert await counts(pg)==[1,1,1]

@pytest.mark.parametrize('outcome',['confirmed','lost_response','rejected'])
async def test_commit_marker_invalidates_other_worker_cache(pg,world,monkeypatch,outcome):
    import tempfile
    from app.performa import NilaiSingkat
    from fastapi import HTTPException
    from app.config import settings
    async def data():
        async with pg() as db:
            a=await db.scalar(select(ProduksiAkun).where(ProduksiAkun.user_id==world['uid']))
            u=await db.get(User,a.user_id)
            return dict(auth=dict(actor=u.id,account_id=a.id,session_version=a.token_version,base_role='admin',admin=True,warehouse=u.default_warehouse_id,warehouse_filter=None),kode=world['proc'].kode_proses,sebab='Mesin giling rusak',sebab_lain=None,waktu=None,alasan='',catatan='uji marker',dasar=world['payload']['dasar'],kunci=world['payload']['kunci_kiriman'],zone=settings.app_timezone)
    # This cache represents another Python worker: call Rust directly so the HTTP
    # middleware/ORM hooks in this process cannot accidentally invalidate it.
    with tempfile.TemporaryDirectory(prefix='uji-jeda-marker-') as directory:
        marker=Path(directory)/'epoch';monkeypatch.setenv('HMU_CACHE_EPOCH',str(marker))
        await bridge.tutup();await bridge.mulai();assert bridge.siap()
        cache=NilaiSingkat(detik=60);calls=[]
        async def read():
            calls.append(1)
            async with pg() as db:return (await db.scalar(select(JedaProses))).sebab
        try:
            assert await cache.ambil('pause',read)=='Listrik padam'
            body=await data()
            if outcome=='rejected':body['dasar']='stale'
            if outcome=='lost_response':
                real=bridge._KLIEN.post
                async def lose(*args,**kwargs):
                    r=await real(*args,**kwargs);assert r.status_code==200,r.text
                    raise httpx.ReadError('Synthetic response lost after durable commit')
                with monkeypatch.context() as m:
                    m.setattr(bridge._KLIEN,'post',lose)
                    with pytest.raises(HTTPException) as exc:await bridge._rpc(body)
                    assert exc.value.status_code==503
            elif outcome=='rejected':
                with pytest.raises(HTTPException) as exc:await bridge._rpc(body)
                assert exc.value.status_code==409
            else:assert (await bridge._rpc(body))['ok'] is True
            expected='Listrik padam' if outcome=='rejected' else 'Mesin giling rusak'
            assert await cache.ambil('pause',read)==expected
            assert len(calls)==(1 if outcome=='rejected' else 2)
            assert marker.exists()==(outcome!='rejected')
            assert list(Path(directory).glob('.epoch-rust-*'))==[]
            assert await counts(pg)==([0,0,1] if outcome=='rejected' else [1,1,1])
        finally:await bridge.tutup()

async def test_marker_io_failure_does_not_relabel_committed_save(pg,world,monkeypatch):
    import tempfile
    with tempfile.TemporaryDirectory(prefix='uji-jeda-marker-io-') as directory:
        monkeypatch.setenv('HMU_CACHE_EPOCH',str(Path(directory)/'missing'/'epoch'))
        await bridge.tutup();await bridge.mulai();assert bridge.siap()
        try:
            r=await post(world);assert r.status_code==200,r.text
            assert await counts(pg)==[1,1,1]
            r=await world['c'].post('/api/actions/status-kondisi-jeda',json=world['payload'])
            assert r.status_code==200 and r.json()['state']=='saved',r.text
        finally:await bridge.tutup()
