"""Existing QC menu/modal, real WebKit/HTTP/Rust, with uncertain transport recovery."""
import json,os
from pathlib import Path
import httpx,pytest
from playwright.async_api import expect
from app.web import jeda_kondisi_rust as shared
from app.services import qc_sosoh as native
from tests.pg.test_qc_sosoh_hasil_rust import world,process_world,proses,gudang2,snapshot,counts,FIELDS
from tests.pg.jeda_writer_browser import browser
pytestmark=[pytest.mark.asyncio,pytest.mark.skipif(os.getenv('UJI_JEDA_BROWSER')!='1',reason='Explicit private browser delta')]

@pytest.mark.parametrize('width,entry,fault',[(390,'inline','response'),(1280,'inline','none'),(390,'modal','truncated'),(1280,'modal','offline')])
async def test_existing_qc_result_ui_and_recovery(pg,world,monkeypatch,width,entry,fault):
 before=await snapshot(pg);posts=[];states=[];out=Path(os.environ['BUKTI_JEDA_WRITER']);out.mkdir(parents=True,exist_ok=True)
 async with browser(world['c'],width) as page:
  page.set_default_timeout(10000)
  def record(req):
   if '/api/actions/qc-sosoh' in req.url and req.method=='POST':posts.append(req.post_data_json)
   if '/api/actions/status-qc-sosoh' in req.url:states.append(req.post_data_json)
  page.on('request',record)
  if entry=='inline':
   await page.goto(page.fixture_base+'/pekerjaan?tab=tindakan&jenis=qc')
   card=page.locator('details.antrian-item').filter(has=page.locator('a[href$="#qc-sosoh"]')).first;await card.locator('summary').click();await card.get_by_role('link',name='Buka QC penyosohan').click()
   root=page.locator('[data-qc-sosoh]');await expect(root).to_be_visible();await root.locator('[data-qc-lengkapi="'+str(world['qid'])+'"]').click();form=page.locator('[data-qc-editor]');await expect(form).to_be_visible()
   await page.locator('[data-sr-tab="hasil"]').click();await page.locator('[data-kb-output="medium"] input').fill('5000');await page.locator('[data-sr-tab="qc"]').click()
   field=lambda k:form.locator('[name="'+k+'"]');save=form.get_by_role('button',name='Simpan hasil QC');error=form.locator('[data-qc-galat]')
  else:
   await page.goto(page.fixture_base+'/pekerjaan?buka=qc_sosoh&nilai='+str(world['qid']));form=page.locator('#lembar');await expect(form.locator('#f_md')).to_be_visible();field=lambda k:form.locator('#f_'+k);save=form.locator('#simpan');error=form
  for k,v in zip(FIELDS,['13,455','9,995','123,456','1,005','45,678']):await field(k).fill(v)
  if entry=='inline':await form.locator('details > summary').filter(has_text='Catatan lab').click()
  await field('catatan_lab').fill('Lab <uji> & 😀')
  await page.screenshot(path=str(out/f'qc-before-{width}-{entry}.png'),full_page=True)
  real=shared._KLIEN.post
  async def lost(*args,**kw):
   if fault=='offline' and args[0]=='/api/v1/qc-sosoh/hasil':raise httpx.ConnectError('Synthetic connection failure before commit')
   response=await real(*args,**kw)
   if args[0]=='/api/v1/qc-sosoh/hasil' and response.status_code==200:raise httpx.ReadError('Synthetic loss after actual QC commit')
   return response
  async def no_native(*a,**kw):raise AssertionError('No Native result fallback after dispatch')
  if fault=='truncated':await page.evaluate("""() => {window._qcFetch=fetch;window._qcTruncated=0;window.fetch=async function(url,opts){const r=await window._qcFetch.apply(this,arguments);if(String(url).endsWith('/api/actions/qc-sosoh')&&opts&&opts.method==='POST'){if(r.status!==200||r.headers.get('x-padiflow-writer')!=='laravel-rust/0.2.0;qc-sosoh-hasil-v1')throw Error('Expected real QC commit');window._qcTruncated++;return new Response('{',{status:200,headers:r.headers});}return r;};}""")
  if fault=='offline':
   await page.context.set_offline(True);await expect(save).to_be_disabled();assert await counts(pg)==[0,0]
   await page.context.set_offline(False);await expect(save).to_be_enabled()
  with monkeypatch.context() as m:
   m.setattr(native,'isi_hasil',no_native)
   if fault in ('response','offline'):m.setattr(shared._KLIEN,'post',lost)
   await save.click()
   if fault!='none':
    await expect(error).to_contain_text('Simpan belum terkonfirmasi');assert await counts(pg)==([0,0] if fault=='offline' else [1,1]);assert await field('md').input_value()=='123,456';assert await field('md').is_disabled() if entry=='inline' else await form.locator('.grup').evaluate('(n)=>n.inert')
  if fault!='none':
   if fault=='offline':await page.context.set_offline(False)
   if fault=='truncated':assert await page.evaluate('window._qcTruncated')==1;await page.evaluate('window.fetch=window._qcFetch')
   with monkeypatch.context() as m:m.setattr(native,'isi_hasil',no_native);await save.click()
  if entry=='inline':
   await expect(page.locator('[data-qc-sosoh]')).to_contain_text('Kadar air 13,46%');assert await page.locator('[data-kb-output="medium"] input').input_value()=='5000'
  else:await expect(form).not_to_be_visible()
  assert await counts(pg)==[1,1] and await snapshot(pg)==before
  if fault!='none':assert len(states)==1 and states[0]==posts[0];assert len(posts)==(2 if fault=='offline' else 1)
  if fault=='offline':assert posts[0]==posts[1]
  await page.goto(page.fixture_base+'/riwayat-qc/beras-hasil-sosoh/'+world['kode'],wait_until='domcontentloaded');await expect(page.locator('body')).to_contain_text('MD 123,46');await expect(page.locator('body')).to_contain_text('Lab <uji> & 😀');await page.reload(wait_until="domcontentloaded");await expect(page.locator('body')).to_contain_text('Whiteness 45,68');assert await page.locator('uji').count()==0
  assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
  await page.screenshot(path=str(out/f'qc-after-{width}-{entry}.png'),full_page=True)
  (out/f'qc-{width}-{entry}-{fault}.json').write_text(json.dumps({'browser':'WebKit','viewport':width,'entry':entry,'fault':fault,'write_attempts':len(posts),'status_reads':len(states),'result_audit_counts':await counts(pg),'material_tables_unchanged':True,'synthetic_only':True},indent=2)+'\n')

