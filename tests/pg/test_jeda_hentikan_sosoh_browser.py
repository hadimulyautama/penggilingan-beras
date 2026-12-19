"""Actual operator Sosoh screen, same form/theme; real HTTP/Rust, synthetic transport faults."""
import json,os
from pathlib import Path
import httpx,pytest
from playwright.async_api import expect
from app.web import jeda_kondisi_rust as shared
from app.penggilingan.gudang1.services import jeda as native
from tests.pg.test_jeda_hentikan_sosoh_rust import world,proses,gudang2,snapshot,counts
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.formulir import cap_formulir
from tests.pg.jeda_writer_browser import browser
pytestmark=[pytest.mark.asyncio,pytest.mark.skipif(os.getenv('UJI_JEDA_BROWSER')!='1',reason='Explicit WebKit delta')]
async def open_history(root,role):
 if role=='admin':await root.get_by_role('tab',name='Riwayat',exact=True).click()
 else:
  summary=root.get_by_text('Riwayat hasil, jeda, bahan & waktu proses',exact=True)
  if await summary.evaluate('s=>!s.parentElement.open'):await summary.click()
@pytest.mark.parametrize('width,role,fault',[(390,'admin','response'),(1280,'operator','none'),(390,'admin','truncated'),(390,'admin','offline')])
async def test_operator_menu_halt_history_and_recovery(pg,world,monkeypatch,width,role,fault):
 c=world['c'] if role=='admin' else await _client(pg,role,'Gudang 2');before=await snapshot(pg);posts=[];markers=[];committed=False;out=Path(os.environ['BUKTI_JEDA_WRITER']);out.mkdir(parents=True,exist_ok=True)
 try:
  async with browser(c,width) as page:
   def request(req):
    if req.url.endswith('/api/actions/hentikan-proses') and req.method=='POST':posts.append(req.post_data_json)
   page.on('request',request);page.on('response',lambda r:markers.append((r.url,r.status,r.headers.get('x-padiflow-writer'))))
   await page.goto(page.fixture_base+'/pekerjaan');await page.locator('section[aria-label="Pekerjaan"] a[href*="tab=berjalan"]').first.click();await page.locator('a[href^="/proses-aktif/sosoh/'+world['kode']+'"]').first.click()
   root=page.locator('[data-sosoh-ringkas]');await expect(root).to_have_attribute('data-ready','1');await root.get_by_role('button',name='Hentikan sementara',exact=True).click()
   await root.get_by_label('Sebab berhenti',exact=True).select_option('Mesin sosoh rusak');await root.get_by_label('Catatan kondisi (opsional)',exact=True).fill('Uji berhenti '+fault);await root.get_by_role('button',name='Periksa sebelum simpan',exact=True).click();await expect(root.locator('[data-review]')).to_contain_text('Sebab: Mesin sosoh rusak')
   await page.screenshot(path=str(out/f'konfirmasi-{width}-{fault}.png'),full_page=True)
   real=shared._KLIEN.post
   async def lost(*args,**kw):
    nonlocal committed
    response=await real(*args,**kw)
    if args[0].endswith('/jeda-hentikan/penyosohan') and response.status_code==200:
     assert response.headers.get('x-padiflow-writer')=='laravel-rust/0.2.0;jeda-hentikan-sosoh-v1';committed=True;raise httpx.ReadError('Synthetic response lost AFTER real commit')
    return response
   async def no_native(*a,**kw):raise AssertionError('Native fallback after RPC forbidden')
   if fault=='truncated':
    await page.evaluate("""() => {window._ujiFetch=window.fetch;window._ujiTruncated=0;window.fetch=async function(url,options){const r=await window._ujiFetch.apply(this,arguments);if(String(url).endsWith('/api/actions/hentikan-proses')&&options&&options.method==='POST'){if(r.status!==200||r.headers.get('x-padiflow-writer')!=='laravel-rust/0.2.0;jeda-hentikan-sosoh-v1')throw Error('Expected real Rust commit');window._ujiTruncated++;return new Response('{',{status:r.status,headers:r.headers});}return r;};} """)
   if fault=='offline':await page.context.set_offline(True)
   with monkeypatch.context() as m:
    m.setattr(native,'hentikan',no_native)
    if fault=='response':m.setattr(shared._KLIEN,'post',lost)
    await root.get_by_role('button',name='Konfirmasi pencatatan',exact=True).click()
    if fault!='none':
     await expect(root.locator('[data-galat]')).to_contain_text('Status penyimpanan belum dapat dipastikan');await expect(root.get_by_role('button',name='Baca status terbaru',exact=True)).to_be_visible();assert await counts(pg)==([0,0,0] if fault=='offline' else [1,1,1]);await expect(root.get_by_label('Catatan kondisi (opsional)',exact=True)).to_have_value('Uji berhenti '+fault)
   if fault!='none':
    if fault=='response':
     await page.reload();await expect(root.get_by_label('Catatan kondisi (opsional)',exact=True)).to_have_value('Uji berhenti '+fault)
    if fault=='offline':await page.context.set_offline(False)
    if fault=='truncated':assert await page.evaluate('window._ujiTruncated')==1;await page.evaluate('window.fetch=window._ujiFetch')
    with monkeypatch.context() as m:
     m.setattr(native,'hentikan',no_native);await root.get_by_role('button',name='Baca status terbaru',exact=True).click()
    await expect(root.locator('[data-pesan]')).to_contain_text('Penghentian sementara telah terkonfirmasi')
   await expect(root.get_by_role('button',name='Lanjutkan penyosohan',exact=True)).to_be_visible()
   assert len(posts)==(2 if fault=='offline' else 1)
   if fault=='offline':assert posts[0]==posts[1]
   if fault=='response':assert committed
   else:assert any('/hentikan-proses' in u and status==200 and marker=='laravel-rust/0.2.0;jeda-hentikan-sosoh-v1' for u,status,marker in markers)
   assert await counts(pg)==[1,1,1]
   status=await c.post('/api/actions/status-hentikan-sosoh',json=posts[-1],headers={'X-CSRF-Token':cap_formulir(c)});assert status.status_code==200 and status.json()['state']=='saved',status.text
   await open_history(root,role);await expect(root.get_by_text('Mesin sosoh rusak · Uji berhenti '+fault,exact=True)).to_be_visible();assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
   await page.screenshot(path=str(out/f'tersimpan-{width}-{fault}.png'),full_page=True);await page.reload();await expect(root.get_by_role('button',name='Lanjutkan penyosohan',exact=True)).to_be_visible();await open_history(root,role);await expect(root.get_by_text('Mesin sosoh rusak · Uji berhenti '+fault,exact=True)).to_be_visible()
   assert await counts(pg)==[1,1,1] and await snapshot(pg)==before
   (out/f'proof-{width}-{fault}.json').write_text(json.dumps({'viewport':width,'role':role,'fault':fault,'entry':'Pekerjaan → Berjalan → Sosoh → Hentikan sementara → Konfirmasi → Riwayat','actual_rust':True,'same_intent_receipt_recovery':fault!='none','pause_events':1,'audits':1,'other_tables_unchanged':True,'real_data':False},indent=2)+'\n')
 finally:
  if c is not world['c']:await c.aclose()

