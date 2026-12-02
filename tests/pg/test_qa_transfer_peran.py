"""Live-source ordinary role journeys; synthetic accounts and private stock."""
import json,os
from pathlib import Path
from decimal import Decimal as D
import pytest
from sqlalchemy import select,func
from playwright.async_api import expect
from app.models import User,FinishedGoodsStock,PermintaanTransferBarang,TransferBarang,ActivityLog
from app.database import now_local
from tests.pg.test_transfer_barang import lokasi,world
from tests.pg.test_transfer_pk_halaman import browser_app,BASE
pytestmark=pytest.mark.asyncio

@pytest.fixture(autouse=True)
def bukti_transfer(tmp_path,monkeypatch):
 out=Path(os.environ.get('KARUNG_OUT',str(tmp_path/'transfer-peran')))
 out.mkdir(parents=True,exist_ok=True)
 monkeypatch.setenv('KARUNG_OUT',str(out))

@pytest.mark.parametrize('role,warehouse',[
 ('admin',None),('superadmin',None),('operator','Gudang 1'),('operator','Gudang 2')])
@pytest.mark.parametrize('width',[390,1280])
async def test_meminta_atau_memerintahkan_transfer_lewat_ui(pg,lokasi,role,warehouse,width):
 w=lokasi
 async with pg() as db:
  src=await db.get(FinishedGoodsStock,w['source']);src.jasa_id=None
  extra=FinishedGoodsStock(product_sku_id=w['sku'],source_type='retur',source_id=None,
    jumlah_karung=10,berat_total_kg=500,warehouse_id=w['target'],waktu=now_local(),input_by=w['user'],kemasan_mengurangi_stok=False)
  db.add(extra);await db.commit();eid=extra.id
  source_id=eid if role=='operator' and warehouse=='Gudang 2' else w['source']
  total_before=await db.scalar(select(func.sum(FinishedGoodsStock.jumlah_karung)))
 admin=role in ('admin','superadmin')
 async with browser_app(pg,peran=role,gudang=warehouse,width=width) as (page,client,_):
  response=await page.goto(BASE+'/transfer-bertahap');assert response.status==200
  await expect(page.locator('#tp-segar')).to_have_attribute('data-status','segar')
  data=(await client.get('/api/transfer-bertahap')).json()
  if admin:
   await expect(page.locator('#tb-buka')).to_be_visible();await page.locator('#tb-buka').click()
  else:
   await expect(page.locator('#tp-minta-konteks')).to_be_visible();await page.locator('#tp-minta-konteks').click()
  await expect(page.locator('#tb-pesan')).to_contain_text('sumber tersedia')
  await page.locator('#tb-cari-form [name=jenis]').select_option('barang')
  await page.locator('#tb-cari-form [name=cari]').fill('Baris stok #'+str(source_id))
  await page.locator('#tb-cari-form').get_by_role('button',name='Cari sumber',exact=True).click()
  await page.locator('#tb-sumber article').filter(has_text='Baris stok #'+str(source_id)).get_by_role('button',name='Pilih sumber ini',exact=True).click()
  await page.locator('#tb-form [name=jumlah]').fill('5')
  if admin:
   target=next(x for x in data['tujuan_barang'] if x['id']==w['target'])
   await page.locator('#tb-form [name=pabrik]').select_option(str(target['pabrik_id']))
   await page.locator('#tb-form [name=gudang]').select_option(str(w['target']))
  else:
   assert int(await page.locator('#tb-form [name=gudang]').input_value())==data['gudang_kerja']['gudang_id']
  route='/api/transfer-barang/'+('perintah' if admin else 'permintaan')
  async with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith(route)) as call:
   await page.locator('#tb-simpan').click()
  saved=await call.value;assert saved.status==200,await saved.text()
  result=await saved.json();rid=-result['id']
  await expect(page.locator('#tb-panel')).not_to_be_visible()
  await expect(page.locator('#pk-daftar')).to_contain_text('Baris stok #'+str(source_id))
  assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
  out=Path(os.environ['KARUNG_OUT']);out.mkdir(exist_ok=True)
  label=role+'-'+(warehouse or 'all').replace(' ','_')+'-'+str(width)
  await page.screenshot(path=str(out/(label+'.png')),full_page=True)
  report=dict(role=role,gudang=warehouse,width=width,route=route,http=saved.status,request_id=rid,source_id=source_id,status='PASS')
 async with pg() as db:
  req=await db.get(PermintaanTransferBarang,rid)
  assert req.status==('disetujui' if admin else 'diminta')
  assert req.jumlah_minta==5 and req.jumlah_setuju==(5 if admin else 0)
  assert await db.scalar(select(func.count()).select_from(TransferBarang))==0
  assert await db.scalar(select(func.sum(FinishedGoodsStock.jumlah_karung)))==total_before
  assert await db.scalar(select(func.count()).select_from(ActivityLog).where(ActivityLog.table_name=='permintaan_transfer_barang',ActivityLog.record_id==rid))>=1
  report.update(document_status=req.status,stock_unchanged=True,audit=True)
  (out/(label+'.json')).write_text(json.dumps(report,indent=2)+'\n')

