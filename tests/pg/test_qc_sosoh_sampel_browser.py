"""Existing take-sample buttons/modal; actual HTTP/Rust/WebKit and owned PG fixture."""
import json,os
from pathlib import Path
import httpx,pytest
from playwright.async_api import expect
from app.web import jeda_kondisi_rust as shared
from app.services import qc_sosoh as native
from tests.pg.test_qc_sosoh_sampel_rust import world,process_world,proses,gudang2,snapshot,counts,rows
from tests.pg.jeda_writer_browser import browser
pytestmark=[pytest.mark.asyncio,pytest.mark.skipif(os.getenv('UJI_JEDA_BROWSER')!='1',reason='Explicit private WebKit delta')]
@pytest.mark.parametrize('width,entry,fault',[(390,'inline','response'),(1280,'inline','none'),(390,'modal','truncated'),(1280,'modal','offline')])
async def test_existing_take_sample_ui_and_canonical_retry(pg,world,monkeypatch,width,entry,fault):
 before=await snapshot(pg);posts=[];states=[];out=Path(os.environ['BUKTI_JEDA_WRITER']);out.mkdir(parents=True,exist_ok=True)
 async with browser(world['c'],width) as page:
  page.set_default_timeout(10000)
  def record(req):
   if '/api/actions/sampel-qc-sosoh' in req.url and req.method=='POST':posts.append(req.post_data_json)
   if '/api/actions/status-sampel-qc-sosoh' in req.url:states.append(req.post_data_json)
  page.on('request',record)
  if entry=='inline':
   await page.goto(page.fixture_base+'/pekerjaan?tab=tindakan&jenis=qc');card=page.locator('details.antrian-item').filter(has=page.locator('a[href$="#qc-sosoh"]')).first;await card.locator('summary').click();await card.get_by_role('link',name='Buka QC penyosohan').click();form=page.locator('[data-qc-editor]');await expect(form).to_be_visible();await page.locator('[data-sr-tab="hasil"]').click();await page.locator('[data-kb-output="medium"] input').fill('5000');await page.locator('[data-sr-tab="qc"]').click();save=form.get_by_role('button',name='Premium',exact=True);err=form.locator('[data-qc-galat]')
  else:
   await page.goto(page.fixture_base+'/pekerjaan?buka=sampel_qc_sosoh&nilai='+world['kode']);form=page.locator('#lembar');await expect(form.locator('[data-name="kode_proses"]')).to_have_value(world['kode']);await form.locator('#f_jenis').select_option('premium');save=form.locator('#simpan');err=form
  await page.screenshot(path=str(out/f'sampel-before-{width}-{entry}.png'),full_page=True)
  real=shared._KLIEN.post;rpc=[]
  async def transport(*args,**kw):
   if fault=='offline' and args[0]=='/api/v1/qc-sosoh/sampel':raise httpx.ConnectError('Synthetic connection failure before commit')
   response=await real(*args,**kw);rpc.append(dict(path=args[0],status=response.status_code,response=response.json()))
   if fault=='response' and args[0]=='/api/v1/qc-sosoh/sampel' and response.status_code==200:raise httpx.ReadError('Synthetic response lost after actual sample commit')
   return response
  async def no_native(*a,**kw):raise AssertionError('No Native sample fallback after dispatch')
  if fault=='truncated':await page.evaluate("""() => {window._sampleFetch=fetch;window._sampleTruncated=0;window.fetch=async function(url,opts){const r=await window._sampleFetch.apply(this,arguments);if(String(url).endsWith('/api/actions/sampel-qc-sosoh')&&opts&&opts.method==='POST'){if(r.status!==200||r.headers.get('x-padiflow-writer')!=='laravel-rust/0.2.0;qc-sosoh-sampel-v1')throw Error('Expected real sample commit');window._sampleTruncated++;return new Response('{',{status:200,headers:r.headers});}return r;};}""")
  if fault=='offline':await page.context.set_offline(True);await expect(save).to_be_disabled();assert await counts(pg)==[0,0];await page.context.set_offline(False);await expect(save).to_be_enabled()
  with monkeypatch.context() as m:
   m.setattr(native,'ambil_sampel',no_native);m.setattr(shared._KLIEN,'post',transport);await save.click()
   if fault!='none':
    await expect(err).to_contain_text('mencoba kembali' if entry=='inline' else 'Simpan belum terkonfirmasi')
    current=await counts(pg);expected=[0,0] if fault=='offline' else [1,1]
    if current!=expected:
     diagnostic=dict(posts=posts,status_reads=states,rpc=rpc,visible_error=(await err.inner_text())[:1500],counts=current,synthetic_only=True);(out/f'diagnostic-sample-{width}-{entry}-{fault}.json').write_text(json.dumps(diagnostic,indent=2)+'\n')
     assert current==expected,diagnostic
    if entry=='modal':assert await form.locator('.grup').evaluate('(n)=>n.inert')
  if fault!='none':
   if fault=='truncated':assert await page.evaluate('window._sampleTruncated')==1;await page.evaluate('window.fetch=window._sampleFetch')
   with monkeypatch.context() as m:m.setattr(native,'ambil_sampel',no_native);await save.click()
  if entry=='inline':await expect(form.locator('[data-qc-identitas]')).to_contain_text('Premium');assert await page.locator('[data-kb-output="medium"] input').input_value()=='5000'
  else:await expect(form).not_to_be_visible()
  assert await counts_after(pg)==[1,1];q=(await rows(pg))[0];assert q['jenis']=='premium' and q['polishing_process_id']==world['pid'] and q['hasil_pada'] is None and q['kadar_air'] is None
  assert await snapshot(pg)==before
  if fault!='none':assert len(states)==1 and states[0]==posts[0] and len(posts)==(2 if fault=='offline' else 1)
  if fault=='offline':assert posts[0]==posts[1]
  assert all(p['kunci_kiriman'] for p in posts)
  await page.goto(page.fixture_base+'/riwayat-qc/beras-hasil-sosoh/'+world['kode'],wait_until='domcontentloaded');await expect(page.locator('[data-qc-sosoh]')).to_contain_text('1 sampel');await expect(page.locator('[data-qc-sosoh]')).to_contain_text('Premium');
  tab=page.get_by_role('tab',name='Sampel & hasil',exact=True);await tab.click();await expect(tab).to_have_attribute('aria-selected','true');await expect(page.locator('[data-qc-lengkapi="'+str(q['id'])+'"]').first).to_be_visible();await page.reload(wait_until='domcontentloaded');await expect(page.locator('[data-qc-sosoh]')).to_contain_text('1 sampel');assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth');await page.screenshot(path=str(out/f'sampel-after-{width}-{entry}.png'),full_page=True)
  (out/f'sampel-{width}-{entry}-{fault}.json').write_text(json.dumps(dict(browser='WebKit',viewport=width,entry=entry,fault=fault,posts=len(posts),status_reads=len(states),sample_audit_counts=await counts(pg),material_unchanged=True,synthetic_only=True),indent=2)+'\n')
