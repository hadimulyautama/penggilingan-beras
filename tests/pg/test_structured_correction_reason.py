"""Normal correction rejection carries stable domain context, not UI parsing."""
import pytest
from sqlalchemy import select
from app.models import FinishedGoodsStock,PolishingOutputLog
from app.services.seed import seed_master
from tests.pg.test_sosoh_hasil_ponsel import mixed,dunia
from tests.pg.test_masukkan_beras_silo import _kemas_grade
from tests.pg.test_riwayat_giling import _klien
from tests.pg.formulir import cap_formulir
pytestmark=pytest.mark.asyncio

async def snapshot(pg):
 async with pg() as db:
  return ([(r.id,r.jumlah_karung,str(r.berat_total_kg)) for r in (await db.scalars(select(FinishedGoodsStock).order_by(FinishedGoodsStock.id))).all()],
          [(r.id,str(r.berat_kg)) for r in (await db.scalars(select(PolishingOutputLog).order_by(PolishingOutputLog.id))).all()])

async def test_linked_output_rejection_keeps_stock_and_returns_structured_reason(pg,mixed,dunia):
 await seed_master();await _kemas_grade(pg,dict(user=dunia[0],kode_pol=mixed),grade='medium',jumlah_karung=2,ukuran=25)
 before=await snapshot(pg)
 async with await _klien(pg,peran='admin',gudang='Gudang karung') as c:
  route='/api/actions/koreksi-bahan/sosoh/'+mixed;ctx=await c.get(route);assert ctx.status_code==200,ctx.text
  body=dict(dasar=ctx.json()['dasar'],hasil={'medium':900},alasan='Jumlah hasil awal salah dicatat pada fixture',kunci='structured-reason-case-001')
  for stage in ('pratinjau','periksa'):
   r=await c.post(route+'/'+stage,json=body,headers={'X-CSRF-Token':cap_formulir(c)})
   assert r.status_code==409,r.text;data=r.json()
   assert data['reason_code']=='output_has_downstream_records' and data['context']['output_kind']=='medium'
   assert data['context']['requires_role']=='admin' and data['context']['next_action']=='review_linked_records'
   assert any(r['kind']=='packaged_stock' for r in data['context']['records'])
 assert await snapshot(pg)==before
