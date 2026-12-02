"""Customer-owned stock, ordinary role UI, plus bounded synthetic read profiling."""
import json,os,time
from pathlib import Path
from decimal import Decimal as D
from app.database import now_local
import pytest
from sqlalchemy import select,func,event
from playwright.async_api import expect
from app.models import User,FinishedGoodsStock,PermintaanTransferBarang,TransferBarang
from app.services import transfer_barang as s
from tests.pg.test_transfer_barang import lokasi,world
from tests.pg.test_transfer_pk_halaman import browser_app,BASE
pytestmark=pytest.mark.asyncio

@pytest.mark.parametrize('role,warehouse',[('admin',None),('superadmin',None),('operator','Gudang 1')])
@pytest.mark.parametrize('width',[390,1280])
async def test_barang_jasa_tetap_milik_pelanggan_dalam_perintah_dan_pemilih(pg,lokasi,role,warehouse,width):
 w=lokasi;out=Path(os.environ['KARUNG_OUT'])
 async with browser_app(pg,peran=role,gudang=warehouse,width=width) as (page,client,_):
  await page.goto(BASE+'/transfer-bertahap');await expect(page.locator('#tp-segar')).to_have_attribute('data-status','segar')
  data=(await client.get('/api/transfer-bertahap')).json()
  await page.locator('#tb-buka' if role!='operator' else '#tp-minta-konteks').click()
  await expect(page.locator('#tb-pesan')).to_contain_text('sumber tersedia')
  await page.locator('#tb-cari-form [name=jenis]').select_option('barang')
  await page.locator('#tb-cari-form [name=cari]').fill('Baris stok #'+str(w['source']))
  async with page.expect_response(lambda r:'/api/transfer-barang/sumber?' in r.url and 'cari=' in r.url) as lookup:
   await page.locator('#tb-cari-form').get_by_role('button',name='Cari sumber',exact=True).click()
  response=await lookup.value;payload=await response.json()
  assert response.status==200
  selected=[x for x in payload['items'] if x['jenis']=='barang' and x['id']==str(w['source'])]
  report=dict(role=role,warehouse=warehouse,owner='Pelanggan A',lookup_http=200,source_visible=bool(selected))
  assert selected and selected[0]['pemilik_id']==w['owners'][0]
  await page.locator('#tb-sumber article').filter(has_text='Baris stok #'+str(w['source'])).get_by_role('button',name='Pilih sumber ini').click()
  target=next(x for x in data['tujuan_barang'] if x['id']==w['target'])
  if role!='operator':
   await page.locator('#tb-form [name=pabrik]').select_option(str(target['pabrik_id']))
   await page.locator('#tb-form [name=gudang]').select_option(str(w['target']))
  await page.locator('#tb-form [name=jumlah]').fill('5')
  async with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/api/transfer-barang/'+('permintaan' if role=='operator' else 'perintah'))) as call:
   await page.locator('#tb-simpan').click()
  saved=await call.value;assert saved.status==200,await saved.text();rid=-(await saved.json())['id']
  async with pg() as db:
   req=await db.get(PermintaanTransferBarang,rid)
   assert req.status==('diminta' if role=='operator' else 'disetujui') and req.sumber['pemilik_id']==w['owners'][0]
   assert (await db.get(FinishedGoodsStock,w['source'])).jasa_id==w['owners'][0]
   assert await db.scalar(select(func.count()).select_from(TransferBarang))==0
  report.update(status='PASS',saved_http=200,document_status='diminta' if role=='operator' else 'disetujui',owner_preserved=True)
  if role=='operator':
   from uuid import uuid4
   from tests.pg.formulir import cap_formulir
   again=await client.post('/api/transfer-barang/permintaan',json=saved.request.post_data_json,headers={'X-CSRF-Token':cap_formulir(client)})
   assert again.status_code==200 and again.json()['ulang'] and again.json()['id']==-rid
   async with pg() as db:
    await s.setujui_banyak(db,user=await db.get(User,w['user']),items=[dict(permintaan_id=rid,berat_kg='5')])
    assert (await db.get(FinishedGoodsStock,w['source'])).jumlah_karung==100
   receiver=(await client.get('/api/transfer-bertahap')).json()
   request=next(x for x in receiver['permintaan'] if x['id']==-rid)
   assert request['status']=='disetujui' and not request['boleh_catat']
   key=uuid4().hex
   async with pg() as db:
    written=await s.buat(db,user=await db.get(User,w['operator']),items=[dict(permintaan_id=rid,berat_kg='5')],kunci_kiriman=key)
   async with pg() as db:
    replay=await s.buat(db,user=await db.get(User,w['operator']),items=[dict(permintaan_id=rid,berat_kg='5')],kunci_kiriman=key)
    assert written['id']==replay['id'] and replay['ulang']
    assert (await db.get(FinishedGoodsStock,w['source'])).jumlah_karung==95
    assert await db.scalar(select(func.sum(FinishedGoodsStock.jumlah_karung)).where(FinishedGoodsStock.warehouse_id==w['target'],FinishedGoodsStock.jasa_id==w['owners'][0]))==5
   history=(await client.get('/api/transfer-bertahap')).json()
   assert any(x['id']==written['id'] and x['items'][0]['jasa_id']==w['owners'][0] for x in history['pengiriman'])
   report.update(request_retry=True,admin_approval=True,source_operator_execution=True,owner_preserved_after_move=True,receiver_history=True)

  await page.screenshot(path=str(out/f'jasa-{role}-{width}.png'),full_page=True)
  (out/f'jasa-{role}-{width}.json').write_text(json.dumps(report,indent=2)+'\n')

