"""Scoped server paging/summary through normal read routes, synthetic fixtures."""
from uuid import uuid4
from datetime import timedelta
import pytest
from sqlalchemy import select,func
from app.models import User,PermintaanTransferBarang,FinishedGoodsStock,TransferBarang
from app.database import now_local
from app.services import transfer_barang as s,transfer_barang_sumber as stock
from tests.pg.test_transfer_barang import lokasi,world
from tests.pg.test_riwayat_transfer_terpadu import campuran,pabrik
from tests.pg.test_riwayat_giling import _klien
pytestmark=pytest.mark.asyncio

async def fixture_requests(pg,w):
 async with pg() as db:
  user=await db.get(User,w['user']);source=stock.publik(await stock.sumber(db,user=user,jenis='barang',id=str(w['source'])))
  for index in range(65):
   db.add(PermintaanTransferBarang(sumber_jenis='barang',sumber_id=str(w['source']),sumber=source,asal_id=w['wh'],tujuan_id=w['target'],satuan='karung',jumlah_minta=1,jumlah_setuju=0,status='diminta' if index<45 else 'ditolak',diminta_oleh=user.id,waktu_minta=now_local()+timedelta(seconds=index),ditutup=index>=45,kunci='page-fixture:'+uuid4().hex,sidik='a'*64))
  await db.commit()

async def test_request_page_count_status_and_document_search(pg,lokasi):
 w=lokasi;await fixture_requests(pg,w)
 async with await _klien(pg,peran='admin',gudang=None) as c:
  r=await c.get('/api/transfer-bertahap?paginasi=1&per_halaman=20&halaman=2');assert r.status_code==200,r.text;d=r.json()
  assert d['page']['total']==45 and d['page']['pages']==3 and len(d['page']['request_ids'])==20 and len(d['permintaan'])==20
  counts=d['page']['group_counts'];assert counts['active']==45 and counts['ended']==20 and counts['requests']==65
  keys=d['page']['request_ids'];assert len(set(keys))==20
  last=await c.get('/api/transfer-bertahap?paginasi=1&per_halaman=20&halaman=999');assert last.status_code==200,last.text
  assert last.json()['page']['page']==3 and len(last.json()['page']['request_ids'])==5
  closed=await c.get('/api/transfer-bertahap?paginasi=1&status=selesai_ditutup');assert closed.status_code==200,closed.text;assert closed.json()['page']['total']==20
  full_lot=d['permintaan'][0]['lot'];copied=await c.get('/api/transfer-bertahap',params=dict(paginasi='1',cari=full_lot,status=''));assert copied.json()['page']['total']==65
  doc=d['permintaan'][0]['nomor'];found=await c.get('/api/transfer-bertahap',params=dict(paginasi='1',cari=doc,status=''))
  assert found.status_code==200,found.text;assert found.json()['page']['total']==1
  empty=await c.get('/api/transfer-bertahap?paginasi=1&cari=NO-SUCH-SYNTHETIC-DOC');assert empty.status_code==200;assert empty.json()['page']['total']==0 and empty.json()['page']['group_counts']['requests']==65
 async with pg() as db:
  assert await db.scalar(select(func.count()).select_from(TransferBarang))==0
  assert (await db.get(FinishedGoodsStock,w['source'])).jumlah_karung==100

async def test_history_pages_cover_native_items_and_total_without_double_count(pg,lokasi):
 w=lokasi;ids=[]
 async with pg() as db:
  user=await db.get(User,w['user'])
  for _ in range(21):
   req=await s.minta(db,user=user,jenis='barang',id=str(w['source']),tujuan_id=w['target'],jumlah='1',kunci_kiriman=uuid4().hex,commit=False,kabari=False);ids.append(-req['id'])
  await s.setujui_banyak(db,user=user,items=[dict(permintaan_id=id,berat_kg='1') for id in ids],commit=False)
  await s.buat(db,user=await db.get(User,w['operator']),items=[dict(permintaan_id=id,berat_kg='1') for id in ids],kunci_kiriman=uuid4().hex)
 async with await _klien(pg,peran='operator',gudang='Gudang 1') as c:
  first=await c.get('/api/transfer-bertahap?paginasi=1&tab=riwayat&per_halaman=20');assert first.status_code==200,first.text;a=first.json()['page']
  assert a['total']==21 and len(a['history_rows'])==20 and a['totals']['kg']=='1050.00'
  second=await c.get('/api/transfer-bertahap?paginasi=1&tab=riwayat&per_halaman=20&halaman=2');assert second.status_code==200,second.text;b=second.json()['page']
  assert len(b['history_rows'])==1 and b['total']==21 and b['totals']==a['totals']
  keys=[r['baris_kunci'] for r in a['history_rows']+b['history_rows']];assert len(set(keys))==21
 async with pg() as db:assert await db.scalar(select(func.count()).select_from(TransferBarang))==1

