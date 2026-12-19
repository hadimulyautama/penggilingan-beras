"""QC read presentation only; same Rust projection and Native writers/SSR."""
import copy,json,os
from pathlib import Path
import httpx,pytest
from bs4 import BeautifulSoup
from app.web import qc_sosoh_react as view
from tests.pg.test_qc_sosoh_detail_rust import world,seed,facts
from tests.pg.test_form_selesai_penyosohan import proses,gudang2
from tests.pg.test_catatan_sumber_pk import _client
from tests.pg.jeda_writer_browser import browser
pytestmark=pytest.mark.asyncio

def main(html):return BeautifulSoup(html,'html.parser').select_one('main[data-rqd-beras]')
def clear_seeds(node):
 for t in node.select('[data-qc-react-seed]'):
  for k in ('data-qc-react-kind','data-qc-react-seed'):t.attrs.pop(k,None)
 return node

def normalized_table(table):
 return [[dict(tag=cell.name,scope=cell.get('scope'),label=cell.get('data-label'),text=' '.join(cell.stripped_strings),buttons=[dict(kind=b.get('data-qc-lengkapi'),jenis=b.get('data-jenis'),label=b.get('data-label'),waktu=b.get('data-waktu'),text=b.get_text(' ',strip=True)) for b in cell.select('button')],links=[dict(href=a.get('href'),text=a.get_text(' ',strip=True)) for a in cell.select('a')]) for cell in row.find_all(['th','td'],recursive=False)] for row in table.select('tr')]

@pytest.mark.parametrize('role,warehouse,allowed',[('admin','Gudang 2',True),('operator','Gudang 2',True),('operator','Gudang 1',False)])
async def test_seed_is_exact_native_html_without_business_queries_or_grants(pg,world,monkeypatch,role,warehouse,allowed):
 await seed(pg,world);before=await facts(pg);c=await _client(pg,role,warehouse);url='/riwayat-qc/beras-hasil-sosoh/'+world['kode']
 try:
  await c.get(url)
  active=await c.get(url,headers={'X-HMU-Company':'999'})
  with monkeypatch.context() as p:p.setenv('PADIFLOW_QC_SOSOH_REACT','0');baseline=await c.get(url)
  assert active.status_code==baseline.status_code==(200 if allowed else 403)
  if allowed:
   a=main(active.text);b=main(baseline.text);tables=a.select('[data-qc-react-seed]');assert len(tables)==3
   for table in tables:
    data=json.loads(table['data-qc-react-seed']);assert data['contract']==1 and data['kode']==world['kode'] and len(data['context'])==64
    assert all(not r['lengkapi'] and not r['boleh_batal'] for r in data['rows']) if data['kind']=='sampel' and role=='operator' else True
   assert str(clear_seeds(a))==str(b)
   # Builder performs presentation only, no await or SQL.
   import ast,inspect
   tree=ast.parse(inspect.getsource(view));assert not any(isinstance(n,(ast.AsyncFunctionDef,ast.Await)) for n in ast.walk(tree))
  assert await facts(pg)==before
 finally:await c.aclose()