async def counts_after(pg):
 for _ in range(100):
  result=await counts(pg)
  if result==[1,1]:return result
  await __import__('asyncio').sleep(.05)
 return result

@pytest.mark.parametrize('width,fault',[(390,'response'),(1280,'none')])
async def test_qc_take_lab_cancel_history_chain(pg,world,monkeypatch,width,fault):
 from tests.pg.test_qc_sosoh_batal_rust import count as cancel_count
 before=await snapshot(pg);out=Path(os.environ['BUKTI_JEDA_WRITER']);out.mkdir(parents=True,exist_ok=True);cancel_posts=[];reads=[]
 async with browser(world['c'],width) as page:
  page.set_default_timeout(10000)
  def record(req):
   if '/api/actions/batalkan-sampel-qc-sosoh' in req.url and req.method=='POST':cancel_posts.append(req.post_data_json)
   if '/api/actions/status-batalkan-sampel-qc-sosoh' in req.url:reads.append(req.post_data_json)
  page.on('request',record)
  await page.goto(page.fixture_base+'/pekerjaan?tab=tindakan&jenis=qc');card=page.locator('details.antrian-item').filter(has=page.locator('a[href$="#qc-sosoh"]')).first;await card.locator('summary').click();await card.get_by_role('link',name='Buka QC penyosohan').click();form=page.locator('[data-qc-editor]');await expect(form).to_be_visible()
  async def never(*a,**kw):raise AssertionError('QC chain must use active Rust writers')
  with monkeypatch.context() as m:
   m.setattr(native,'ambil_sampel',never);await form.get_by_role('button',name='Premium',exact=True).click();await expect(form.locator('[data-qc-identitas]')).to_contain_text('Premium');await form.locator('[name="kadar_air"]').fill('13,455');await form.locator('[name="md"]').fill('123,456');m.setattr(native,'isi_hasil',never);await form.get_by_role('button',name='Simpan hasil QC').click();await expect(page.locator('[data-qc-sosoh]')).to_contain_text('Kadar air 13,46%')
  q=(await rows(pg))[0];assert q['hasil_pada'] is not None
  await page.goto(page.fixture_base+'/riwayat-qc/beras-hasil-sosoh/'+world['kode']+'?tab_qc=sampel',wait_until='domcontentloaded');await page.get_by_role('link',name='Batalkan sampel',exact=True).click();dialog=page.locator('#lembar');await expect(dialog.locator('[data-name="sampel_id"]')).to_have_value(str(q['id']));await dialog.locator('#f_alasan').fill('Sampel <uji> salah diambil')
  real=shared._KLIEN.post
  async def lost(*args,**kw):
   r=await real(*args,**kw)
   if args[0]=='/api/v1/qc-sosoh/batal' and r.status_code==200:raise httpx.ReadError('Synthetic cancellation response lost AFTER real commit')
   return r
  with monkeypatch.context() as m:
   m.setattr(native,'batalkan_sampel',never)
   if fault=='response':m.setattr(shared._KLIEN,'post',lost)
   await dialog.locator('#simpan').click()
   if fault=='response':await expect(dialog).to_contain_text('Simpan belum terkonfirmasi');assert await cancel_count(pg)==[1,1];assert await dialog.locator('.grup').evaluate('(n)=>n.inert')
  if fault=='response':
   with monkeypatch.context() as m:m.setattr(native,'batalkan_sampel',never);await dialog.locator('#simpan').click()
  await expect(dialog).not_to_be_visible();await expect(page.locator('[data-qc-sosoh]')).to_contain_text('Dibatalkan');await expect(page.locator('[data-qc-sosoh]')).to_contain_text('MD 123,46');assert await cancel_count(pg)==[1,1] and await counts(pg)==[1,1];current=(await rows(pg))[0]
  assert {k:v for k,v in current.items() if k not in ('dibatalkan_pada','dibatalkan_oleh_id','alasan_batal')}=={k:v for k,v in q.items() if k not in ('dibatalkan_pada','dibatalkan_oleh_id','alasan_batal')};assert await snapshot(pg)==before
  assert len(cancel_posts)==1 and len(reads)==(1 if fault=='response' else 0)
  if reads:assert reads[0]==cancel_posts[0]
  await page.reload(wait_until='domcontentloaded');await expect(page.locator('[data-qc-sosoh]')).to_contain_text('Dibatalkan');await expect(page.locator('[data-qc-sosoh]')).to_contain_text('Kadar air 13,46%');assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth');await page.screenshot(path=str(out/f'qc-chain-{width}-{fault}.png'),full_page=True)
  (out/f'qc-chain-{width}-{fault}.json').write_text(json.dumps(dict(browser='WebKit',width=width,steps=['Ambil sampel','Simpan hasil QC #176','Batalkan sampel','Riwayat/refresh'],cancel_posts=len(cancel_posts),status_reads=len(reads),sample_count=1,cancel_audit_count=1,lab_identity_material_preserved=True,synthetic_only=True),indent=2)+'\n')
