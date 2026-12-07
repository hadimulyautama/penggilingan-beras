"""Canonical preview and raw units on disposable synthetic stock."""
from decimal import Decimal as D
from uuid import uuid4
import os,json
from pathlib import Path
import pytest
from sqlalchemy import select,func
from playwright.async_api import expect
from app.models import User,FinishedGoodsStock,TransferBarang,TransferBarangItem,PermintaanPk
from app.services import transfer_barang as s,perintah_transfer
from tests.pg.test_transfer_barang import lokasi,world
from tests.pg.test_transfer_pk_multilokasi import antar_pabrik,pabrik
from tests.pg.test_transfer_pk_halaman import browser_app,BASE
from tests.pg.test_riwayat_giling import _klien
from tests.pg.formulir import cap_formulir
pytestmark=pytest.mark.asyncio

async def small(pg,w):
 async with pg() as db:
  r=await db.get(FinishedGoodsStock,w['source']);r.jumlah_karung=3;r.berat_total_kg=D('149.98');await db.commit()
  await perintah_transfer.buat(db,user=await db.get(User,w['user']),jenis='barang',sumber_id=str(r.id),jumlah='1',asal_id=w['wh'],tujuan_id=w['target'],kunci=uuid4().hex)

async def test_canonical_preview_matches_native_transfer_with_reservation(pg,lokasi):
 w=lokasi;await small(pg,w)
 async with await _klien(pg,peran='admin',gudang=None) as c:
  response=await c.post('/api/transfer-barang/pratinjau',json=dict(jenis='barang',sumber_id=str(w['source']),jumlah='1'),headers={'X-CSRF-Token':cap_formulir(c)})
  assert response.status_code==200,response.text;result=response.json();assert D(result['berat_kg'])==D('49.99') and D(result['tersedia'])==2
 async with pg() as db:
  assert await db.scalar(select(func.count()).select_from(TransferBarang))==0
  src=await db.get(FinishedGoodsStock,w['source']);assert src.jumlah_karung==3 and src.berat_total_kg==D('149.98')
  req=await perintah_transfer.buat(db,user=await db.get(User,w['user']),jenis='barang',sumber_id=str(src.id),jumlah='1',asal_id=w['wh'],tujuan_id=w['target'],kunci=uuid4().hex)
  await s.buat(db,user=await db.get(User,w['operator']),items=[dict(permintaan_id=-req['id'],berat_kg='1')],kunci_kiriman=uuid4().hex)
 async with pg() as db:
  item=await db.scalar(select(TransferBarangItem));assert item.berat_kg==D(result['berat_kg'])
  src=await db.get(FinishedGoodsStock,w['source']);assert src.jumlah_karung==2 and src.berat_total_kg==D('99.99')
  out=Path(os.environ['KARUNG_OUT']);out.mkdir(exist_ok=True);(out/'preview-native.json').write_text(json.dumps(dict(status='PASS',preview=result,execution_kg=str(item.berat_kg)),indent=2)+'\n')

@pytest.mark.parametrize('width',[390,1280])
async def test_browser_uses_server_weight(pg,lokasi,width):
 w=lokasi;await small(pg,w)
 async with browser_app(pg,peran='admin',gudang=None,width=width) as (page,c,_):
  await page.goto(BASE+f"/stok/sumber/barang/{w['source']}")
  await page.get_by_role('link',name='Perintah transfer',exact=True).click();await expect(page.locator('#tb-form')).to_be_visible()
  await page.locator('#tb-form [name=jumlah]').fill('1');await expect(page.locator('#tb-bobot')).to_have_text('Bobot mengikuti sumber: 49,99 kg.')
  await expect(page.locator('#tb-simpan')).to_be_enabled();assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
  await page.screenshot(path=str(Path(os.environ['KARUNG_OUT'])/f'canonical-preview-{width}.png'),full_page=True)
 async with pg() as db:assert await db.scalar(select(func.count()).select_from(TransferBarang))==0

async def test_pk_raw_units_and_retry(pg,antar_pabrik):
 w=antar_pabrik
 async with await _klien(pg,peran='admin',gudang=None) as c:
  body=dict(jenis='pk_giling',sumber_id=str(w['proses_id'])+'~0',cara='karung',jumlah_karung=23,berat_curah_kg='2');headers={'X-CSRF-Token':cap_formulir(c)}
  response=await c.post('/api/transfer-barang/pratinjau',json=body,headers=headers)
  assert response.status_code==200,response.text;assert D(response.json()['berat_kg'])==1152
  async with pg() as db:
   from app.services.cakupan_fasilitas import lokasi as location
   from app.models import MillingProcess
   origin=await db.scalar(select(location(MillingProcess)).where(MillingProcess.id==w['proses_id']))
  body.update(asal_id=origin,tujuan_id=w['target'],tujuan='gudang:'+str(w['target']),kunci=uuid4().hex)
  first=await c.post('/api/transfer-barang/perintah',json=body,headers=headers);again=await c.post('/api/transfer-barang/perintah',json=body,headers=headers)
  assert first.status_code==again.status_code==200,(first.text,again.text);assert again.json()['ulang'] and first.json()['id']==again.json()['id']
 async with pg() as db:
  req=await db.scalar(select(PermintaanPk));assert req.berat_setuju_kg==1152 and req.status=='disetujui'