@pytest.mark.parametrize('width',[375,390,1280])
@pytest.mark.parametrize('role',['operator','admin'])
async def test_actual_react_tables_equal_native_controls_and_pixels(pg,world,monkeypatch,tmp_path,width,role):
 from playwright.async_api import expect
 await seed(pg,world);before=await facts(pg);c=await _client(pg,role,'Gudang 2');out=Path(os.environ.get('BUKTI_QC_REACT',str(tmp_path)));out.mkdir(parents=True,exist_ok=True)
 bundle=Path(__file__).parents[2]/'frontend/riwayat-navigasi/dist/riwayat-nav.js'
 try:
  async with browser(c,width) as page:
   page.set_default_timeout(10000);root=page.locator('main[data-rqd-beras]')
   # Use exactly the same server-authorized DOM for the before/after pair.
   # Returning a no-op module lets Native progressive controllers finish;
   # the actual built module is then installed as a supported late arrival.
   async def delayed(route):await route.fulfill(status=200,content_type='application/javascript',body='/* synthetic late module */')
   await page.route('**/riwayat-ui/**',delayed)
   await page.goto(page.fixture_base+'/riwayat-qc/beras-hasil-sosoh',wait_until='domcontentloaded');await page.locator('[data-dl-row]').first.wait_for()
   await page.get_by_role('link',name=world['kode'],exact=True).first.click();await expect(root).to_contain_text('6 sampel');await page.locator('#qc-tab-sampel').click()
   async def geometry(table):
    await page.evaluate('document.fonts.ready')
    await table.locator('tbody tr').first.scroll_into_view_if_needed()
    return await table.evaluate("""table=>{const b=table.getBoundingClientRect();return {rect:{x:b.x,y:b.y,width:b.width,height:b.height,scrollY:scrollY,dpr:devicePixelRatio},cells:Array.from(table.querySelectorAll('thead th,tbody th,tbody td'),e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e),p=getComputedStyle(e,'::before');return {x:r.x-b.x,y:r.y-b.y,width:r.width,height:r.height,font:s.font,fontWeight:s.fontWeight,lineHeight:s.lineHeight,color:s.color,padding:s.padding,display:s.display,labelFont:p.font,labelWeight:p.fontWeight,labelContent:p.content}})}}""")
   tables=root.locator('table[data-qc-react-kind]');await expect(tables).to_have_count(3)
   native_dom=[normalized_table(t) for t in main(await page.content()).select('table[data-qc-react-kind]')]
   sample=page.locator('table[data-qc-react-kind="sampel"]');native_geometry=await geometry(sample)
   native_png=await sample.locator('tbody tr').first.screenshot();(out/f'{role}-{width}-native.png').write_bytes(native_png)
   await page.add_script_tag(content=bundle.read_text(),type='module');await expect(root.locator('[data-qc-react="1"]')).to_have_count(3)
   active_dom=[normalized_table(t) for t in main(await page.content()).select('table[data-qc-react-kind]')];assert active_dom==native_dom
   assert await page.locator('[data-react-riwayat]').count()==0
   assert await root.locator('[data-qc-lengkapi]').count()==(2 if role=='admin' else 0)
   active_geometry=await geometry(sample);active_png=await sample.locator('tbody tr').first.screenshot();(out/f'{role}-{width}-react.png').write_bytes(active_png)
   (out/f'{role}-{width}-geometry.json').write_text(json.dumps(dict(react=active_geometry,native=native_geometry),indent=2))
   assert active_geometry==native_geometry,'Read geometry or typography changed'
   (out/f'{role}-{width}-visual.json').write_text(json.dumps(dict(comparison='same authorized DOM before/after real built module',dom_equal=True,typography_wrap_and_row_heights_equal=True,max_column_delta_px=max(abs(ac[k]-nc[k]) for ac,nc in zip(active_geometry['cells'],native_geometry['cells']) for k in ('x','width')),png_bytes_identical=active_png==native_png,visual_review_required=True),indent=2))
   await page.unroute('**/riwayat-ui/**',delayed)
   response=await page.reload(wait_until='commit');assert response.status==200
   try:await expect(root.locator('[data-qc-react="1"]')).to_have_count(3,timeout=30000)
   except AssertionError:
    (out/f'{role}-{width}-refresh.html').write_text(await page.content());raise
   await page.locator('#qc-tab-asal').click();await expect(page.get_by_role('link',name='Lihat proses '+world['kode']).last).to_be_visible()
   await page.get_by_role('link',name='← Kembali ke daftar Riwayat QC beras',exact=True).click();await page.locator('[data-dl-row]').first.wait_for()
   assert await page.locator('[data-qc-react="1"]').count()==0
  assert await facts(pg)==before
 finally:await c.aclose()