@pytest.mark.parametrize('category',['barang','curah','karung'])
async def test_profil_pemilih_barang_jasa_40_sumber(pg,lokasi,category):
 w=lokasi
 async with pg() as db:
  from app.models import ByproductStock,PackagingPurchase
  model=FinishedGoodsStock if category=='barang' else ByproductStock if category=='curah' else PackagingPurchase
  src=await db.get(model,w['source'] if category=='barang' else w['broken'] if category=='curah' else w['pack'])
  if category=='karung':src.pelanggan_id=w['customers'][0]
  for index in range(39):
   if category=='barang':
    item=FinishedGoodsStock(product_sku_id=src.product_sku_id,source_type='retur',source_id=None,
       jasa_id=src.jasa_id,warehouse_id=w['wh'],jumlah_karung=10,berat_total_kg=500,waktu=src.waktu,input_by=w['user'],kemasan_mengurangi_stok=False)
   elif category=='curah':
    item=ByproductStock(jenis_produk='broken',source_type='retur',jasa_id=src.jasa_id,warehouse_id=w['wh'],berat_kg=500,tanggal=src.tanggal,waktu=src.waktu,input_by=w['user'])
   else:
    item=PackagingPurchase(kode=f'QA-PKG-{index}',packaging_material_id=src.packaging_material_id,package_size_id=src.package_size_id,
        brand_id=src.brand_id,pelanggan_id=src.pelanggan_id,warehouse_id=w['wh'],jumlah_lembar=50,tanggal=src.tanggal,waktu=src.waktu,input_by=w['user'])
   db.add(item)
  await db.commit();user=await db.get(User,w['user']);bind=db.get_bind();queries=[]
  def count(conn,cursor,statement,params,context,many):
   if statement.lstrip().upper().startswith('SELECT'):queries.append(statement)
  event.listen(bind,'before_cursor_execute',count)
  try:
   start=time.perf_counter();result=await s.katalog(db,user=user,jenis=category);elapsed=time.perf_counter()-start
  finally:event.remove(bind,'before_cursor_execute',count)
  assert len(result['items'])==20 and all(x['tersedia']!='0' for x in result['items'])
  from app.services.kepemilikan import fingerprint
  candidate_queries=len(queries);candidate_time=elapsed
  queries=[];event.listen(bind,'before_cursor_execute',count)
  try:
   start=time.perf_counter();baseline=await s.katalog.__wrapped__(db,user=user,jenis=category);baseline_time=time.perf_counter()-start
  finally:event.remove(bind,'before_cursor_execute',count)
  assert result==baseline
  assert candidate_queries<len(queries)//3
  report=dict(baseline_commit='81da5457b99fb897f121d25ca49afa71f06e3cef',candidate='local modified read scope; final commit pending',dataset='40 same-identity customer-owned source rows',category=category,
      baseline_selects=len(queries),selects=candidate_queries,baseline_seconds=round(baseline_time,4),seconds=round(candidate_time,4),
      items=len(result['items']),canonical_equal=True,response_sha256=fingerprint(result),mutation=False)
  (Path(os.environ['KARUNG_OUT'])/('catalog-profile-'+category+'.json')).write_text(json.dumps(report,indent=2)+'\n')

