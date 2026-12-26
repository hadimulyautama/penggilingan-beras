from copy import deepcopy
from decimal import Decimal
from datetime import datetime,timezone
import pytest
from app.web import qc_rust as Q
from app.models import PurchaseBatch

def empty():return dict(contract=1,jenis='gabah-basah',page=1,size=20,total=0,identities=[],rows=[],owners=[],direct=[],lots=[])
P=dict(jenis='gabah-basah',page=1,size=20)
def test_empty_and_strict_contract():
 assert Q.decode(empty(),P).total==0
 for patch in ({'total':True},{'size':25},{'page':2},{'contract':True},{'extra':1},{'rows':[{}]},{'identities':[{}]},{'owners':[['x','a','b']]}):
  with pytest.raises((ValueError,KeyError,TypeError)):Q.decode({**empty(),**patch},P)

def test_decimal_never_goes_through_binary_float():
 from sqlalchemy import Numeric,Integer,Boolean,DateTime,Date,String
 values={}
 for c in PurchaseBatch.__table__.columns:
  if c.nullable:values[c.name]=None
  elif isinstance(c.type,Numeric):values[c.name]='0.00'
  elif isinstance(c.type,DateTime):values[c.name]='2026-12-01T00:00:00+00:00'
  elif isinstance(c.type,Date):values[c.name]='2026-12-01'
  elif isinstance(c.type,Boolean):values[c.name]=False
  elif isinstance(c.type,Integer):values[c.name]=1
  else:values[c.name]='x'
 values['berat_total_kg']='999999999.01'
 assert Q.model(PurchaseBatch,values).berat_total_kg==Decimal('999999999.01')
 for n in (999999999.01,'NaN','Infinity'):
  with pytest.raises(ValueError):Q.model(PurchaseBatch,{**values,'berat_total_kg':n})

def test_generated_contract_matches_unchanged_location_source():
 assert Q.source_ok()
 import importlib.util
 from pathlib import Path
 path=Path(__file__).resolve().parents[1]/'scripts/rust_qc/generate_contract.py'
 spec=importlib.util.spec_from_file_location('qc_generator',path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
 import json
 assert m.build()==json.loads((path.parents[2]/'backend/src/persistence/pembaca/qc_sql.json').read_text())
 for d in m.build()['kinds'].values():
  assert '$1::boolean' in d['count'] and '$2::integer[]' in d['count']
  assert 'LIMIT $4 OFFSET $5' in d['page']
  assert 'ANY($3::integer[])' in d['rows']

@pytest.mark.asyncio
async def test_whole_reader_disabled_keeps_native(monkeypatch):
 from types import SimpleNamespace
 monkeypatch.setenv('PADIFLOW_RUST_QC','0')
 assert await Q.baca(SimpleNamespace(method="GET",state=SimpleNamespace()),'gabah-basah') is None

@pytest.mark.asyncio
@pytest.mark.parametrize('role,wid,all_scope', [('admin',None,True),('superadmin',None,True),('operator',1,False),('operator',None,False)])
async def test_scope_uses_native_predicate_without_querying_silo(role,wid,all_scope):
 from types import SimpleNamespace
 from sqlalchemy.dialects.postgresql import dialect
 calls=[]
 class DB:
  async def scalars(self,q):
   sql=str(q.compile(dialect=dialect(),compile_kwargs={'literal_binds':True}));calls.append(sql)
   assert 'FROM warehouses' in sql and 'silos' not in sql
   return [wid] if wid else []
 result=await Q.warehouse_scope(DB(),SimpleNamespace(role=role,default_warehouse_id=wid))
 assert result==(True,[]) if all_scope else result==(False,[wid] if wid else [])
 assert len(calls)==(0 if all_scope else 1)

@pytest.mark.asyncio
async def test_portal_does_not_issue_internal_qc_capability(monkeypatch):
 from types import SimpleNamespace
 from app.web.portal import scope
 monkeypatch.setattr(scope,'is_customer_read',lambda request:True)
 monkeypatch.setattr(Q,'source_ok',lambda:True)
 monkeypatch.setenv('PADIFLOW_RUST_QC','1')
 assert await Q.baca(SimpleNamespace(method='GET',state=SimpleNamespace()),'pk-luar') is None

@pytest.mark.asyncio
async def test_location_source_drift_falls_back_without_issuing_capability(monkeypatch):
 from types import SimpleNamespace
 monkeypatch.setattr(Q,'source_ok',lambda:False)
 monkeypatch.setenv('PADIFLOW_RUST_QC','1')
 assert await Q.baca(SimpleNamespace(method='GET',state=SimpleNamespace()),'pk-luar') is None

def test_mirror_policy_hides_cancelled_pk_and_milling_origins():
 import json
 from pathlib import Path
 from app.web.qc_contract import SOURCE_SHA256,MIRROR_SHA256
 d=json.loads((Path(__file__).resolve().parents[1]/'backend/src/persistence/pembaca/qc_sql.json').read_text())
 assert d['source_sha256']==SOURCE_SHA256 and d['mirror_source_sha256']==MIRROR_SHA256
 for name in ('count','page','rows'):assert 'pk_purchase_batches.dibatalkan_pada IS NULL' in d['kinds']['pk-luar'][name]
 for name in ('direct','lots'):assert 'purchase_batches.dibatalkan_pada IS NULL' in d['kinds']['pk-hasil-giling'][name]
 # Cancelled QC rice samples are history, not mirrored purchase cancellation.
 assert 'qc.dibatalkan_pada IS NULL' not in d['kinds']['beras-hasil-sosoh']['count']


def test_archive_sql_identifiers_cover_real_mapped_columns_and_reject_operators():
 import importlib.util
 from pathlib import Path
 path=Path(__file__).resolve().parents[1]/'scripts/rust_qc/sql_identifier.py'
 spec=importlib.util.spec_from_file_location('qc_identifiers',path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
 for models in Q.MODELS.values():
  for cls in models[:3]:
   if cls is not None:
    assert m.ident(cls.__tablename__)==cls.__tablename__
    for c in cls.__table__.columns:assert m.ident(c.name)==c.name
 for value in ('id; DROP TABLE users','id OR true','1id','public.users','',None):
  with pytest.raises(ValueError):m.ident(value)

def test_archive_root_count_keeps_nested_warehouse_limit():
 import importlib.util
 from pathlib import Path
 path=Path(__file__).resolve().parents[1]/'scripts/rust_qc/sql_identifier.py'
 spec=importlib.util.spec_from_file_location('qc_count_shape',path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
 statement="SELECT count(*) AS count_1 FROM (SELECT p.id FROM purchase_batches p WHERE p.warehouse_id=(SELECT id FROM warehouses LIMIT 1) GROUP BY p.id) anon_1"
 assert m.is_root_count(statement)
 assert not m.is_root_count('SELECT p.id,(SELECT count(*) FROM q) AS n FROM p LIMIT 20 OFFSET 20')
