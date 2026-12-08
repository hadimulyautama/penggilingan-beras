import asyncio,json,socket,os,hashlib,time
import common_lini as C
import uvicorn
from starlette.requests import Request
from starlette.responses import Response
async def main():
 pairs=await C.clients();before=await C.snapshot();await C.reader.mulai();assert C.reader._PROSES
 mask=None;auth_original=None;login=None
 if os.environ.get('UJI_LINI_LOGIN_UI')=='1':
  from hmu_identitas.sandi import hash_sandi
  from sqlalchemy import update
  password='Fixture-'+__import__('secrets').token_urlsafe(24)
  async with C.Session() as db:
   account=await db.get(C.ProduksiAkun,2)
   auth_original={col.key:getattr(account,col.key) for col in C.ProduksiAkun.__table__.columns}
   await db.execute(update(C.ProduksiAkun).where(C.ProduksiAkun.id==2).values(password_hash=hash_sandi(password),harus_ganti_sandi=False));await db.commit()
  login=dict(username=account.username,password=password)
 if os.environ.get('UJI_LINI_SINGLE')=='1':
  async with C.Session() as db:
   mask=list(await db.scalars(C.text('SELECT id FROM lini_produksi WHERE aktif=true')))
   await db.execute(C.text("UPDATE lini_produksi SET aktif=false WHERE kode LIKE 'fixture_%'"));await db.commit()
 state={'writes':[],'auth_posts':[],'reads':0,'single_fixture':mask is not None,'source_commit':__import__('subprocess').check_output(['git','-C',str(C.SOURCE),'rev-parse','HEAD'],text=True).strip(),'diagnostic_baseline':os.environ.get('UJI_LINI_NATIVE_BASELINE')=='1'}
 async def tracked(scope,receive,send):
  # Diagnostic hashes compare cookie issuance and actual document scope;
  # never retain cookie values, passwords, bearer tokens or request bodies.
  if scope['type']!='http':return await local(scope,receive,send)
  r=Request(scope);entry=dict(path=r.url.path,method=r.method,t=time.monotonic())
  digest=lambda v:hashlib.sha256(v.encode()).hexdigest()[:16] if v else ''
  entry['csrf_in']=digest(r.cookies.get('produksi_csrf',''))
  entry['view_in']=r.cookies.get('produksi_lihat','')
  async def capture(message):
   if message['type']=='http.response.start':
    entry['status']=message['status'];issued=[]
    from http.cookies import SimpleCookie
    for key,value in message.get('headers',[]):
     if key.lower()==b'set-cookie':
      c=SimpleCookie();c.load(value.decode('latin1'))
      if 'produksi_csrf' in c:issued.append(digest(c['produksi_csrf'].value))
    entry['csrf_issued']=issued
    state.setdefault('session_transport',[]).append(entry)
   await send(message)
  return await local(scope,receive,capture)
 async def local(scope,receive,send):
  if scope['type']=='http':
   r=Request(scope)
   if r.url.hostname!='127.0.0.1':return await Response(status_code=403)(scope,receive,send)
   if r.url.path=='/__fixture/stop':server.should_exit=True;return await Response(status_code=204)(scope,receive,send)
   if r.url.path=='/__fixture/native':
    import os;os.environ['PADIFLOW_RUST_LINI']='0';return await Response(status_code=204)(scope,receive,send)
   if r.url.path=='/__fixture/rust':
    import os;os.environ['PADIFLOW_RUST_LINI']='1';return await Response(status_code=204)(scope,receive,send)
   if r.url.path.startswith('/monitoring/') and r.method=='POST':return await Response(status_code=202)(scope,receive,send)
   if r.method=='POST' and login is not None and r.url.path in ('/masuk','/lihat-sebagai'):
    state['auth_posts'].append(r.url.path);return await C.app(scope,receive,send)
   if r.method not in ('GET','HEAD'):state['writes'].append(r.url.path);return await Response(status_code=405)(scope,receive,send)
   if r.url.path=='/api/actions/lini-produksi':state['reads']+=1
  return await C.app(scope,receive,send)
 sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(32);sock.setblocking(False)
 data=dict(origin='http://127.0.0.1:'+str(sock.getsockname()[1]),cookie_name=C.security.NAMA_COOKIE,cookie=C.security.buat_token(pairs[1][0]),tenant=C.tenant)
 if login is not None:data['login']=login
 path=C.ROOT/'private/browser.json';path.write_text(json.dumps(data));path.chmod(0o600)
 server=uvicorn.Server(uvicorn.Config(tracked,log_level='error',lifespan='off',timeout_graceful_shutdown=3))
 try:await server.serve(sockets=[sock])
 finally:
  if mask is not None:
   async with C.Session() as db:
    await db.execute(C.text('UPDATE lini_produksi SET aktif=(id=ANY(:ids))'),dict(ids=mask));await db.commit()
  if auth_original is not None:
   from sqlalchemy import update
   async with C.Session() as db:
    await db.execute(update(C.ProduksiAkun).where(C.ProduksiAkun.id==2).values(**{k:v for k,v in auth_original.items() if k!='id'}));await db.commit()
  assert not state['writes'];assert before==await C.snapshot()
  C.receipt('browser-server.json',dict(**state,business_unchanged=True));sock.close();await C.close(pairs)
asyncio.run(main())