from tests.pg.test_transfer_pk_multilokasi import antar_pabrik,pabrik

@pytest.mark.parametrize('role,warehouse',[
 ('admin',None),('superadmin',None),('operator','Gudang 2')])
@pytest.mark.parametrize('width',[390,1280])
async def test_detail_langsung_memilih_lot_dan_admin_hanya_memilih_tujuan(pg,antar_pabrik,role,warehouse,width):
 pabrik=antar_pabrik
 from app.models import PermintaanPk,InternalTransfer
 from app.services import transfer
 admin=role!='operator'
 async with browser_app(pg,peran=role,gudang=warehouse,width=width) as (page,client,_):
  await page.goto(BASE+'/stok/pk/detail?gudang=g1&kode='+pabrik['lot'])
  label='Perintah transfer' if admin else 'Minta lot'
  await expect(page.get_by_role('link',name='Minta lot' if admin else 'Perintah transfer',exact=True)).to_have_count(0)
  catalogs=[]
  page.on('request',lambda r:catalogs.append(r.url) if '/api/transfer-barang/sumber?' in r.url else None)
  await page.get_by_role('link',name=label,exact=True).click()
  await expect(page.locator('#tb-form')).to_be_visible()
  await expect(page.locator('#tb-pemilih')).not_to_be_visible()
  await expect(page.locator('#tb-barang')).to_contain_text(pabrik['lot'])
  assert not catalogs
  await expect(page.locator('#tb-form [name=karung_pk]')).to_have_value('120')
  await expect(page.locator('#tb-form [name=jumlah]')).to_have_value('6000')
  assert await page.locator('#tb-form [name=karung_pk]').evaluate('(e)=>e===document.activeElement')
  if admin:
   data=(await client.get('/api/transfer-bertahap')).json()
   target=next(x for x in data['tujuan_barang'] if x['id']!=pabrik.get('g1') and x['gudang_nama'].startswith('Gudang 2'))
   await page.locator('#tb-form [name=pabrik]').select_option(str(target['pabrik_id']))
   await page.locator('#tb-form [name=gudang]').select_option(str(target['id']))
  else:
   await page.locator('#tb-form [name=karung_pk]').fill('23')
   await page.locator('#tb-form [name=curah_pk]').fill('2')
  route='/api/transfer-barang/'+('perintah' if admin else 'permintaan')
  async with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith(route)) as call:
   await page.locator('#tb-simpan').click()
  response=await call.value;assert response.status==200,await response.text()
  await expect(page.locator('#tb-panel')).not_to_be_visible()
  assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
  out=Path(os.environ['KARUNG_OUT']);label='detail-direct-'+role+'-'+str(width)
  await page.screenshot(path=str(out/(label+'.png')),full_page=True)
 async with pg() as db:
  assert await db.scalar(select(func.count()).select_from(PermintaanPk))==1
  r=await db.scalar(select(PermintaanPk))
  assert r.status==('disetujui' if admin else 'diminta') and r.berat_minta_kg==(6000 if admin else 1152)
  assert await transfer.saldo_pk(db,pabrik['proses_id'])==6000
  assert await db.scalar(select(func.count()).select_from(InternalTransfer))==0
  (out/(label+'.json')).write_text(json.dumps(dict(role=role,width=width,source_preselected=True,
       catalog_not_loaded=True,quantity_carried=6000,document_status=r.status,stock_unchanged=True,status='PASS'),indent=2)+'\n')