@pytest.mark.parametrize('entry',['inline','modal'])
async def test_server_validation_leaves_same_fields_editable(pg,world,entry):
 async with browser(world['c'],390) as page:
  page.set_default_timeout(10000)
  if entry=='inline':
   await page.goto(page.fixture_base+'/proses-aktif/sosoh/'+world['kode']+'#qc-sosoh');await page.locator('[data-sr-tab="qc"]').click();await page.locator('[data-qc-lengkapi="'+str(world['qid'])+'"]').click();form=page.locator('[data-qc-editor]');field=form.locator('[name="md"]');save=form.get_by_role('button',name='Simpan hasil QC');err=form.locator('[data-qc-galat]')
  else:
   await page.goto(page.fixture_base+'/pekerjaan?buka=qc_sosoh&nilai='+str(world['qid']));form=page.locator('#lembar');field=form.locator('#f_md');save=form.locator('#simpan');err=form
  await field.fill('10000000000');await save.click();await expect(err).to_contain_text('Periksa nilai pemeriksaan' if entry=='inline' else 'Belum tersimpan');await expect(field).to_be_enabled()
  if entry=='modal':assert not await form.locator('.grup').evaluate('(n)=>n.inert')
  await field.fill('123,456');await save.click();assert await counts_after(pg)==[1,1]
async def counts_after(pg):
 for _ in range(100):
  n=await counts(pg)
  if n==[1,1]:return n
  await __import__('asyncio').sleep(.05)
 return n