async def test_large_seed_falls_back_to_complete_native_html(pg,world,monkeypatch):
 await seed(pg,world);before=await facts(pg);url='/riwayat-qc/beras-hasil-sosoh/'+world['kode']
 with monkeypatch.context() as m:
  m.setenv('PADIFLOW_QC_SOSOH_REACT','0');baseline=await world['c'].get(url)
 with monkeypatch.context() as m:
  m.setattr(view,'MAX_SEED',1);actual=await world['c'].get(url)
 assert actual.status_code==baseline.status_code==200
 assert str(main(actual.text))==str(main(baseline.text))
 assert len(main(actual.text).select('[data-qc-react-seed]'))==0
 assert 'Identitas lama tetap' in actual.text and '123,46' in actual.text
 assert await facts(pg)==before

async def test_existing_admin_editor_and_rust_writer_after_react_mount(pg,world,monkeypatch):
 from playwright.async_api import expect
 from app.web import jeda_kondisi_rust as shared
 from app.services import qc_sosoh as native
 from sqlalchemy import select
 from app import models as M
 await seed(pg,world);before=await facts(pg);await shared.mulai();assert shared.siap_qc_sosoh_hasil()
 async with pg() as db:
  q=await db.scalar(select(M.SampelQcSosoh).where(M.SampelQcSosoh.hasil_pada.is_(None),M.SampelQcSosoh.dibatalkan_pada.is_(None)).order_by(M.SampelQcSosoh.id));qid=q.id
 replies=[]
 try:
  async with browser(world['c'],390) as page:
   page.on('response',lambda r:replies.append((r.status,r.headers.get('x-padiflow-writer'))) if r.request.method=='POST' and r.url.split('?')[0].endswith('/api/actions/qc-sosoh') else None)
   await page.goto(page.fixture_base+'/riwayat-qc/beras-hasil-sosoh/'+world['kode']+'?tab_qc=sampel',wait_until='domcontentloaded')
   await expect(page.locator('[data-qc-react="1"]')).to_have_count(3)
   await page.locator('[data-qc-lengkapi="'+str(qid)+'"]').click();form=page.locator('[data-qc-editor]');await expect(form).to_be_visible()
   await form.locator('[name="md"]').fill('123,456');await form.evaluate('(e)=>window.__qcDraft=e')
   await page.locator('#qc-tab-asal').click();await page.locator('#qc-tab-sampel').click()
   assert await form.evaluate('(e)=>e===window.__qcDraft')
   await expect(form.locator('[name="md"]')).to_have_value('123,456')
   async def never(*a,**kw):raise AssertionError('Existing Rust writer must remain active')
   with monkeypatch.context() as m:
    m.setattr(native,'isi_hasil',never);await form.locator('[data-qc-simpan]').click()
    await expect(page.locator('main[data-rqd-beras]')).to_contain_text('MD 123,46')
    await expect(page.locator('[data-qc-lengkapi="'+str(qid)+'"]')).to_have_count(0)
    await expect(page.locator('[data-qc-react="1"]')).to_have_count(3)
   assert replies==[(200,'laravel-rust/0.2.0;qc-sosoh-hasil-v1')]
  after=await facts(pg)
  assert {k:v for k,v in after.items() if k not in ('sampel_qc_sosoh','activity_logs')}=={k:v for k,v in before.items() if k not in ('sampel_qc_sosoh','activity_logs')}
  new=[x for x in after['activity_logs'] if x not in before['activity_logs']];assert len(new)==1 and new[0]['field_name']=='hasil_qc'
  changed=[x for x in after['sampel_qc_sosoh'] if x not in before['sampel_qc_sosoh']];assert len(changed)==1 and changed[0]['id']==qid and changed[0]['md']==123.46
 finally:await shared.tutup()