@pytest.mark.parametrize('width',[390,1280])
@pytest.mark.parametrize('kind,field,n,unit',[('barang','source','5','karung'),('curah','broken','123.45','kg')])
async def test_admin_perintah_dari_detail_barang_dan_halaman_transfer_satuan_tepat(pg,lokasi,width,kind,field,n,unit):
 w=lokasi;sid=w[field]
 async with browser_app(pg,peran='admin',gudang=None,width=width) as (page,client,_):
  await page.goto(BASE+f'/stok/sumber/{kind}/{sid}')
  catalogs=[];page.on('request',lambda r:catalogs.append(r.url) if '/api/transfer-barang/sumber?' in r.url else None)
  await page.get_by_role('link',name='Perintah transfer',exact=True).click()
  await expect(page.locator('#tb-form')).to_be_visible()
  assert not catalogs
  await expect(page.locator('#tb-jumlah-label')).to_contain_text('Jumlah sak / karung' if unit=='karung' else 'Berat curah')
  await expect(page.locator('#tb-pemilik')).not_to_have_text('Milik pabrik')
  await page.locator('#tb-form [name=jumlah]').fill(n)
  assert await page.locator('#tb-form [name=jumlah]').get_attribute('step')==('1' if unit=='karung' else '0.01')
  data=(await client.get('/api/transfer-bertahap')).json();target=next(x for x in data['tujuan_barang'] if x['id']==w['target'])
  await page.locator('#tb-form [name=pabrik]').select_option(str(target['pabrik_id']))
  await page.locator('#tb-form [name=gudang]').select_option(str(w['target']))
  async with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/api/transfer-barang/perintah')) as call:
   await page.locator('#tb-simpan').click()
  response=await call.value;assert response.status==200,await response.text()
  rid=-(await response.json())['id']
  await expect(page.locator('#tb-panel')).not_to_be_visible()
  assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
  out=Path(os.environ['KARUNG_OUT']);await page.screenshot(path=str(out/f'direct-{kind}-{width}.png'),full_page=True)
 async with pg() as db:
  r=await db.get(PermintaanTransferBarang,rid)
  assert r.sumber_id==str(sid) and r.sumber_jenis==kind and r.satuan==unit and r.jumlah_setuju==D(n) and r.status=='disetujui'
  assert await db.scalar(select(func.count()).select_from(TransferBarang))==0
  (out/f'direct-{kind}-{width}.json').write_text(json.dumps(dict(source=kind,source_id=sid,quantity=n,unit=unit,role='admin',width=width,stock_unchanged=True,catalog_not_loaded=True,status='PASS'),indent=2)+'\n')

@pytest.mark.parametrize('width',[390,1280])
async def test_perintah_transfer_dari_halaman_transfer_curah_menggunakan_kg(pg,lokasi,width):
 w=lokasi
 async with browser_app(pg,peran='admin',gudang=None,width=width) as (page,client,_):
  await page.goto(BASE+'/transfer-bertahap');await expect(page.locator('#tb-buka')).to_be_visible()
  await page.locator('#tb-buka').click();await expect(page.locator('#tb-pesan')).to_contain_text('sumber tersedia')
  await page.locator('#tb-cari-form [name=jenis]').select_option('curah')
  await page.locator('#tb-cari-form [name=cari]').fill('Baris stok #'+str(w['broken']))
  await page.locator('#tb-cari-form').get_by_role('button',name='Cari sumber',exact=True).click()
  await page.locator('#tb-sumber article').filter(has_text='Baris stok #'+str(w['broken'])).get_by_role('button',name='Pilih sumber ini').click()
  await expect(page.locator('#tb-jumlah-label')).to_have_text('Berat curah (kg)')
  await page.locator('#tb-form [name=jumlah]').fill('123.45')
  data=(await client.get('/api/transfer-bertahap')).json();target=next(x for x in data['tujuan_barang'] if x['id']==w['target'])
  await page.locator('#tb-form [name=pabrik]').select_option(str(target['pabrik_id']))
  await page.locator('#tb-form [name=gudang]').select_option(str(w['target']))
  async with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/api/transfer-barang/perintah')) as call:await page.locator('#tb-simpan').click()
  response=await call.value;assert response.status==200,await response.text()
  rid=-(await response.json())['id']
  await expect(page.locator('#tb-panel')).not_to_be_visible()
 async with pg() as db:
  req=await db.get(PermintaanTransferBarang,rid)
  assert req.jumlah_setuju==D('123.45') and req.satuan=='kg' and req.status=='disetujui'
  assert await db.scalar(select(func.count()).select_from(TransferBarang))==0
