"""Complete internal dry-paddy QC read. Existing writers and stored mean are unchanged."""
import base64,hashlib,hmac,json,os,time
from pathlib import Path
import httpx
from app import models as M
from app.database import SessionLocal
from app.web import pelanggan_rust as reader,qc_rust
from app.web.qc_gabah_kering_contract import SOURCE,SOURCES
ROOT=Path(__file__).resolve().parents[2]
def b64(x):return base64.urlsafe_b64encode(x).decode().rstrip('=')
def source_ok():
 try:return all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in SOURCES.items())
 except OSError:return False
def decode(d,kode):
 keys={'contract','source','rows','owner','warehouse','closer','reason','count','reading_count','read_only','isolation'}
 if not isinstance(d,dict) or set(d)!=keys or type(d['contract']) is not int or d['contract']!=1 or d['source']!=SOURCE or d['read_only'] is not True or d['isolation']!='repeatable read':raise ValueError('QC dry contract')
 rows=d['rows']
 if not isinstance(rows,list) or not rows or type(d['count']) is not int or type(d['reading_count']) is not int or d['count']!=len(rows) or d['reading_count']!=2*len(rows):raise ValueError('QC dry counters')
 if not isinstance(d['warehouse'],str) or any(d[k] is not None and not isinstance(d[k],str) for k in ('owner','closer','reason')):raise ValueError('QC dry metadata')
 out=[];ids=set();parent=header=None
 for row in rows:
  if not isinstance(row,dict) or set(row)!={'parent','qc','sample','supplier','author'} or any(row[k] is not None and not isinstance(row[k],str) for k in ('supplier','author')):raise ValueError('QC dry row')
  a=qc_rust.model(M.PurchaseBatch,row['parent']);q=qc_rust.model(M.PurchaseBatchQc,row['qc']);sample=qc_rust.model(M.PurchaseBatchQcSample,row['sample'])
  if a.kode_batch!=kode or a.kondisi_gabah!='kering' or a.dibatalkan_pada or q.purchase_batch_id!=a.id or sample.purchase_batch_qc_id!=q.id or sample.id in ids:raise ValueError('QC dry relation')
  if parent is not None and (row['parent']!=rows[0]['parent'] or row['qc']!=rows[0]['qc']):raise ValueError('QC dry mixed parent')
  ids.add(sample.id);parent,header=a,q
  out.append(dict(waktu=sample.created_at,nomor=sample.nomor_sampel,detail=[('Kadar air',f'{sample.kadar_air_1}% dan {sample.kadar_air_2}%'),('Biji hijau',sample.biji_hijau.replace('_',' ')),('Densiti',sample.densiti),('Pencatat',row['author'] or 'Tidak tercatat')],bacaan_gabah=(sample.kadar_air_1,sample.kadar_air_2),penilaian=None))
 if out!=sorted(out,key=lambda v:(v['nomor'] is None,v['nomor'] if v['nomor'] is not None else 0,v['waktu'])):raise ValueError('QC dry order')
 # Only display formatting here. All values, relation selection and ordering
 # came from the same authorized Rust snapshot; no database calls or mean calculation.
 supplier=rows[0]['supplier'];asal=('Pemilik jasa: '+d['owner'].strip()) if d['owner'] is not None else ('Supplier: '+supplier if supplier else None)
 k=dict(ref=kode,rounds=out,penilaian=None,rata_gabah=dict(air=parent.kadar_air_awal_persen,lamur=None,n_air=d['reading_count']),terakhir=max(v['waktu'] for v in out if v['waktu']),asal=asal,plat=parent.no_polisi_truk or None)
 detail=dict(gudang=d['warehouse'],titipan=bool(parent.jasa_id),sumber=f'/barang-masuk/{parent.timbangan_transaksi_id}' if parent.timbangan_transaksi_id else None,air=parent.kadar_air_awal_persen,lamur=header.jumlah_sak_lamur,ditutup=header.ditutup_pada,penutup=d['closer'] if header.ditutup_pada else None,alasan=d['reason'] if header.ditutup_pada else None)
 return dict(k=k,qc_detail=detail)
async def baca(request,kode):
 from app.web.portal.scope import is_customer_read
 from app.web.qc_bertahap import boleh
 from hmu_identitas.ruang_data import klaim_sesi
 account=getattr(request.state,'akun',None)
 if (is_customer_read(request) or os.environ.get('PADIFLOW_QC_GABAH_KERING_DETAIL_RUST','1')!='1' or not source_ok() or account is None or not reader._aktif() or reader._KLIEN is None or reader._KUNCI is None or reader._PROSES is None or reader._PROSES.returncode is not None):return None
 claims=klaim_sesi()
 if not claims or not await boleh(account.user,'gabah-kering'):return None
 try:
  async with SessionLocal() as db:
   if db.get_bind().dialect.name!='postgresql':return None
   all_,warehouses=await qc_rust.warehouse_scope(db,account.user)
  p=dict(kode=kode,all=all_,warehouses=warehouses,source=SOURCE);raw=b64(json.dumps(p,separators=(',',':')).encode());path='/qc-gabah-kering/detail?baca='+hashlib.sha256(raw.encode()).hexdigest()
  if len(raw)>16384:return None
  cap=b64(json.dumps({**claims,'actor':account.user.id,'exp':int(time.time())+2,'path':path,'contract':1,'ability':'qc-gabah-kering-detail:baca'},separators=(',',':')).encode());sig=b64(hmac.new(reader._KUNCI,cap.encode(),hashlib.sha256).digest())
  response=await reader._KLIEN.get('/api/v1/qc-gabah-kering-detail',headers={'x-reader-params':raw,'x-reader-proof':cap,'x-reader-signature':sig},follow_redirects=False)
  if response.status_code!=200 or len(response.content)>16*1024*1024:return None
  return decode(response.json(),kode)
 except (httpx.HTTPError,KeyError,ValueError,TypeError,OverflowError,AttributeError,ArithmeticError):return None
async def render(request,data):
 from app.web.detail_qc import konteks
 from app.web.tampilan import render_laci
 response=await render_laci(request,'riwayat_qc_detail.html',judul='Riwayat QC Gabah Kering',jenis='gabah-kering',penilaian=None,**data,**konteks(request,'gabah-kering',data['k']))
 response.headers['X-PadiFlow-QC-Dry-Reader']='laravel-rust';return response
