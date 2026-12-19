"""Complete internal QC PK luar snapshot. Formatting only; scoring belongs to Rust."""
import base64,hashlib,hmac,json,math,os,time
from pathlib import Path
import httpx
from app import models as M
from app.database import SessionLocal
from app.web import pelanggan_rust as reader,qc_rust
from app.web.qc_pk_luar_detail_contract import SOURCE,SOURCES
ROOT=Path(__file__).resolve().parents[2]
LABELS=('Kadar air','Butir patah','Susut','Butir kuning','Gabah','Merang')
def b64(x):return base64.urlsafe_b64encode(x).decode().rstrip('=')
def source_ok():
 try:return all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in SOURCES.items())
 except OSError:return False
from app.web.qc_giling_detail_rust import checked_score
def decode(d,kode):
 keys={'contract','source','rows','owner','warehouse','suppliers','plates','count','combined','rounds','read_only','isolation'}
 if not isinstance(d,dict) or set(d)!=keys or type(d['contract']) is not int or d['contract']!=1 or d['source']!=SOURCE or d['read_only'] is not True or d['isolation']!='repeatable read':raise ValueError('QC PK luar contract')
 rows=d['rows']
 if not isinstance(rows,list) or not rows or type(d['count']) is not int or d['count']!=len(rows) or not isinstance(d['rounds'],list) or len(d['rounds'])!=len(rows):raise ValueError('QC PK luar count')
 if not isinstance(d['warehouse'],str) or d['owner'] is not None and not isinstance(d['owner'],str) or any(not isinstance(d[k],list) or any(not isinstance(v,str) for v in d[k]) or d[k]!=sorted(set(d[k])) for k in ('suppliers','plates')):raise ValueError('QC PK luar metadata')
 out=[];ids=set();parent=None;order=[]
 from app.services.mutu_pk import rincian_kualitatif
 for i,row in enumerate(rows):
  if not isinstance(row,dict) or set(row)!={'parent','qc','sample','supplier','author'} or row['sample'] is not None or row['supplier'] is not None and not isinstance(row['supplier'],str) or row['author'] is not None and not isinstance(row['author'],str):raise ValueError('QC PK luar row')
  p=qc_rust.model(M.PkPurchaseBatch,row['parent']);q=qc_rust.model(M.PkPurchaseQcLog,row['qc'])
  if p.kode_batch!=kode or q.pk_purchase_batch_id!=p.id or q.id in ids or parent is not None and row['parent']!=rows[0]['parent']:raise ValueError('QC PK luar relation')
  ids.add(q.id);order.append((q.waktu,q.id));parent=p
  fields=[(label,f'{value}{unit}') for label,value,unit in [('Kadar air',q.kadar_air,'%'),('Broken',q.broken_persen,'%'),('Penyusutan',q.susut_persen,'%'),('Catatan lab',q.catatan_lab,'')] if value is not None and value!='']
  fields.extend(rincian_kualitatif(q,termasuk_kosong=True))
  fields.append(('Pencatat',row['author'] or 'Tidak tercatat'))
  if q.asal_lama:fields.append(('Asal catatan','Hasil QC lama yang masih tersimpan'))
  out.append(dict(waktu=q.waktu,nomor=i+1,detail=fields,bacaan_gabah=None,penilaian=checked_score(d['rounds'][i],1)))
 if order!=sorted(order):raise ValueError('QC PK luar order')
 combined=checked_score(d['combined'],len(rows))
 asal=('Pemilik jasa: '+d['owner'].strip()) if d['owner'] is not None else ' · '.join(d['suppliers']) or None
 k=dict(ref=kode,rounds=out,penilaian=combined,terakhir=max(r['waktu'] for r in out),asal=asal,plat=' · '.join(d['plates']) or None)
 expected_suppliers=sorted({f"Supplier: {row['supplier']}" for row in rows if row['supplier']})
 expected_plates=sorted({parent.no_polisi_truk} if parent.no_polisi_truk else set())
 if d['suppliers']!=expected_suppliers or d['plates']!=expected_plates or d['owner'] is not None and parent.jasa_id is None:raise ValueError('QC PK luar origin relation')
 detail=dict(gudang=d['warehouse'],titipan=bool(parent.jasa_id),sumber=f'/barang-masuk/{parent.timbangan_transaksi_id}' if parent.timbangan_transaksi_id else None)
 return dict(k=k,qc_detail=detail)
async def baca(request,kode):
 from app.web.portal.scope import is_customer_read
 from app.web.qc_bertahap import boleh
 from hmu_identitas.ruang_data import klaim_sesi
 account=getattr(request.state,'akun',None)
 if is_customer_read(request) or os.environ.get('PADIFLOW_QC_PK_LUAR_DETAIL_RUST','1')!='1' or not source_ok() or account is None or not reader._aktif() or reader._KLIEN is None or reader._KUNCI is None or reader._PROSES is None or reader._PROSES.returncode is not None:return None
 claims=klaim_sesi()
 if not claims or not await boleh(account.user,'pk-luar'):return None
 try:
  async with SessionLocal() as db:
   if db.get_bind().dialect.name!='postgresql':return None
   all_,warehouses=await qc_rust.warehouse_scope(db,account.user)
  p=dict(kode=kode,all=all_,warehouses=warehouses,source=SOURCE);raw=b64(json.dumps(p,separators=(',',':')).encode())
  if len(raw)>16384:return None
  path='/qc-pk-luar/detail?baca='+hashlib.sha256(raw.encode()).hexdigest()
  cap=b64(json.dumps({**claims,'actor':account.user.id,'exp':int(time.time())+2,'path':path,'contract':1,'ability':'qc-pk-luar-detail:baca'},separators=(',',':')).encode());sig=b64(hmac.new(reader._KUNCI,cap.encode(),hashlib.sha256).digest())
  response=await reader._KLIEN.get('/api/v1/qc-pk-luar-detail',headers={'x-reader-params':raw,'x-reader-proof':cap,'x-reader-signature':sig},follow_redirects=False)
  if response.status_code!=200 or len(response.content)>16*1024*1024:return None
  return decode(response.json(),kode)
 except (httpx.HTTPError,KeyError,ValueError,TypeError,OverflowError,AttributeError,ArithmeticError):return None
async def render(request,data):
 from app.web.detail_qc import konteks
 from app.web.tampilan import render_laci
 response=await render_laci(request,'riwayat_qc_detail.html',judul='Riwayat QC PK Luar',jenis='pk-luar',penilaian=data['k']['penilaian'],**data,**konteks(request,'pk-luar',data['k']))
 response.headers['X-PadiFlow-QC-PK-Luar-Reader']='laravel-rust';return response
