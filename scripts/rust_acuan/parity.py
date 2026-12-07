import asyncio,os,json,time,base64,hmac,hashlib
import common as C
from sqlalchemy import text,update
async def main():
 pairs=await C.clients();before=await C.snapshot();await C.reader.mulai();assert C.reader._PROSES,'Rust not ready'
 report=[];path='/api/acuan'
 try:
  for a,c in pairs:
   responses=[]
   for flag in ('0','1'):
    os.environ['PADIFLOW_RUST_ACUAN']=flag;r=await c.get(path);responses.append(r)
    expected=200;assert r.status_code==expected,(a.id,r.status_code,r.text[:100])
    if expected==200:
     assert r.headers['x-padiflow-acuan-reader']==('native' if flag=='0' else 'laravel-rust')
     assert len(r.json()['daftar'])==5
     assert len(r.json()['daftar'][1]['isi'])==1006
     assert 'RAHASIA TANPA KONTAK' in r.text
     assert 'RAHASIA NONAKTIF' not in r.text and 'RAHASIA DIHAPUS' not in r.text
     assert C.tenant+' Pemasok 000' in r.text
     assert len(r.json()['daftar'][3]['isi'])==7
     assert len(r.json()['daftar'][4]['isi'])==4
   assert responses[0].json()['daftar']==responses[1].json()['daftar']
   report.append(dict(role=a.user.role,status=responses[1].status_code))
  admin=pairs[0][1]
  for label,cookie,expected in [('anonymous',None,401),('tampered','invalid',401)]:
   async with C.httpx.AsyncClient(transport=C.httpx.ASGITransport(app=C.app),base_url='http://uji',cookies={C.security.NAMA_COOKIE:cookie} if cookie else {}) as c:assert (await c.get(path)).status_code==expected
  # Real session version revocation, restored inside the owned fixture.
  async with C.Session() as db:await db.execute(text('UPDATE produksi_akun SET token_version=2 WHERE id=1'));await db.commit()
  assert (await admin.get(path)).status_code==401
  async with C.Session() as db:await db.execute(text('UPDATE produksi_akun SET token_version=1 WHERE id=1'));await db.commit()
  assert (await admin.get(path)).headers['x-padiflow-acuan-reader']=='laravel-rust'
  # Foreign tenant token is rejected before the reader.
  other=C.fixture['tenants']['pf_b' if C.tenant=='pf_a' else 'pf_a']
  from hmu_identitas import token
  foreign=token.buat_token(C.security._kunci(),akun_id=1,versi=1,umur_detik=60,ekstra=dict(company_id=other['company'],ruang_id=other['room']))
  async with C.httpx.AsyncClient(transport=C.httpx.ASGITransport(app=C.app),base_url='http://uji',cookies={C.security.NAMA_COOKIE:foreign}) as c:assert (await c.get(path)).status_code==401
  own=await admin.get(path);assert own.status_code==200
  # Internal proof bounds and tenant claims; business endpoint is never public.
  proof=dict(company_id=C.cfg['company'],ruang_id=C.cfg['room'],actor=1,exp=int(time.time())+2,path=path,contract=1,ability='acuan:baca')
  def headers(data):
   enc=base64.urlsafe_b64encode(json.dumps(data,separators=(',',':')).encode()).decode().rstrip('=');sig=base64.urlsafe_b64encode(hmac.new(C.reader._KUNCI,enc.encode(),hashlib.sha256).digest()).decode().rstrip('=')
   return {'x-reader-proof':enc,'x-reader-signature':sig}
  assert (await C.reader._KLIEN.get('/api/v1/acuan')).status_code==403
  cases=[dict(company_id=other['company']),dict(ruang_id=other['room']),dict(actor=0),dict(exp=int(time.time())-10),dict(exp=int(time.time())+100),dict(ability='write'),dict(path='/other'),dict(contract=2),dict(extra='x')]
  for patch in cases:assert (await C.reader._KLIEN.get('/api/v1/acuan',headers=headers({**proof,**patch}))).status_code==403
  assert (await admin.get('/api/v1/acuan')).status_code==404
  # Unsupported result, dead worker and disabled mode all use the original query.
  old=C.reader._KLIEN
  C.reader._KLIEN=C.httpx.AsyncClient(transport=C.httpx.MockTransport(lambda r:C.httpx.Response(200,json={'pemasok':[]})),base_url='http://uji')
  try:assert (await admin.get(path)).headers['x-padiflow-acuan-reader']=='native'
  finally:await C.reader._KLIEN.aclose();C.reader._KLIEN=old
  C.reader._PROSES.kill();await C.reader._PROSES.wait()
  assert (await admin.get(path)).json()['daftar']==own.json()['daftar']
  assert (await admin.get(path)).headers['x-padiflow-acuan-reader']=='native'
  await C.reader.tutup();await C.reader.mulai();assert C.reader._PROSES
  assert (await admin.get(path)).headers['x-padiflow-acuan-reader']=='laravel-rust'
  # Mixed native entry points share one child/pool, never one process per path.
  async def mixed(i):
   route=path if i%2==0 else '/api/actions/pelanggan-kledo'
   r=await admin.get(route);assert r.status_code==200
   assert r.headers['x-padiflow-acuan-reader' if i%2==0 else 'x-padiflow-pelanggan-reader']=='laravel-rust'
  await asyncio.gather(*(mixed(i) for i in range(8)))
  async with C.Session() as db:
   pool=await db.scalar(C.text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-pelanggan-laravel-rust' AND datname=current_database()"));assert pool<=2
  # The old customer's capability cannot call Acuan and vice versa.
  cross={**proof,'path':'/api/actions/pelanggan-kledo','ability':'pelanggan-kledo:baca','exp':int(time.time())+2}
  assert (await C.reader._KLIEN.get('/api/v1/acuan',headers=headers(cross))).status_code==403
  assert (await C.reader._KLIEN.get('/api/v1/pelanggan-kledo',headers=headers({**proof,'exp':int(time.time())+2}))).status_code==403
  # No cross-request result cache: committed changes must appear on the next read.
  async with C.Session() as db:await db.execute(text("UPDATE pelanggan SET status='nonaktif' WHERE id=1"));await db.commit()
  r=await admin.get(path);assert r.status_code==200 and len(r.json()['daftar'][1]['isi'])==1005
  async with C.Session() as db:await db.execute(text("UPDATE pelanggan SET status='aktif' WHERE id=1"));await db.commit()
  assert (await admin.get(path)).json()['daftar']==own.json()['daftar']
  active=list(range(1,1006))+[1007]
  async with C.Session() as db:await db.execute(text("UPDATE pelanggan SET status='nonaktif' WHERE id=ANY(:ids)"),dict(ids=active));await db.commit()
  empty=await admin.get(path);assert empty.status_code==200 and empty.json()['daftar'][1]['isi']==[] and empty.headers['x-padiflow-acuan-reader']=='laravel-rust'
  async with C.Session() as db:await db.execute(text("UPDATE pelanggan SET status='aktif' WHERE id=ANY(:ids)"),dict(ids=active));await db.commit()
  # A misbound child must reject the other canonical tenant DB; never mutate
  # the immutable scope marker or disable its database trigger to manufacture drift.
  import socket,secrets
  with socket.socket() as listener:listener.bind(('127.0.0.1',0));port=listener.getsockname()[1]
  instance=secrets.token_hex(16)
  process=await asyncio.create_subprocess_exec(str(C.BINARY),'serve','--host','127.0.0.1','--port',str(port),env={**os.environ,'DATABASE_URL':other['url'],'PADIFLOW_RUST_SECRET':C.reader._KUNCI.decode(),'PADIFLOW_RUST_INSTANCE':instance,'APP_URL':'http://127.0.0.1:'+str(port),'TOKIO_WORKER_THREADS':'2','APP_ENV':'production','APP_DEBUG':'false','APP_KEY':'base64:'+base64.b64encode(hashlib.sha256(b'fixture-only').digest()).decode()})
  try:
   async with C.httpx.AsyncClient(base_url='http://127.0.0.1:'+str(port),trust_env=False,timeout=4) as private:
    for _ in range(80):
     try:
      bad=await private.get('/api/readiness',headers={'x-reader-instance':instance})
      if bad.status_code==503:break
     except C.httpx.HTTPError:pass
     assert process.returncode is None;await asyncio.sleep(.05)
    else:raise AssertionError('Wrong-database child never reached its fail-closed check')
    assert (await private.get('/api/v1/acuan',headers=headers({**proof,'exp':int(time.time())+2}))).status_code==503
  finally:
   if process.returncode is None:process.terminate()
   try:await asyncio.wait_for(process.wait(),3)
   except asyncio.TimeoutError:process.kill();await process.wait()
  assert (await admin.get(path)).headers['x-padiflow-acuan-reader']=='laravel-rust'
  assert before==await C.snapshot(),'Read tests changed business or schema'
  C.receipt(C.tenant+'-parity.json',dict(native_roles=report,internal_denials=len(cases)+1,revocation=True,fallback=True,worker_restart=True,freshness=True,all_tables_unchanged=True,customer_names=1006))
  print(C.tenant,'parity/access/fallback/freshness PASS',flush=True)
 finally:await C.close(pairs)
asyncio.run(main())