async def test_penulisan_memeriksa_saldo_baru_setelah_pemilih_dibaca(pg,lokasi):
 from app.models import OutgoingItem,OutgoingRecord
 from uuid import uuid4
 w=lokasi
 async with pg() as db:
  user=await db.get(User,w['user']);before=await s.katalog(db,user=user,jenis='barang')
  row=next(x for x in before['items'] if x['id']==str(w['source']));assert D(row['tersedia'])==100
  now=now_local();out=OutgoingRecord(kode='OUT-QA-AFTER-READ',tanggal=now.date(),waktu=now,input_by=user.id,
      status='selesai',warehouse_id=w['wh'])
  db.add(out);await db.flush();db.add(OutgoingItem(outgoing_record_id=out.id,item_type='finished_goods',
      product_sku_id=w['sku'],jasa_id=w['owners'][0],jumlah_karung=95,berat_kg=4750));await db.flush()
  with pytest.raises(s.Error,match='melebihi stok bebas'):
   await s.minta(db,user=user,jenis='barang',id=str(w['source']),tujuan_id=w['target'],jumlah='10',kunci_kiriman=uuid4().hex)
  await db.rollback()
  assert await db.scalar(select(func.count()).select_from(PermintaanTransferBarang))==0

from tests.pg.test_transfer_pk_multilokasi import antar_pabrik,pabrik

@pytest.mark.parametrize('role,warehouse',[('admin',None),('superadmin',None),('operator','Gudang PK Pabrik Tujuan')])
@pytest.mark.parametrize('width',[390,1280])
async def test_pk_jasa_tidak_dialihkan_pemilik_saat_membuat_perintah(pg,antar_pabrik,role,warehouse,width):
 from app.models import Pelanggan,Jasa,MillingProcess,PurchaseBatch,PermintaanPk,InternalTransfer
 from app.services import transfer
 w=antar_pabrik
 async with pg() as db:
  customer=Pelanggan(nama_pelanggan='Pelanggan Jasa QA');db.add(customer);await db.flush()
  order=Jasa(kode='JAS-PK-QA',pelanggan_id=customer.id,status='berjalan');db.add(order);await db.flush()
  process=await db.get(MillingProcess,w['proses_id']);process.jasa_id=order.id
  batch=await db.get(PurchaseBatch,process.purchase_batch_id);batch.jasa_id=order.id;batch.supplier_id=None
  await db.commit();owner=order.id
 async with browser_app(pg,peran=role,gudang=warehouse,width=width) as (page,client,_):
  await page.goto(BASE+'/transfer-bertahap');await expect(page.locator('#tp-segar')).to_have_attribute('data-status','segar')
  await page.locator('#tb-buka' if role!='operator' else '#tp-minta-konteks').click()
  await expect(page.locator('#tb-pesan')).to_contain_text('sumber tersedia')
  await page.locator('#tb-cari-form [name=jenis]').select_option('pk_giling')
  await page.locator('#tb-cari-form [name=cari]').fill(w['lot'])
  async with page.expect_response(lambda r:'/api/transfer-barang/sumber?' in r.url and 'cari=' in r.url) as call:
   await page.locator('#tb-cari-form').get_by_role('button',name='Cari sumber',exact=True).click()
  response=await call.value;payload=await response.json()
  selected=[x for x in payload['items'] if x['jenis']=='pk_giling' and x['pemilik_id']==owner]
  report=dict(role=role,type='pk_giling',owner=owner,source_visible=bool(selected),warehouse=warehouse)
  assert selected
  await page.locator('#tb-sumber article').filter(has_text=w['lot']).get_by_role('button',name='Pilih sumber ini').click()
  await page.locator('#tb-form [name=karung_pk]').fill('23');await page.locator('#tb-form [name=curah_pk]').fill('2')
  if role!='operator':
   await page.locator('#tb-form [name=pabrik]').select_option(str(w['pabrik_tujuan']))
   await page.locator('#tb-form [name=gudang]').select_option(str(w['target']))
   await page.locator('#tb-tujuan-lokasi').select_option('gudang:'+str(w['target']))
  async with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/api/transfer-barang/'+('permintaan' if role=='operator' else 'perintah'))) as save_call:
   await page.locator('#tb-simpan').click()
  saved=await save_call.value;assert saved.status==200,await saved.text();rid=(await saved.json())['id']
  async with pg() as db:
   request=await db.get(PermintaanPk,rid);assert request.jasa_id==owner and request.status==('diminta' if role=='operator' else 'disetujui') and request.berat_minta_kg==1152
   if role=='operator':assert request.berat_setuju_kg is None
   assert await transfer.saldo_pk(db,w['proses_id'])==6000 and await db.scalar(select(func.count()).select_from(InternalTransfer))==0
  report.update(status='PASS',request_id=rid,saved_http=200,owner_preserved=True)
  if role=='operator':
   from uuid import uuid4
   from app.services import pengiriman_pk as pk
   async with pg() as db:
    await pk.setujui_banyak(db,user=await db.get(User,w['admin']),items=[dict(permintaan_id=rid,berat_kg='1152',tujuan='gudang:'+str(w['target']))])
    assert await transfer.saldo_pk(db,w['proses_id'])==6000
   ready=(await client.get('/api/transfer-bertahap')).json()
   request=next(x for x in ready['permintaan'] if x['id']==rid)
   assert request['pemilik'] and not request['boleh_catat'] and request['status']=='disetujui'
   async with pg() as db:
    await pk.buat(db,user=await db.get(User,w['op1']),items=[dict(permintaan_id=rid,berat_kg='1152')],kunci=uuid4().hex,pakai_kendaraan=False)
    assert await transfer.saldo_pk(db,w['proses_id'])==4848
   history=(await client.get('/api/transfer-bertahap')).json()
   assert any(x['items'][0]['jasa_id']==owner for x in history['pengiriman'])
   report.update(admin_approval=True,source_operator_execution=True,owner_preserved_after_move=True,receiver_history=True)

  out=Path(os.environ['KARUNG_OUT']);await page.screenshot(path=str(out/f'pk-jasa-{role}-{width}.png'),full_page=True)
  (out/f'pk-jasa-{role}-{width}.json').write_text(json.dumps(report,indent=2)+'\n')