@pytest.mark.parametrize('width,external',[(390,'active'),(1280,'resumed')])
async def test_offline_stale_replay_retains_draft_and_unlocks(pg,world,monkeypatch,width,external):
 """Offline intent gets definitive 409 after another valid operator event; no recovery loop."""
 from datetime import timedelta
 from sqlalchemy import select
 from app.database import now_local
 from app.models import User,JedaCatatan
 before=await snapshot(pg);posts=[];reads=[];note='Draf luring tetap tersedia';out=Path(os.environ['BUKTI_JEDA_WRITER'])
 async with browser(world['c'],width) as page:
  page.on('request',lambda req:posts.append(req.post_data_json) if req.url.endswith('/api/actions/hentikan-proses') and req.method=='POST' else reads.append(req.url) if '/api/actions/sosoh-ringkas/' in req.url and req.method=='GET' else None)
  await page.goto(page.fixture_base+'/pekerjaan');await page.locator('section[aria-label="Pekerjaan"] a[href*="tab=berjalan"]').first.click();await page.locator('a[href^="/proses-aktif/sosoh/'+world['kode']+'"]').first.click()
  root=page.locator('[data-sosoh-ringkas]');await expect(root).to_have_attribute('data-ready','1');await root.get_by_role('button',name='Hentikan sementara',exact=True).click();await root.get_by_label('Sebab berhenti',exact=True).select_option('Mesin sosoh rusak');await root.get_by_label('Catatan kondisi (opsional)',exact=True).fill(note);await root.get_by_role('button',name='Periksa sebelum simpan',exact=True).click()
  await page.context.set_offline(True);await root.get_by_role('button',name='Konfirmasi pencatatan',exact=True).click();await expect(root.locator('[data-galat]')).to_contain_text('Status penyimpanan belum dapat dipastikan');assert await counts(pg)==[0,0,0]
  async with pg() as db:
   user=await db.get(User,world['uid']);t=now_local()-timedelta(hours=1)
   await native.hentikan(db,user=user,jenis='penyosohan',kode=world['kode'],sebab='Listrik padam',waktu_kejadian=t,alasan_terlambat='Skenario operator kedua',kunci_kiriman='other-halt')
   if external=='resumed':await native.lanjutkan(db,user=user,jenis='penyosohan',kode=world['kode'],waktu_kejadian=t+timedelta(minutes=10),alasan_terlambat='Operator kedua selesai',kunci_kiriman='other-resume')
  assert await counts(pg)==[1,1,1];await page.context.set_offline(False)
  async def no_native(*a,**kw):raise AssertionError('No fallback after recovery replay RPC')
  with monkeypatch.context() as m:
   m.setattr(native,'hentikan',no_native);await root.get_by_role('button',name='Baca status terbaru',exact=True).click();await expect(root.locator('[data-pesan]')).to_contain_text('Kiriman ulang ditolak:')
  await expect(root.get_by_label('Catatan kondisi (opsional)',exact=True)).to_have_value(note);await expect(root.get_by_label('Catatan kondisi (opsional)',exact=True)).to_be_enabled();assert len(posts)==2 and posts[0]==posts[1] and reads
  state=await root.evaluate('(e)=>e.pfSosohPresentationState');assert not state['uncertain'] and not state['stale'] and not state['review'];assert await counts(pg)==[1,1,1]
  rejected=dict(posts[-1]);status=await world['c'].post('/api/actions/status-hentikan-sosoh',json=rejected);assert status.status_code==200 and status.json()['state']=='absent'
  await page.reload();await expect(root.get_by_label('Catatan kondisi (opsional)',exact=True)).to_have_value(note);await expect(root.get_by_label('Catatan kondisi (opsional)',exact=True)).to_be_enabled();assert len(posts)==2
  if external=='active':
   await expect(root.get_by_role('button',name='Lanjutkan penyosohan',exact=True)).to_be_enabled();await root.get_by_role('button',name='Tutup formulir',exact=True).click();assert await counts(pg)==[1,1,1]
  else:
   await root.get_by_role('button',name='Periksa sebelum simpan',exact=True).click();await expect(root.locator('[data-review]')).to_be_visible();assert len(posts)==2
   with monkeypatch.context() as m:
    m.setattr(native,'hentikan',no_native);await root.get_by_role('button',name='Konfirmasi pencatatan',exact=True).click();await expect(root.get_by_role('button',name='Lanjutkan penyosohan',exact=True)).to_be_visible()
   assert await counts(pg)==[2,2,2] and len(posts)==3 and posts[-1]['kunci_kiriman']==rejected['kunci_kiriman'] and posts[-1]['dasar']!=rejected['dasar']
  assert await snapshot(pg)==before and not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
  async with pg() as db:
   rows=(await db.scalars(select(JedaCatatan).where(JedaCatatan.kunci_kiriman==rejected['kunci_kiriman']))).all();assert len(rows)==(1 if external=='resumed' else 0)
  await page.screenshot(path=str(out/f'recovery-stale-{width}-{external}.png'),full_page=True)
  (out/f'proof-stale-{width}-{external}.json').write_text(json.dumps({'viewport':width,'external':external,'canonical_rejection':409,'draft_retained':True,'unlocked':True,'reloaded_without_replay':True,'explicit_reinspection_required':True,'unrelated_tables_unchanged':True,'synthetic_only':True},indent=2)+'\n')