@pytest.mark.parametrize('width',[390,1280])
async def test_browser_backend_paging_keyboard_back_and_preserved_selection(pg,lokasi,width):
 from playwright.async_api import expect
 from tests.pg.test_transfer_pk_halaman import browser_app,BASE
 from pathlib import Path
 import os
 w=lokasi;await fixture_requests(pg,w)
 async with browser_app(pg,peran='admin',gudang=None,width=width) as (page,c,_):
  await page.goto(BASE+'/transfer-bertahap')
  await expect(page.locator('#pk-pages')).to_contain_text('1–20 dari 45')
  first=page.locator('#pk-daftar [name=pilih]:visible').first;identity=await first.get_attribute('value');await first.check()
  await page.locator('[data-page-next]').focus();await page.keyboard.press('Enter')
  await expect(page.locator('#pk-pages')).to_contain_text('21–40 dari 45')
  await expect(page.locator('#pk-terpilih')).to_have_text('1 permintaan dipilih')
  assert await page.locator('[data-page-next]').evaluate('(el)=>el===document.activeElement')
  await page.go_back();await expect(page.locator('#pk-pages')).to_contain_text('1–20 dari 45')
  await expect(page.locator(f'#pk-daftar [name=pilih][value="{identity}"]:visible')).to_be_checked()
  await page.go_forward();await expect(page.locator('#pk-pages')).to_contain_text('21–40 dari 45')
  await page.reload();await expect(page.locator('#pk-terpilih')).to_have_text('1 permintaan dipilih')
  assert 'selection_scope=' in page.url
  from urllib.parse import urlparse,parse_qs,urlencode
  parts=urlparse(page.url);query=parse_qs(parts.query);query['selection_scope']=['other-synthetic-context']
  await page.goto(BASE+parts.path+'?'+urlencode(query,doseq=True))
  await expect(page.locator('#pk-pilihan')).to_be_hidden()
  await expect(page.locator('#pk-pesan')).to_contain_text('konteks petugas atau gudang berbeda')
  await page.locator('[data-page-size]').select_option('10');await expect(page.locator('#pk-pages')).to_contain_text('1–10 dari 45')
  await page.get_by_role('button',name='Selesai & ditutup · 20 permintaan').click()
  await expect(page.locator('#pk-pages')).to_contain_text('1–10 dari 20')
  await page.locator('#pk-cari').fill('NO-SUCH-SYNTHETIC-DOC')
  await expect(page.locator('#pk-pages')).to_contain_text('0–0 dari 0')
  await expect(page.locator('#pk-request-stats')).to_contain_text('45')
  assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
  await page.goto(BASE+'/transfer-bertahap?status=aktif&halaman=999&per_halaman=20')
  await expect(page.locator('#pk-pages')).to_contain_text('41–45 dari 45')
  assert parse_qs(urlparse(page.url).query)['halaman']==['3']
  await page.screenshot(path=str(Path(os.environ['KARUNG_OUT'])/f'backend-pages-{width}.png'),full_page=True)

async def test_pk_and_legacy_document_search_matches_displayed_item_codes(pg,campuran):
 async with await _klien(pg,peran='admin',gudang=None) as c:
  result=await c.get('/api/transfer-bertahap?paginasi=1&tab=riwayat');assert result.status_code==200,result.text
  page=result.json()['page'];assert page['total']==3 and len(page['history_rows'])==3
  from decimal import Decimal
  assert Decimal(page['totals']['kg'])==3500
  keys=[row['baris_kunci'] for row in page['history_rows']];assert len(set(keys))==3
  for row in page['history_rows']:
   response=await c.get('/api/transfer-bertahap',params=dict(paginasi='1',tab='riwayat',cari=row['nomor']))
   assert response.status_code==200,response.text
   filtered=response.json()['page'];assert filtered['total']==1,(row['nomor'],filtered)
   assert filtered['history_rows'][0]['baris_kunci']==row['baris_kunci']