@pytest.mark.parametrize('width',[390,1280])
async def test_detail_pk_jasa_operator_g2_dapat_meminta_tanpa_alih_milik(pg,antar_pabrik,width):
 from app.models import Pelanggan,Jasa,MillingProcess,PurchaseBatch,PermintaanPk,InternalTransfer
 from app.services import transfer
 w=antar_pabrik
 async with pg() as db:
  customer=Pelanggan(nama_pelanggan='Pelanggan Detail Jasa QA');db.add(customer);await db.flush()
  order=Jasa(kode='JAS-PK-DETAIL-QA',pelanggan_id=customer.id,status='berjalan');db.add(order);await db.flush()
  process=await db.get(MillingProcess,w['proses_id']);process.jasa_id=order.id
  batch=await db.get(PurchaseBatch,process.purchase_batch_id);batch.jasa_id=order.id;batch.supplier_id=None
  await db.commit();owner=order.id
 async with browser_app(pg,peran='operator',gudang='Gudang 2',width=width) as (page,client,_):
  await page.goto(BASE+'/stok/pk/detail?gudang=g1&kode='+w['lot']+'&jasa=1')
  await page.get_by_role('link',name='Minta lot',exact=True).click()
  await expect(page.locator('#tb-form')).to_be_visible()
  await page.locator('#tb-form [name=karung_pk]').fill('23');await page.locator('#tb-form [name=curah_pk]').fill('2')
  async with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/api/transfer-barang/permintaan')) as call:
   await page.locator('#tb-simpan').click()
  response=await call.value;assert response.status==200,await response.text()
  await expect(page.locator('#tb-panel')).not_to_be_visible()
  data=(await client.get('/api/transfer-bertahap')).json()
  assert any(x['lot']==w['lot'] and x['status']=='diminta' and x['pemilik']!='Milik pabrik' for x in data['permintaan'])
  await page.screenshot(path=str(Path(os.environ['KARUNG_OUT'])/f'detail-pk-jasa-operator-{width}.png'),full_page=True)
 async with pg() as db:
  request=await db.scalar(select(PermintaanPk));assert request.jasa_id==owner and request.status=='diminta' and request.berat_minta_kg==1152
  assert request.tujuan_warehouse_id==(await db.get(User,w['op2'])).default_warehouse_id
  assert await transfer.saldo_pk(db,w['proses_id'])==6000
  assert await db.scalar(select(func.count()).select_from(InternalTransfer))==0

