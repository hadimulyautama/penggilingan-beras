"""Complete internal QC Giling snapshot. Formatting only; scoring belongs to Rust."""
import base64,hashlib,hmac,json,math,os,time
from pathlib import Path
import httpx
from app import models as M
from app.database import SessionLocal
from app.web import pelanggan_rust as reader,qc_rust
from app.web.qc_giling_detail_contract import SOURCE,SOURCES
ROOT=Path(__file__).resolve().parents[2]
LABELS=('Kadar air','Butir patah','Susut','Butir kuning','Gabah','Merang')
def b64(x):return base64.urlsafe_b64encode(x).decode().rstrip('=')
def source_ok():
 try:return all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in SOURCES.items())
 except OSError:return False
def checked_score(v,count):
 keys={'rows','nilai','kelas','n','total','putaran','lengkap','rumus','aturan_angka','klasifikasi','kelas_aturan'}
 if not isinstance(v,dict) or set(v)!=keys or v['putaran']!=count or type(v['putaran']) is not int or type(v['n']) is not int or not 0<=v['n']<=6 or type(v['total']) is not int or not 0<=v['total']<=600 or type(v['lengkap']) is not bool or not isinstance(v['rumus'],str):raise ValueError('QC milling score shape')
 if v['nilai'] is not None:
  if not isinstance(v['nilai'],str):raise ValueError('QC milling score wire')
  v={**v,'nilai':float(v['nilai'])}
 if v['nilai'] is not None and (type(v['nilai']) not in (int,float) or not math.isfinite(v['nilai']) or not 0<=v['nilai']<=100):raise ValueError('QC milling score number')
 if v['kelas'] not in (None,'A1','A2','B1','B2','C1','C2','D','F'):raise ValueError('QC milling score class')
 if not isinstance(v['rows'],list) or len(v['rows'])!=6 or tuple(x.get('label') for x in v['rows'] if isinstance(x,dict))!=LABELS:raise ValueError('QC milling score components')
 for a in v['rows']:
  if set(a)!={'label','hasil','skor','n','aturan','skala','kategori'} or not isinstance(a['hasil'],str) or type(a['n']) is not int or not 0<=a['n']<=count or a['skor'] is not None and (type(a['skor']) is not int or not 0<=a['skor']<=100) or any(a[k] is not None and not isinstance(a[k],str) for k in ('aturan','skala')) or a['kategori'] is not None and (type(a['kategori']) is not int or not 0<=a['kategori']<=4):raise ValueError('QC milling score row')
 rules=v['aturan_angka']
 if not isinstance(rules,dict) or set(rules)!=set(LABELS[:3]) or any(not isinstance(a,list) or any(not isinstance(x,list) or len(x)!=2 or not isinstance(x[0],str) or type(x[1]) is not int for x in a) for a in rules.values()):raise ValueError('QC milling score rules')
 if not isinstance(v['klasifikasi'],list) or len(v['klasifikasi'])!=5 or any(not isinstance(a,list) or len(a)!=4 or not all(isinstance(x,str) for x in a[:2]) or not all(type(x) is int for x in a[2:]) for a in v['klasifikasi']):raise ValueError('QC milling categories')
 if not isinstance(v['kelas_aturan'],list) or len(v['kelas_aturan'])!=8 or any(not isinstance(a,list) or len(a)!=2 or type(a[0]) is not int or not isinstance(a[1],str) for a in v['kelas_aturan']):raise ValueError('QC milling classes')
 # Keep Native guide ordering without performing or replacing business calculation.
 return {**v,'aturan_angka':{k:rules[k] for k in LABELS[:3]}}
