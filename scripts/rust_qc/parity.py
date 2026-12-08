import asyncio,os,json,time,base64,hmac,hashlib,difflib
import common_qc as C
from sqlalchemy import text
from app.web import qc_rust as Q
from hmu_identitas import token
from bs4 import BeautifulSoup
async def main():
 pairs=await C.clients();before=await C.snapshot();await C.reader.mulai();assert C.reader._PROSES
 pid=C.reader._PROSES.pid;admin=pairs[0][1];report=[];captured={}
 async def capture(r):
  if r.url.path=='/api/v1/qc':captured.update(dict(r.headers))
 C.reader._KLIEN.event_hooks['request'].append(capture)
 try:
  # Native actor and effective-warehouse switch are real; no mocked ACL.
  readers=[('admin',pairs[0][1]),('operator-g1',pairs[1][1]),('superadmin',pairs[2][1])]
  extra=[]
  c=C.httpx.AsyncClient(transport=C.httpx.ASGITransport(app=C.app),base_url='http://uji',cookies={C.security.NAMA_COOKIE:C.security.buat_token(pairs[1][0]),'produksi_lihat':'operator:g2'})
  extra.append(c);readers.append(('operator-g2',c))
  readers.extend([('operator-archive',pairs[3][1]),('operator-extra',pairs[4][1])])
  async def compare(c,kind,params):
   out=[]
   for flag in ('0','1'):
    os.environ['PADIFLOW_RUST_QC']=flag;r=await C.get(c,kind,**params);out.append(r)
    if r.status_code==200:assert r.headers.get('x-padiflow-qc-reader')==('native' if flag=='0' else 'laravel-rust'),(kind,r.headers.get('x-padiflow-qc-reader'),r.text[:80])
   assert out[0].status_code==out[1].status_code
   a,b=[C.canonical(x.text) for x in out]
   if a!=b:
    (C.ROOT/'evidence/qc-parity-diff.txt').write_text(''.join(difflib.unified_diff(a.splitlines(True),b.splitlines(True)))[:30000]);raise AssertionError('Complete QC HTML mismatch: '+kind+str(params))
   return out[-1]
  for name,c in readers:
   for kind in C.KINDS:
    for params in ({},{'batas':10},{'batas':50},{'batas':100},{'batas':25},{'halaman':2},{'halaman':999999},{'cari':'not-found'},{'cari':'%_\\'},{'cari':C.tenant+'-'},{'cari':'  '+C.tenant+'-  '}):
     r=await compare(c,kind,params);doc=BeautifulSoup(r.text,'html.parser')
     report.append(dict(role=name,kind=kind,params=params,status=r.status_code,rows=len(doc.select('[data-daftar-page] [data-dl-row]'))))
     if r.status_code==200:
      other='pf_b' if C.tenant=='pf_a' else 'pf_a'
      assert other+'-' not in r.text, 'Foreign company fixture label in raw HTML'
  os.environ['PADIFLOW_RUST_QC']='1'
  for cookies in ({},{C.security.NAMA_COOKIE:'invalid'}):
   async with C.httpx.AsyncClient(transport=C.httpx.ASGITransport(app=C.app),base_url='http://uji',cookies=cookies) as c:
    for kind in C.KINDS:assert (await C.get(c,kind)).status_code in (303,401)
  other=C.fixture['tenants']['pf_b' if C.tenant=='pf_a' else 'pf_a']
  foreign=token.buat_token(C.security._kunci(),akun_id=1,versi=1,umur_detik=60,ekstra=dict(company_id=other['company'],ruang_id=other['room']))
  async with C.httpx.AsyncClient(transport=C.httpx.ASGITransport(app=C.app),base_url='http://uji',cookies={C.security.NAMA_COOKIE:foreign}) as c:
   for kind in C.KINDS:assert (await C.get(c,kind)).status_code in (303,401)
  async with C.Session() as db:await db.execute(text('UPDATE produksi_akun SET token_version=2 WHERE id=1'));await db.commit()
  assert (await C.get(admin,C.KINDS[0])).status_code in (303,401)
  async with C.Session() as db:await db.execute(text('UPDATE produksi_akun SET token_version=1 WHERE id=1'));await db.commit()
  await C.get(admin,C.KINDS[0]);headers={k:v for k,v in captured.items() if k.startswith('x-reader-')}
  proof=json.loads(base64.urlsafe_b64decode(headers['x-reader-proof']+'=='))
  def signed(p):
   enc=base64.urlsafe_b64encode(json.dumps(p,separators=(',',':')).encode()).decode().rstrip('=');sig=base64.urlsafe_b64encode(hmac.new(C.reader._KUNCI,enc.encode(),hashlib.sha256).digest()).decode().rstrip('=')
   return {**headers,'x-reader-proof':enc,'x-reader-signature':sig}
  private='/api/v1/qc'
  assert (await C.reader._KLIEN.get(private)).status_code==403
  assert (await C.reader._KLIEN.get(private,headers=signed({**proof,'exp':int(time.time())+2}))).status_code==200
  for patch in (dict(company_id=other['company']),dict(ruang_id=other['room']),dict(actor=0),dict(exp=int(time.time())-10),dict(exp=int(time.time())+100),dict(ability='write'),dict(path='/other'),dict(contract=2),dict(extra='x')):
   assert (await C.reader._KLIEN.get(private,headers=signed({**proof,**patch}))).status_code==403
  changed=json.loads(base64.urlsafe_b64decode(headers['x-reader-params']+'=='));changed['warehouses']=[999];changed['all']=False
  tampered=base64.urlsafe_b64encode(json.dumps(changed,separators=(',',':')).encode()).decode().rstrip('=')
  assert (await C.reader._KLIEN.get(private,headers={**headers,'x-reader-params':tampered})).status_code==403
  assert (await admin.get(private)).status_code==404
  # Metadata readiness is bound to the existing private process nonce.
  nonce=getattr(C.reader,'_INSTANSI',None)
  assert (await C.reader._KLIEN.get('/api/v1/qc/readiness')).status_code==403
  # Whole native fallback, never merge a partial Rust response.
  original=C.reader._KLIEN
  for status,payload in ((503,{}),(200,{}),(200,{'contract':1})):
   os.environ['PADIFLOW_RUST_QC']='0';expected=C.canonical((await C.get(admin,C.KINDS[0])).text)
   os.environ['PADIFLOW_RUST_QC']='1';C.reader._KLIEN=C.httpx.AsyncClient(transport=C.httpx.MockTransport(lambda r:C.httpx.Response(status,json=payload)),base_url='http://uji')
   try:
    r=await C.get(admin,C.KINDS[0]);assert r.headers['x-padiflow-qc-reader']=='native' and C.canonical(r.text)==expected
   finally:await C.reader._KLIEN.aclose();C.reader._KLIEN=original
  # Committed fixture changes are visible on next request; no result cache.
  async with C.Session() as db:
   count=await db.scalar(text('SELECT count(*) FROM purchase_batch_qc_samples'));await db.execute(text("UPDATE purchase_batch_qc_samples SET kadar_air_1=kadar_air_1+0.01"));await db.commit()
  for kind in ('gabah-basah','gabah-kering'):await compare(admin,kind,{})
  async with C.Session() as db:await db.execute(text("UPDATE purchase_batch_qc_samples SET kadar_air_1=kadar_air_1-0.01"));await db.commit()
  # Toggle 8 synthetic parents across the 100/20 last-page boundary while
  # reads count, clamp, select identities and fetch all rounds. A torn
  # count/list snapshot can produce an empty sixth page / native fallback.
  async with C.Session() as db:
   saved=list(await db.execute(text("SELECT id,dibatalkan_pada FROM purchase_batches WHERE kode_batch LIKE '%025' ORDER BY id")))
   assert len(saved)==8
  async def edits():
   from datetime import datetime,timezone
   for i in range(24):
    async with C.Session() as db:
     await db.execute(text("UPDATE purchase_batches SET dibatalkan_pada=:v WHERE id=ANY(:ids)"),dict(v=datetime(2026,12,1,tzinfo=timezone.utc) if i%2 else None,ids=[r[0] for r in saved]));await db.commit()
    await asyncio.sleep(.005)
  async def reads():
   for _ in range(12):
    r=await C.get(admin,'gabah-basah',halaman=999999)
    assert r.status_code==200 and r.headers['x-padiflow-qc-reader']=='laravel-rust'
    doc=BeautifulSoup(r.text,'html.parser');node=doc.select_one('[data-daftar-page]');total=int(node['data-dl-total']);page=int(node['data-dl-page'])
    assert page==max(1,(total+19)//20)
    assert len(doc.select('[data-daftar-page] [data-dl-row]'))==total-(page-1)*20
  try:await asyncio.gather(edits(),reads(),reads())
  finally:
   async with C.Session() as db:
    for id,v in saved:await db.execute(text('UPDATE purchase_batches SET dibatalkan_pada=:v WHERE id=:id'),dict(id=id,v=v))
    await db.commit()
  for route,header in (('/api/acuan','x-padiflow-acuan-reader'),('/api/actions/pelanggan-kledo','x-padiflow-pelanggan-reader'),('/api/actions/lini-produksi?jenis=penggilingan','x-padiflow-lini-reader')):
   r=await admin.get(route);assert r.status_code==200 and r.headers[header]=='laravel-rust'
  assert C.reader._PROSES.pid==pid
  async with C.Session() as db:pool=await db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-pelanggan-laravel-rust' AND datname=current_database()"));assert pool<=2
  C.reader._PROSES.kill();await C.reader._PROSES.wait()
  for kind in C.KINDS:assert (await C.get(admin,kind)).headers['x-padiflow-qc-reader']=='native'
  await C.reader.tutup();await C.reader.mulai()
  for kind in C.KINDS:assert (await C.get(admin,kind)).headers['x-padiflow-qc-reader']=='laravel-rust'
  assert before==await C.snapshot(),'Synthetic tests changed business/schema/account data'
  C.receipt(C.tenant+'-qc-parity.json',dict(cases=report,complete_html_equal=True,all_rounds=True,proof_denials=11,revocation=True,foreign_token=True,freshness=True,concurrent_reads=24,concurrency_limitations='Concurrent cancellation crosses last-page boundary; exact count-to-fetch interleaving not forced. Single repeatable-read transaction structurally verified and readiness checked by image gate.',fallback_restart=True,pool_observed=pool,business_unchanged=True))
  print(C.tenant,len(report),'QC native/Rust pairs PASS',flush=True)
 finally:
  for c in locals().get('extra',[]):await c.aclose()
  await C.close(pairs)
asyncio.run(main())