async def test_late_module_keeps_native_draft_node_and_values(pg,world):
 import asyncio
 from playwright.async_api import expect
 await seed(pg,world);before=await facts(pg);gate=asyncio.Event()
 async with browser(world['c'],390) as page:
  async def hold(route):await gate.wait();await route.continue_()
  await page.route('**/riwayat-ui/**',hold)
  try:
   await page.goto(page.fixture_base+'/riwayat-qc/beras-hasil-sosoh/'+world['kode']+'?tab_qc=sampel',wait_until='commit')
   await page.locator('[data-qc-sosoh][data-siap="1"]').wait_for()
   await page.locator('[data-qc-lengkapi]').first.click();form=page.locator('[data-qc-editor]');await expect(form).to_be_visible()
   await form.locator('[name="md"]').fill('45,678');await form.evaluate('(e)=>window.__qcLateDraft=e');gate.set()
   await expect(page.locator('html')).to_have_attribute('data-qc-react-module','1')
   assert await form.evaluate('(e)=>e===window.__qcLateDraft');await expect(form.locator('[name="md"]')).to_have_value('45,678')
   assert await page.locator('[data-qc-react="1"]').count()==0
   assert await page.locator('#qc-panel-sampel tbody tr').count()==6
  finally:gate.set()
 assert await facts(pg)==before

async def test_invalid_seed_preserves_all_native_controls(pg,world,monkeypatch):
 from playwright.async_api import expect
 await seed(pg,world);before=await facts(pg);original=view.siapkan
 def corrupt(request,name,context):
  original(request,name,context)
  if 'QC_REACT_SEEDS' in context:
   for s in context['QC_REACT_SEEDS'].values():s['context']='wrong-context'
 with monkeypatch.context() as m:
  m.setattr(view,'siapkan',corrupt)
  async with browser(world['c'],390) as page:
   await page.goto(page.fixture_base+'/riwayat-qc/beras-hasil-sosoh/'+world['kode']+'?tab_qc=sampel',wait_until='domcontentloaded')
   await expect(page.locator('[data-qc-react="native"]')).to_have_count(3)
   assert await page.locator('#qc-panel-sampel tbody tr').count()==6
   assert await page.locator('[data-qc-lengkapi]').count()==2
   await page.locator('[data-qc-lengkapi]').first.click();await expect(page.locator('[data-qc-editor]')).to_be_visible()
 assert await facts(pg)==before

@pytest.mark.parametrize('navigation',[0,1])
async def test_detached_read_dom_and_open_editor_survive_same_request_cache(navigation):
 """Networkless WebKit: real built module, synthetic DOM, no app/DB writes."""
 from playwright.async_api import async_playwright,expect
 from tests.profil_browser import mesin
 bundle=Path(__file__).parents[2]/'frontend/riwayat-navigasi/dist/riwayat-nav.js'
 sample=dict(id=1,jenis='Medium',kode_jenis='medium',pengambil='Uji',waktu='19/12/2026 12:00',nilai='Belum diisi',batal=False,alasan=None,hasil=None,pemeriksa=None,lengkapi=True,boleh_batal=True,pemetaan='Sesi 1',pemetaan_waktu=None)
 seed=dict(contract=1,kind='sampel',kode='POL-UJI',context='synthetic-session',rows=[dict(sample,id=n) for n in range(1,602)])
 from html import escape
 html='<div class="bingkai" data-pindah-konteks="synthetic-session"><main data-rqd-beras><b class="rhs-code">POL-UJI</b><form data-qc-editor hidden><input name="draft" value="tetap"></form><table data-qc-react-kind="sampel" data-qc-react-seed="'+escape(json.dumps(seed),quote=True)+'"><tbody><tr><td>Native lengkap</td></tr></tbody></table></main></div><div class="laporan-nav"><nav class="laporan-nav__jenis"><a href="/riwayat-qc">Riwayat QC</a></nav></div><script data-padi-react data-nav-react="'+str(navigation)+'"></script>'
 async with async_playwright() as pw:
  b=await mesin(pw).launch()
  try:
   page=await b.new_page();await page.route('**/*',lambda r:r.fulfill(status=200,content_type='text/html',body=html))
   await page.goto('https://qc-synthetic.invalid/riwayat-qc/beras-hasil-sosoh/POL-UJI');await page.add_script_tag(content=bundle.read_text(),type='module')
   table=page.locator('table');await expect(table).to_have_attribute('data-qc-react','1');assert await table.locator('tbody tr').count()==601
   await expect(page.locator('[data-react-riwayat]')).to_have_count(navigation)
   await page.evaluate('window.__main=document.querySelector("main");window.__table=document.querySelector("table");window.__form=document.querySelector("form");window.__main.remove()')
   await page.wait_for_function('!window.__table.dataset.qcReact');assert 'Medium' in await page.evaluate('window.__table.innerText')
   await page.evaluate('window.__form.hidden=false;document.querySelector(".bingkai").append(window.__main)')
   await expect(page.locator('form')).to_be_visible();await expect(table).to_contain_text('Medium');assert await table.get_attribute('data-qc-react') is None
   await expect(page.locator('[name="draft"]')).to_have_value('tetap')
   await page.evaluate('window.__form.hidden=true;window.__main.append(document.createTextNode(" "))');await expect(table).to_have_attribute('data-qc-react','1')
   assert await page.locator('form').evaluate('(e)=>e===window.__form')
  finally:await b.close()