def decode(d,kode):
 keys={'contract','source','rows','owner','warehouse','suppliers','plates','count','combined','rounds','read_only','isolation'}
 if not isinstance(d,dict) or set(d)!=keys or type(d['contract']) is not int or d['contract']!=1 or d['source']!=SOURCE or d['read_only'] is not True or d['isolation']!='repeatable read':raise ValueError('QC milling contract')
 rows=d['rows']
 if not isinstance(rows,list) or not rows or type(d['count']) is not int or d['count']!=len(rows) or not isinstance(d['rounds'],list) or len(d['rounds'])!=len(rows):raise ValueError('QC milling count')
 if not isinstance(d['warehouse'],str) or d['owner'] is not None and not isinstance(d['owner'],str) or any(not isinstance(d[k],list) or any(not isinstance(v,str) for v in d[k]) or d[k]!=sorted(set(d[k])) for k in ('suppliers','plates')):raise ValueError('QC milling metadata')
 out=[];ids=set();parent=None;order=[]
 from app.services.mutu_pk import rincian_kualitatif
 for i,row in enumerate(rows):
  if not isinstance(row,dict) or set(row)!={'parent','qc','sample','supplier','author'} or row['sample'] is not None or row['supplier'] is not None or row['author'] is not None and not isinstance(row['author'],str):raise ValueError('QC milling row')
  p=qc_rust.model(M.MillingProcess,row['parent']);q=qc_rust.model(M.MillingQcLog,row['qc'])
  if p.kode_proses!=kode or q.milling_process_id!=p.id or q.id in ids or parent is not None and row['parent']!=rows[0]['parent']:raise ValueError('QC milling relation')
  ids.add(q.id);order.append((q.waktu,q.id));parent=p
  fields=[(label,f'{value}{unit}') for label,value,unit in [('Kadar air',q.kadar_air,'%'),('Broken',q.broken_persen,'%'),('Susut',q.susut_persen,'%'),('Kondisi',q.kondisi,'')] if value is not None]
  fields.extend(rincian_kualitatif(q,termasuk_kosong=True))
  if q.catatan_lab:fields.append(('Catatan lab',q.catatan_lab))
  fields.append(('Pencatat',row['author'] or 'Tidak tercatat'))
  out.append(dict(waktu=q.waktu,nomor=i+1,detail=fields,bacaan_gabah=None,penilaian=checked_score(d['rounds'][i],1)))
 if order!=sorted(order):raise ValueError('QC milling order')
 combined=checked_score(d['combined'],len(rows))
 asal=('Pemilik jasa: '+d['owner'].strip()) if d['owner'] is not None else ' · '.join(d['suppliers']) or None
 k=dict(ref=kode,rounds=out,penilaian=combined,terakhir=max(r['waktu'] for r in out),asal=asal,plat=' · '.join(d['plates']) or None)
 detail=dict(gudang=d['warehouse'],titipan=bool(parent.jasa_id),sumber=f'/proses-aktif/giling/{kode}' if parent.status!='selesai' else f'/riwayat-giling/{parent.id}')
 return dict(k=k,qc_detail=detail)
async def baca(request,kode):
 from app.web.portal.scope import is_customer_read
 from app.web.qc_bertahap import boleh
 from hmu_identitas.ruang_data import klaim_sesi
 account=getattr(request.state,'akun',None)
 if is_customer_read(request) or os.environ.get('PADIFLOW_QC_GILING_DETAIL_RUST','1')!='1' or not source_ok() or account is None or not reader._aktif() or reader._KLIEN is None or reader._KUNCI is None or reader._PROSES is None or reader._PROSES.returncode is not None:return None
 claims=klaim_sesi()
 if not claims or not await boleh(account.user,'pk-hasil-giling'):return None
 try:
  async with SessionLocal() as db:
   if db.get_bind().dialect.name!='postgresql':return None
   all_,warehouses=await qc_rust.warehouse_scope(db,account.user)
  p=dict(kode=kode,all=all_,warehouses=warehouses,source=SOURCE);raw=b64(json.dumps(p,separators=(',',':')).encode())
  if len(raw)>16384:return None
  path='/qc-giling/detail?baca='+hashlib.sha256(raw.encode()).hexdigest()
  cap=b64(json.dumps({**claims,'actor':account.user.id,'exp':int(time.time())+2,'path':path,'contract':1,'ability':'qc-giling-detail:baca'},separators=(',',':')).encode());sig=b64(hmac.new(reader._KUNCI,cap.encode(),hashlib.sha256).digest())
  response=await reader._KLIEN.get('/api/v1/qc-giling-detail',headers={'x-reader-params':raw,'x-reader-proof':cap,'x-reader-signature':sig},follow_redirects=False)
  if response.status_code!=200 or len(response.content)>16*1024*1024:return None
  return decode(response.json(),kode)
 except (httpx.HTTPError,KeyError,ValueError,TypeError,OverflowError,AttributeError,ArithmeticError):return None
async def render(request,data):
 from app.web.detail_qc import konteks
 from app.web.tampilan import render_laci
 response=await render_laci(request,'riwayat_qc_detail.html',judul='Riwayat QC PK Hasil Giling',jenis='pk-hasil-giling',penilaian=data['k']['penilaian'],**data,**konteks(request,'pk-hasil-giling',data['k']))
 response.headers['X-PadiFlow-QC-Giling-Reader']='laravel-rust';return response