async def test_daftar_perintah_menggunakan_bacaan_saldo_sama_tanpa_query_ulang(pg,lokasi):
 from uuid import uuid4
 from app.services.kepemilikan import fingerprint
 w=lokasi
 async with pg() as db:
  user=await db.get(User,w['user'])
  for _ in range(20):
   await s.minta(db,user=user,jenis='barang',id=str(w['source']),tujuan_id=w['target'],jumlah='1',kunci_kiriman=uuid4().hex,commit=False,kabari=False)
  await db.commit();queries=[];bind=db.get_bind()
  def count(conn,cursor,statement,params,context,many):
   if statement.lstrip().upper().startswith('SELECT'):queries.append(statement)
  event.listen(bind,'before_cursor_execute',count)
  try:
   start=time.perf_counter();candidate=await s.tambahan(db,user=user);candidate_time=time.perf_counter()-start;candidate_count=len(queries);queries.clear()
   start=time.perf_counter();baseline=await s.tambahan.__wrapped__(db,user=user);baseline_time=time.perf_counter()-start
  finally:event.remove(bind,'before_cursor_execute',count)
  assert candidate==baseline and len(candidate['permintaan'])==20
  assert candidate_count<len(queries)//2
  (Path(os.environ['KARUNG_OUT'])/'transfer-list-profile.json').write_text(json.dumps(dict(
      baseline_selects=len(queries),selects=candidate_count,baseline_seconds=baseline_time,seconds=candidate_time,
      canonical_equal=True,response_sha256=fingerprint(candidate),fixture_requests=20),indent=2)+'\n')

async def test_pemilih_operator_jasa_tetap_dalam_perusahaan_gudang_kerja(pg,lokasi):
 from app.models import Warehouse
 from hmu_core.organisasi import Perusahaan,LokasiPabrik,PenempatanGudang
 w=lokasi
 async with pg() as db:
  company=Perusahaan(kode='QA-TRANSFER-LAIN',nama='Perusahaan fixture lain');db.add(company);await db.flush()
  site=LokasiPabrik(company_id=company.id,kode='LUAR',nama='Lokasi fixture lain');db.add(site);await db.flush()
  wh=Warehouse(nama_gudang='Gudang fixture perusahaan lain');db.add(wh);await db.flush()
  db.add(PenempatanGudang(warehouse_id=wh.id,company_id=company.id,lokasi_pabrik_id=site.id))
  source=await db.get(FinishedGoodsStock,w['source'])
  foreign=FinishedGoodsStock(product_sku_id=w['sku'],source_type='retur',jumlah_karung=10,berat_total_kg=500,
      jasa_id=w['owners'][0],warehouse_id=wh.id,waktu=source.waktu,input_by=w['user'],kemasan_mengurangi_stok=False)
  db.add(foreign);await db.commit();fid=foreign.id;foreign_wh=wh.id
 async with browser_app(pg,peran='operator',gudang='Gudang 1',width=390) as (page,client,_):
  await page.goto(BASE+'/transfer-bertahap');await page.locator('#tp-minta-konteks').click()
  await expect(page.locator('#tb-pesan')).to_contain_text('sumber tersedia')
  await expect(page.locator('#tb-cari-form [name=gudang] option[value="'+str(foreign_wh)+'"]')).to_have_count(0)
  result=(await client.get('/api/transfer-barang/sumber?jenis=barang')).json()
  assert any(x['id']==str(w['source']) for x in result['items'])
  assert not any(x['id']==str(fid) for x in result['items'])
 async with pg() as db:
  assert (await db.get(FinishedGoodsStock,fid)).jumlah_karung==10
  assert await db.scalar(select(func.count()).select_from(PermintaanTransferBarang))==0

async def test_saldo_dan_label_tiga_pemilik_tidak_tercampur_di_bacaan(pg,lokasi):
 w=lokasi
 async with pg() as db:
  user=await db.get(User,w['user']);data=await s.katalog(db,user=user,jenis='barang')
  by_owner={x['pemilik_id']:x for x in data['items']}
  assert D(by_owner[w['owners'][0]]['tersedia'])==100
  assert D(by_owner[w['owners'][2]]['tersedia'])==80
  assert D(by_owner[None]['tersedia'])==20
  assert by_owner[w['owners'][0]]['pemilik']!=by_owner[w['owners'][2]]['pemilik']
