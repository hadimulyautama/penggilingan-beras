"""Read-only list scoring and Catat picker; trusted session, unchanged Native fallback."""
import base64,hashlib,hmac,json,math,os,time
from collections import defaultdict
from datetime import datetime,timedelta,timezone
from pathlib import Path
from urllib.parse import urlencode
import httpx
from app import models as M
from app.database import SessionLocal
from app.web import pelanggan_rust as reader,qc_rust
from app.web.qc_giling_detail_rust import checked_score
from app.web.qc_pk_luar_list_contract import SOURCE,SOURCES
ROOT=Path(__file__).resolve().parents[2]
def b64(x):return base64.urlsafe_b64encode(x).decode().rstrip('=')
def source_ok():
 try:return all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h for p,h in SOURCES.items())
 except OSError:return False
def checked(d,kind):
 keys={'contract','source','read_only','isolation'}|({'rows'} if kind=='picker' else {'list','scores'})
 if not isinstance(d,dict) or set(d)!=keys or type(d['contract']) is not int or d['contract']!=1 or d['source']!=SOURCE or d['read_only'] is not True or d['isolation']!='repeatable read':raise ValueError('QC PK luar list contract')
def decode(d,p):
 checked(d,'list');old=qc_rust.decode(d['list'],dict(jenis='pk-luar',**{k:p[k] for k in ('page','size','cari','all','warehouses')}))
 groups=defaultdict(list)
 for b,q,s,a in old.hasil:groups[b.id].append((b,q,s,a))
 if not isinstance(d['scores'],list) or len(d['scores'])!=len(old.identities):raise ValueError('QC list score count')
 scores={}
 for i,v in enumerate(d['scores']):
  if not isinstance(v,dict) or set(v)!={'id','score'} or type(v['id']) is not int or v['id']!=old.identities[i].id:raise ValueError('QC list score parent')
  scores[v['id']]=checked_score(v['score'],len(groups[v['id']]))
 rows=[]
 def micros(d):return (d-datetime(1,1,1,tzinfo=timezone.utc))//timedelta(microseconds=1)
 for rank,x in enumerate(old.identities):
  values=groups[x.id];origins={('Pemilik jasa: '+old.pemilik[b.jasa_id]) if b.jasa_id in old.pemilik else ('Supplier: '+sup) for b,q,sup,a in values if b.jasa_id in old.pemilik or sup}
  plates={b.no_polisi_truk for b,q,sup,a in values if b.no_polisi_truk}
  key='|'.join(str(n).zfill(20) for n in (micros(x.stamp),10**20-1-micros(x.first_stamp),10**20-1-x.first_event,10**20-1-x.id))
  rows.append(dict(ref=x.ref,id=x.id,rank=rank,urutan=key,rounds=[None]*len(values),terakhir=max(q.waktu for b,q,sup,a in values),asal=' · '.join(sorted(origins)) or None,plat=' · '.join(sorted(plates)) or None,penilaian=scores[x.id]))
 return dict(rows=rows,total=old.total,page=old.page,size=old.size)
def decode_picker(d):
 checked(d,'picker');rows=d['rows'];out=[];ids=set();keys=[]
 if not isinstance(rows,list):raise ValueError('QC picker rows')
 from app.penggilingan.gudang1.services.bobot import Bobot
 for v in rows:
  if not isinstance(v,dict) or set(v)!={'parent','count','weight'}:raise ValueError('QC picker row')
  b=qc_rust.model(M.PkPurchaseBatch,v['parent']);n=qc_rust.number(v['count']);weight=v['weight']
  if b.id in ids or b.status_batch not in ('diterima','di_silo','ditumpuk','disosoh') or not isinstance(weight,dict) or set(weight)!={'kg','keadaan','tak_diketahui','asal'}:raise ValueError('QC picker parent')
  kg=weight['kg'];state=weight['keadaan'];unknown=weight['tak_diketahui'];origin=weight['asal']
  if kg is not None and (type(kg) not in (float,int) or not math.isfinite(kg)) or state not in ('pasti','perkiraan','tak_diketahui') or type(unknown) is not int or unknown!=(1 if kg is None else 0) or (kg is None)!=(state=='tak_diketahui') or origin not in ('','tara','tiket','nota') or state!='perkiraan' and origin!='':raise ValueError('QC picker weight')
  ids.add(b.id);keys.append((n!=0,-b.id));label=f'{b.kode_batch} · {Bobot(kg,state,unknown,origin).teks()}'+(f' · {n} putaran QC' if n else ' · belum ada QC');out.append(dict(value=b.kode_batch,label=label))
 if keys!=sorted(keys) or len({v['value'] for v in out})!=len(out):raise ValueError('QC picker order')
 return out
