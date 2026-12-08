"""Daftar QC internal: satu DTO baca, tanpa penilaian/writer/cache hasil baru."""
from __future__ import annotations
import base64,hashlib,hmac,json,os,time
from datetime import date,datetime,timezone
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID
import httpx
from sqlalchemy import select,true,Numeric,Integer,Boolean,DateTime,Date,String,Uuid
from sqlalchemy.sql import visitors
from app import models as M
from app.database import SessionLocal
from app.web import pelanggan_rust as reader
from app.web.qc_contract import LOCATION_SHA256,MIRROR_SHA256,SOURCE_SHA256
from app.models import cermin
from app.services import cakupan_fasilitas as scope

MODELS={
 'gabah-basah':(M.PurchaseBatch,M.PurchaseBatchQc,M.PurchaseBatchQcSample,'purchase_batch_id'),
 'gabah-kering':(M.PurchaseBatch,M.PurchaseBatchQc,M.PurchaseBatchQcSample,'purchase_batch_id'),
 'pk-luar':(M.PkPurchaseBatch,M.PkPurchaseQcLog,None,'pk_purchase_batch_id'),
 'pk-hasil-giling':(M.MillingProcess,M.MillingQcLog,None,'milling_process_id'),
 'beras-hasil-sosoh':(M.PolishingProcess,M.SampelQcSosoh,None,'polishing_process_id'),
}
@lru_cache(maxsize=1)
def source_ok():
 try:return (hashlib.sha256(Path(scope.__file__).read_bytes()).hexdigest()==LOCATION_SHA256
             and hashlib.sha256(Path(cermin.__file__).read_bytes()).hexdigest()==MIRROR_SHA256)
 except OSError:return False
def number(v,minimum=0):
 if type(v) is not int or not minimum<=v<=2**63-1:raise ValueError('Angka QC berbeda')
 return v
def stamp(v):
 if not isinstance(v,str):raise ValueError('Waktu QC berbeda')
 d=datetime.fromisoformat(v)
 if d.tzinfo is None:raise ValueError('Waktu QC tanpa zona')
 return d.astimezone(timezone.utc)
def model(cls,data):
 if not isinstance(data,dict) or set(data)!={c.name for c in cls.__table__.columns}:raise ValueError('Kolom QC berbeda')
 result={}
 for c in cls.__table__.columns:
  v=data[c.name];t=c.type
  if v is None and not c.nullable:raise ValueError('Kolom QC wajib kosong')
  if v is not None:
   if isinstance(t,Numeric):
    if not isinstance(v,str):raise ValueError('Desimal QC harus teks')
    v=Decimal(v)
    if not v.is_finite():raise ValueError('Desimal QC tidak hingga')
    if not t.asdecimal:v=float(v)
   elif isinstance(t,DateTime):
    v=datetime.fromisoformat(v)
    if t.timezone and v.tzinfo is None:raise ValueError('Waktu model QC tanpa zona')
    if t.timezone and v.tzinfo is not None:v=v.astimezone(timezone.utc)
   elif isinstance(t,Date):v=date.fromisoformat(v)
   elif isinstance(t,Boolean):
    if type(v) is not bool:raise ValueError('Penanda QC berbeda')
   elif isinstance(t,Integer):number(v,-2**63)
   elif isinstance(t,Uuid):v=UUID(v)
   elif isinstance(t,String) and not isinstance(v,str):raise ValueError('Teks QC berbeda')
  result[c.name]=v
 return cls(**result)
