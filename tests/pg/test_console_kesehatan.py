"""Endpoint health Console tidak menulis tabel bisnis atau metadata."""
import pytest
from unittest.mock import AsyncMock
from sqlalchemy import select
from hmu_core import ProdukAplikasiPerusahaan as CP
from app.services import console_kesehatan as svc
from tests.pg.test_console_monitoring import orang
from tests.pg.test_koreksi_bahan_berjalan import running,dunia
from tests.pg.test_pengaturan_organisasi import fakta
from tests.pg.test_console_akses import sesi
from tests.pg.test_riwayat_giling import _klien
from hmu_identitas import peran as P
pytestmark=[pytest.mark.asyncio,pytest.mark.fondasi_multi]

async def test_scope_metadata_tetap_readonly_dan_nonaktif_tidak_meminjam_layanan(pg,orang,monkeypatch):
 x=orang
 async with pg() as db:
  for k in ('padiflow','teraflow'):
   row=await db.get(CP,(x['cid'],k))
   if row:row.aktif=k=='padiflow'
   else:db.add(CP(company_id=x['cid'],produk=k,aktif=k=='padiflow',warisan=False))
  await db.commit()
 before=await fakta(pg)
 async with pg() as db:
  from sqlalchemy import text
  await db.execute(text('SET TRANSACTION READ ONLY'))
  local=await svc.rencana(db,x['cid']);foreign=await svc.rencana(db,x['asing'])
 assert [s['aktif'] for s in local['layanan']]==[True,False]
 assert not foreign['cakupan']['tersedia']
 assert await fakta(pg)==before

async def test_endpoint_memerlukan_console_dan_tidak_menulis(pg,monkeypatch):
 from app.config import settings
 monkeypatch.setattr(settings,'console_website_url','https://website.uji')
 fn=AsyncMock(return_value=dict(cakupan=dict(company_id=1,tersedia=True),produk='',layanan=[]))
 monkeypatch.setattr(svc,'rencana',AsyncMock(return_value={}))
 monkeypatch.setattr(svc,'periksa',fn)
 async with await _klien(pg,peran=P.SUPERADMIN) as c:
  assert (await c.get('/internal/console/kesehatan')).status_code==401
  h=await sesi(c);before=await fakta(pg)
  r=await c.get('/internal/console/kesehatan',headers=h);assert r.status_code==200
  assert await fakta(pg)==before
 fn.assert_awaited_once()