async def baca(request,kind,user=None):
 from app.web.portal.scope import is_customer_read
 from app.web.qc_bertahap import boleh
 from app.web.paginasi_daftar import ukuran,nomor
 from hmu_identitas.ruang_data import klaim_sesi
 if kind not in ('list','picker') or is_customer_read(request) or os.environ.get('PADIFLOW_QC_PK_LUAR_LIST_RUST','1')!='1' or not source_ok() or not reader._aktif() or reader._KLIEN is None or reader._KUNCI is None or reader._PROSES is None or reader._PROSES.returncode is not None:return None
 account=getattr(request.state,'akun',None)
 if account is None or user is not None and account.user.id!=user.id or not await boleh(account.user,'pk-luar'):return None
 claims=klaim_sesi()
 if not claims:return None
 try:
  async with SessionLocal() as db:
   if db.get_bind().dialect.name!='postgresql':return None
   all_,warehouses=await qc_rust.warehouse_scope(db,account.user)
  p=dict(page=nomor(request.query_params.get('halaman')) if kind=='list' else 1,size=ukuran(request.query_params.get('batas')) if kind=='list' else 20,cari=request.query_params.get('cari','').strip()[:120] if kind=='list' else '',all=all_,warehouses=warehouses,source=SOURCE)
  if p['page']>2**63-1:return None
  raw=b64(json.dumps(p,separators=(',',':')).encode())
  if len(raw)>16384:return None
  path='/qc-pk-luar/'+kind+'?baca='+hashlib.sha256(raw.encode()).hexdigest();proof=b64(json.dumps({**claims,'actor':account.user.id,'exp':int(time.time())+2,'path':path,'contract':1,'ability':'qc-pk-luar-'+kind+':baca'},separators=(',',':')).encode());sig=b64(hmac.new(reader._KUNCI,proof.encode(),hashlib.sha256).digest())
  response=await reader._KLIEN.get('/api/v1/qc-pk-luar-'+kind,headers={'x-reader-params':raw,'x-reader-proof':proof,'x-reader-signature':sig},follow_redirects=False)
  if response.status_code!=200 or len(response.content)>16*1024*1024:return None
  return decode_picker(response.json()) if kind=='picker' else decode(response.json(),p)
 except (httpx.HTTPError,ValueError,TypeError,KeyError,OverflowError,ArithmeticError,AttributeError):return None
async def render(request,data):
 from app.web.tampilan import render_laci
 from app.web.paginasi_daftar import metadata
 size,page,total=data['size'],data['page'],data['total'];cari=request.query_params.get('cari','').strip()[:120]
 def page_href(**changes):
  q={k:v for k,v in request.query_params.items() if k not in ('buka','nilai','posisi_qc')};q.update(batas=size,cari=cari);q.update(changes);return '/riwayat-qc/pk-luar?'+urlencode(q)
 def detail_href(ref,id):return '/riwayat-qc/pk-luar/'+ref+'?'+urlencode(dict(kembali_qc=page_href(halaman=page,posisi_qc=id)))
 response=await render_laci(request,'riwayat_qc_pk_luar.html',judul='Riwayat QC PK Luar',jenis='pk-luar',rows=data['rows'],catatan_kosong=None,DL=metadata(request),dl_label='lot',dl_size=size,dl_page=page,dl_total=total,dl_pages=max(1,(total+size-1)//size),dl_cari=cari,dl_href=page_href,qc_detail_href=detail_href,PK_LIST_REACT=os.environ.get('PADIFLOW_QC_PK_LUAR_LIST_REACT','1')=='1')
 response.headers['X-PadiFlow-QC-Reader']='laravel-rust';response.headers['X-PadiFlow-QC-PK-Luar-List']='laravel-rust';return response