def decode(data,p):
 keys={'contract','jenis','page','size','total','identities','rows','owners','direct','lots'}
 if not isinstance(data,dict) or set(data)!=keys or type(data['contract']) is not int or data['contract']!=1:raise ValueError('Kontrak QC berbeda')
 if data['jenis']!=p['jenis'] or type(data['size']) is not int or data['size']!=p['size']:raise ValueError('Ukuran QC berbeda')
 total=number(data['total']);pages=max(1,(total+p['size']-1)//p['size']);page=number(data['page'],1)
 if page!=min(p['page'],pages):raise ValueError('Halaman QC berbeda')
 ids=[]
 if not isinstance(data['identities'],list) or len(data['identities'])!=min(p['size'],max(0,total-(page-1)*p['size'])):raise ValueError('Jumlah induk QC berbeda')
 for raw in data['identities']:
  if not isinstance(raw,dict) or set(raw)!={'id','ref','stamp','event_id','first_stamp','first_event'}:raise ValueError('Identitas QC berbeda')
  row=SimpleNamespace(**raw);number(row.id,1);number(row.event_id,1)
  if not isinstance(row.ref,str):raise ValueError('Referensi QC berbeda')
  row.stamp=stamp(row.stamp)
  if p['jenis'].startswith('pk-'):row.first_stamp=stamp(row.first_stamp);number(row.first_event,1)
  elif row.first_stamp is not None or row.first_event is not None:raise ValueError('Urutan QC berbeda')
  ids.append(row)
 if len({r.id for r in ids})!=len(ids) or len({r.ref for r in ids})!=len(ids):raise ValueError('Induk QC berulang')
 def micros(d):return (d-datetime(1,1,1,tzinfo=timezone.utc))//__import__('datetime').timedelta(microseconds=1)
 key=(lambda r:(-micros(r.stamp),r.first_stamp,r.first_event,r.id)) if p['jenis'].startswith('pk-') else (lambda r:(-micros(r.stamp),-r.id)) if p['jenis']=='beras-hasil-sosoh' else (lambda r:(-micros(r.stamp),-r.event_id,-r.id))
 if ids!=sorted(ids,key=key):raise ValueError('Urutan induk QC berbeda')
 selected={r.id:r.ref for r in ids};hasil=[];seen=set();parent,qc,sample,fk=MODELS[p['jenis']]
 if not isinstance(data['rows'],list):raise ValueError('Putaran QC berbeda')
 if p['jenis']=='beras-hasil-sosoh':
  grouped={}
  for row in data['rows']:
   if set(row)!={'id','ref','status','n','waiting','stamp'} or row['id'] not in selected or row['ref']!=selected[row['id']] or row['id'] in grouped or not isinstance(row['status'],str):raise ValueError('Ringkasan beras berbeda')
   number(row['n'],1);number(row['waiting'])
   if row['waiting']>row['n']:raise ValueError('Jumlah menunggu berbeda')
   grouped[row['id']]=(row['id'],row['ref'],row['status'],row['n'],row['waiting'],stamp(row['stamp']))
  if set(grouped)!=set(selected):raise ValueError('Ringkasan beras tidak lengkap')
  hasil=[grouped[r.id] for r in ids]
 else:
  parents=set()
  for raw in data['rows']:
   if not isinstance(raw,dict) or set(raw)!={'parent','qc','sample','supplier','author'}:raise ValueError('Baris QC berbeda')
   a,b=model(parent,raw['parent']),model(qc,raw['qc'])
   if a.id not in selected or getattr(b,fk)!=a.id or getattr(a,'kode_batch',getattr(a,'kode_proses',None))!=selected[a.id]:raise ValueError('Asal putaran berbeda')
   for key_name in ('supplier','author'):
    if raw[key_name] is not None and not isinstance(raw[key_name],str):raise ValueError('Nama QC berbeda')
   if sample:
    s=model(sample,raw['sample'])
    if s.purchase_batch_qc_id!=b.id:raise ValueError('Header sampel berbeda')
    event=s.id;hasil.append((a,b,s,raw['supplier'],raw['author']))
   else:
    if raw['sample'] is not None:raise ValueError('Sampel tambahan')
    event=b.id;hasil.append((a,b,raw['supplier'],raw['author']) if p['jenis']=='pk-luar' else (a,b,raw['author']))
   if event in seen:raise ValueError('Putaran berulang')
   seen.add(event);parents.add(a.id)
  if parents!=set(selected):raise ValueError('Putaran QC tidak lengkap')
 owner_ids={getattr(row[0],'jasa_id',None) for row in hasil} if p['jenis']!='beras-hasil-sosoh' else set()
 owners={}
 if not isinstance(data['owners'],list):raise ValueError('Pemilik berbeda')
 for row in data['owners']:
  if not isinstance(row,list) or len(row)!=3 or type(row[0]) is not int or not all(isinstance(v,str) for v in row[1:]) or row[0] in owners or row[0] not in owner_ids:raise ValueError('Pemilik QC berbeda')
  owners[row[0]]=f'{row[1]} {row[2]}'.strip()
 def sources(rows):
  if not isinstance(rows,list):raise ValueError('Sumber QC berbeda')
  for row in rows:
   if not isinstance(row,list) or len(row)!=3 or type(row[0]) is not int or row[0] not in selected or any(v is not None and not isinstance(v,str) for v in row[1:]):raise ValueError('Sumber QC berbeda')
  return [tuple(row) for row in rows]
 direct,lots=sources(data['direct']),sources(data['lots'])
 if p['jenis']!='pk-hasil-giling' and (direct or lots):raise ValueError('Sumber tambahan')
 return SimpleNamespace(identities=ids,hasil=hasil,pemilik=owners,sumber_langsung=direct,sumber_lot=lots,total=total,page=page,size=p['size'])

async def warehouse_scope(db,user):
 clause=scope.batas(user,M.Silo)
 if clause.compare(true()):return True,[]
 column=M.Silo.__table__.c.warehouse_id
 def replace(node):
  if hasattr(node,'shares_lineage') and node.shares_lineage(column):return M.Warehouse.id
 predicate=visitors.replacement_traverse(clause,{},replace)
 if any(hasattr(n,'shares_lineage') and n.shares_lineage(column) for n in visitors.iterate(predicate)):raise ValueError('Cakupan gudang tidak tersubstitusi')
 ids=list(await db.scalars(select(M.Warehouse.id).where(predicate).order_by(M.Warehouse.id)))
 if len(ids)>1024:raise ValueError('Cakupan gudang terlalu besar')
 return False,ids

async def baca(request,jenis):
 from app.web.portal.scope import is_customer_read
 if (jenis not in MODELS or is_customer_read(request) or os.environ.get('PADIFLOW_RUST_QC','1')!='1' or not source_ok()
     or not reader._aktif() or reader._KLIEN is None or reader._KUNCI is None or reader._PROSES is None or reader._PROSES.returncode is not None):return None
 from app.web.paginasi_daftar import ukuran,nomor
 from app.web.qc_bertahap import boleh
 from hmu_identitas.ruang_data import klaim_sesi
 akun=getattr(request.state,'akun',None)
 if akun is None or not await boleh(akun.user,jenis):return None
 claims=klaim_sesi()
 if not claims:return None
 page=nomor(request.query_params.get('halaman'))
 if page>2**63-1:return None
 try:
  async with SessionLocal() as db:
   if db.get_bind().dialect.name!='postgresql':return None
   all_,warehouses=await warehouse_scope(db,akun.user)
  p=dict(jenis=jenis,page=page,size=ukuran(request.query_params.get('batas')),cari=request.query_params.get('cari','').strip()[:120],all=all_,warehouses=warehouses,source=SOURCE_SHA256)
  encoded=base64.urlsafe_b64encode(json.dumps(p,separators=(',',':')).encode()).decode().rstrip('=')
  if len(encoded)>16384:return None
  path='/riwayat-qc/'+jenis+'?baca='+hashlib.sha256(encoded.encode()).hexdigest()
  proof={**claims,'actor':akun.user.id,'exp':int(time.time())+2,'path':path,'contract':1,'ability':'qc-daftar:baca'}
  cap=base64.urlsafe_b64encode(json.dumps(proof,separators=(',',':')).encode()).decode().rstrip('=')
  sig=base64.urlsafe_b64encode(hmac.new(reader._KUNCI,cap.encode(),hashlib.sha256).digest()).decode().rstrip('=')
  response=await reader._KLIEN.get('/api/v1/qc',headers={'x-reader-proof':cap,'x-reader-signature':sig,'x-reader-params':encoded})
  if response.status_code!=200 or len(response.content)>16*1024*1024:return None
  return decode(response.json(),p)
 except (httpx.HTTPError,ValueError,TypeError,KeyError,OverflowError,AttributeError,ArithmeticError):return None

def tandai(response,data,*,enabled=True):
 if enabled:response.headers['X-PadiFlow-QC-Reader']='laravel-rust' if data is not None else 'native'
 return response