async def test_historical_missing_names_and_cancel_reason_match_native_presentation():
 from types import SimpleNamespace as S
 from starlette.requests import Request
 from tests.pg.test_qc_sosoh_detail_rust import FIXED
 from app.web.tampilan import templates
 req=Request({'type':'http','method':'GET','path':'/riwayat-qc/beras-hasil-sosoh/POL-UJI','headers':[]})
 q=S(id=1,jenis='medium',waktu_sampel=FIXED,dibatalkan_pada=FIXED,alasan_batal=None,hasil_pada=FIXED)
 data=dict(hasil=[],sesi=[],sampel=[dict(q=q,pengambil=None,pemeriksa=None,nilai='0,00',sesi=None,alokasi=None)],jenis_label={'medium':'Medium'},catatan=[],sementara=False,menunggu=0,komponen=[])
 ctx=dict(qc_sosoh=data,qc_kode='POL-UJI',PINDAH_KONTEKS='fixture',akun=S(is_admin=True),MUTU_AKTIF=True,PORTAL_READ_ONLY=False)
 view.siapkan(req,'qc_sosoh_riwayat.html',ctx);assert req.state.qc_react_reason=='READY';r=ctx['QC_REACT_SEEDS']['sampel']['rows'][0]
 assert r['pengambil']==r['pemeriksa']==r['alasan']=='None' and not r['lengkapi'] and not r['boleh_batal']
 html=templates.env.get_template('_qc_sosoh.html').render(**ctx)
 assert 'Dibatalkan</strong> · None' in html and '<small>None</small>' in html

async def test_operator_no_js_keeps_canonical_read_page(pg,world):
 from urllib.parse import urlsplit
 from playwright.async_api import expect
 await seed(pg,world);before=await facts(pg);c=await _client(pg,'operator','Gudang 2')
 try:
  async with browser(c,390) as holder:
   ctx=await holder.context.browser.new_context(viewport={'width':390,'height':1000},java_script_enabled=False)
   try:
    await ctx.add_cookies([dict(name=x.name,value=x.value,url=holder.fixture_base) for x in c.cookies.jar])
    page=await ctx.new_page()
    async def isolated(route):
     if urlsplit(route.request.url).netloc==urlsplit(holder.fixture_base).netloc:await route.continue_()
     else:await route.abort()
    await page.route('**/*',isolated)
    # Canonical list link carries its page/filter context; bare legacy Operator
    # URLs retain their existing progressive shell behavior.
    r=await page.goto(holder.fixture_base+'/riwayat-qc/beras-hasil-sosoh/'+world['kode']+'?daftar_batas=20&daftar_halaman=1&daftar_cari=',wait_until='commit')
    assert r.status==200 and r.headers['x-padiflow-qc-detail-reader']=='laravel-rust'
    root=page.locator('main[data-rqd-beras]');await expect(root).to_contain_text('123,46');await expect(root).to_contain_text('Identitas lama tetap')
    assert await root.locator('[data-qc-react="1"]').count()==0
    assert await root.locator('[data-qc-editor],[data-qc-lengkapi]').count()==0
    assert await root.locator('table[data-qc-react-kind="sampel"] tbody tr').count()==6
   finally:await ctx.close()
  assert await facts(pg)==before
 finally:await c.aclose()
