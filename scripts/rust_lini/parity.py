import asyncio,os,json,time,base64,hmac,hashlib
import common_lini as C
from sqlalchemy import select,text
from app.models import LiniProduksi
from hmu_identitas import token
async def main():
 pairs=await C.clients();before=await C.snapshot();await C.reader.mulai();assert C.reader._PROSES
 pid=C.reader._PROSES.pid;admin=pairs[0][1];path='/api/actions/lini-produksi';report=[]
 g2=C.httpx.AsyncClient(transport=C.httpx.ASGITransport(app=C.app),base_url='http://uji',cookies={C.security.NAMA_COOKIE:C.security.buat_token(pairs[1][0]),'produksi_lihat':'operator:g2'})
 try:
  async with C.Session() as db:loc={x.id:x.warehouse_id for x in await db.scalars(select(LiniProduksi))}
  clients=[('admin',pairs[0][1],None),('operator-g1',pairs[1][1],1),('superadmin',pairs[2][1],None),('operator-g2',g2,2)]
  async def compare(c,kind):
   results=[]
   for flag in ('0','1'):
    os.environ['PADIFLOW_RUST_LINI']=flag;r=await c.get(path,params={'jenis':kind});results.append(r)
    if r.status_code==200:
     expected='laravel-rust' if flag=='1' and kind in ('pengeringan','penggilingan','penyosohan') else 'native'
     assert r.headers['x-padiflow-lini-reader']==expected,(kind,r.text)
     rows=r.json();assert all(set(x)=={'value','label'} and type(x['value']) is int for x in rows)
     assert [x['value'] for x in rows]==sorted(x['value'] for x in rows)
   assert results[0].status_code==results[1].status_code and results[0].json()==results[1].json()
   return results[-1]
  for name,c,wid in clients:
   assert (await c.get(path)).status_code==422
   for kind in ('pengeringan','penggilingan','penyosohan','fixture_kustom','fixture_nonaktif','tidak_ada',"penggilingan' OR 1=1 --"):
    r=await compare(c,kind)
    if r.status_code==200:
     assert all(loc[x['value']]!=3 for x in r.json())
     if wid:assert all(loc[x['value']]==wid for x in r.json())
    report.append(dict(role=name,kind=kind,status=r.status_code,rows=len(r.json()) if r.status_code==200 else None))
  os.environ['PADIFLOW_RUST_LINI']='1'
  for cookies in ({},{C.security.NAMA_COOKIE:'invalid'}):
   async with C.httpx.AsyncClient(transport=C.httpx.ASGITransport(app=C.app),base_url='http://uji',cookies=cookies) as c:assert (await c.get(path,params={'jenis':'penggilingan'})).status_code==401
  other=C.fixture['tenants']['pf_b' if C.tenant=='pf_a' else 'pf_a']
  for extra,age in [(dict(company_id=other['company'],ruang_id=other['room']),60),(dict(company_id=C.cfg['company'],ruang_id=C.cfg['room']),-10)]:
   cookie=token.buat_token(C.security._kunci(),akun_id=1,versi=1,umur_detik=age,ekstra=extra)
   async with C.httpx.AsyncClient(transport=C.httpx.ASGITransport(app=C.app),base_url='http://uji',cookies={C.security.NAMA_COOKIE:cookie}) as c:assert (await c.get(path,params={'jenis':'penggilingan'})).status_code==401
  async with C.Session() as db:await db.execute(text('UPDATE produksi_akun SET token_version=2 WHERE id=1'));await db.commit()
  assert (await admin.get(path,params={'jenis':'penggilingan'})).status_code==401
  async with C.Session() as db:await db.execute(text('UPDATE produksi_akun SET token_version=1 WHERE id=1'));await db.commit()
  proof=dict(company_id=C.cfg['company'],ruang_id=C.cfg['room'],actor=1,exp=int(time.time())+2,path=path+'?jenis=penggilingan',contract=1,ability='lini-produksi:baca')
  def headers(data,kind='penggilingan'):
   enc=base64.urlsafe_b64encode(json.dumps(data,separators=(',',':')).encode()).decode().rstrip('=');sig=base64.urlsafe_b64encode(hmac.new(C.reader._KUNCI,enc.encode(),hashlib.sha256).digest()).decode().rstrip('=')
   return {'x-reader-proof':enc,'x-reader-signature':sig,'x-reader-jenis':kind}
  private='/api/v1/lini-produksi'
  assert (await C.reader._KLIEN.get(private)).status_code==403
  cases=[dict(company_id=other['company']),dict(ruang_id=other['room']),dict(actor=0),dict(exp=int(time.time())-10),dict(exp=int(time.time())+100),dict(ability='write'),dict(path='/api/acuan'),dict(contract=2),dict(extra='x')]
  for patch in cases:assert (await C.reader._KLIEN.get(private,headers=headers({**proof,**patch}))).status_code==403
  assert (await C.reader._KLIEN.get(private,headers=headers({**proof,'exp':int(time.time())+2},'penyosohan'))).status_code==403
  assert (await admin.get(private)).status_code==404
  # One failed/malformed reader response falls back to the complete legacy query.
  original=C.reader._KLIEN;expected=(await admin.get(path,params={'jenis':'penggilingan'})).json()
  C.reader._KLIEN=C.httpx.AsyncClient(transport=C.httpx.MockTransport(lambda r:C.httpx.Response(200,json=[{'value':'1'}])),base_url='http://uji')
  try:
   r=await admin.get(path,params={'jenis':'penggilingan'});assert r.headers['x-padiflow-lini-reader']=='native' and r.json()==expected
  finally:await C.reader._KLIEN.aclose();C.reader._KLIEN=original
  # Same account switches warehouse without mutating its profile or leaking another location.
  async def mixed(i):
   c=clients[i%4][1];kind='penggilingan';r=await c.get(path,params={'jenis':kind});assert r.status_code==200
   if clients[i%4][2]:assert all(loc[x['value']]==clients[i%4][2] for x in r.json())
  await asyncio.gather(*(mixed(i) for i in range(8)))
  for route,header in [('/api/acuan','x-padiflow-acuan-reader'),('/api/actions/pelanggan-kledo','x-padiflow-pelanggan-reader')]:
   r=await admin.get(route);assert r.status_code==200 and r.headers[header]=='laravel-rust'
  assert C.reader._PROSES.pid==pid
  async with C.Session() as db:
   pool=await db.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-pelanggan-laravel-rust' AND datname=current_database()"));assert pool<=2
  # Master updates appear on the next GET; invalid/inactive states never become stale choices.
  async with C.Session() as db:await db.execute(text('UPDATE lini_produksi SET aktif=false WHERE id=:id'),dict(id=expected[0]['value']));await db.commit()
  r=await compare(admin,'penggilingan');assert len(r.json())==len(expected)-1
  async with C.Session() as db:await db.execute(text('UPDATE lini_produksi SET aktif=true WHERE id=:id'),dict(id=expected[0]['value']));await db.commit()
  async with C.Session() as db:await db.execute(text("UPDATE jenis_proses_produksi SET aktif=false WHERE kode='penggilingan'"));await db.commit()
  assert (await compare(admin,'penggilingan')).json()==[]
  async with C.Session() as db:await db.execute(text("UPDATE jenis_proses_produksi SET aktif=true WHERE kode='penggilingan'"));await db.commit()
  assert (await compare(admin,'penggilingan')).json()==expected
  C.reader._PROSES.kill();await C.reader._PROSES.wait()
  r=await admin.get(path,params={'jenis':'penggilingan'});assert r.headers['x-padiflow-lini-reader']=='native' and r.json()==expected
  await C.reader.tutup();await C.reader.mulai();assert (await admin.get(path,params={'jenis':'penggilingan'})).headers['x-padiflow-lini-reader']=='laravel-rust'
  assert before==await C.snapshot(),'Read tests changed schema/business/profile'
  C.receipt(C.tenant+'-lini-parity.json',dict(cases=report,scope_denials=11,pool_observed=pool,shared_child=True,revocation_expiry=True,warehouse_cookie=True,freshness=True,empty=True,fallback_restart=True,business_unchanged=True))
  print(C.tenant,'lini parity/access/freshness/fallback PASS')
 finally:await g2.aclose();await C.close(pairs)
asyncio.run(main())
