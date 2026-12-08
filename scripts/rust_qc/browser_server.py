import asyncio,json,socket,os,hashlib,time
import common_qc as C
import uvicorn
from starlette.requests import Request
from starlette.responses import Response
async def main():
 pairs=await C.clients();before=await C.snapshot();await C.reader.mulai();assert C.reader._PROSES
 mask=None
 if os.environ.get('UJI_LINI_SINGLE')=='1':
  async with C.Session() as db:
   mask=list(await db.scalars(C.text('SELECT id FROM lini_produksi WHERE aktif=true')))
   await db.execute(C.text("UPDATE lini_produksi SET aktif=false WHERE kode LIKE 'fixture_%'"));await db.commit()
 state={'writes':[],'reads':0,'single_fixture':mask is not None,'source_commit':__import__('subprocess').check_output(['git','-C',str(C.SOURCE),'rev-parse','HEAD'],text=True).strip(),'diagnostic_baseline':os.environ.get('UJI_LINI_NATIVE_BASELINE')=='1'}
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
   if r.url.path=='/__fixture/fail':state['fail_next_page']=True;return await Response(status_code=204)(scope,receive,send)
   if r.url.path=='/__fixture/native':
    import os;os.environ['PADIFLOW_RUST_QC']='0';return await Response(status_code=204)(scope,receive,send)
   if r.url.path=='/__fixture/rust':
    import os;os.environ['PADIFLOW_RUST_QC']='1';return await Response(status_code=204)(scope,receive,send)
   if r.url.path.startswith('/monitoring/') and r.method=='POST':return await Response(status_code=202)(scope,receive,send)
   if r.method not in ('GET','HEAD'):state['writes'].append(r.url.path);return await Response(status_code=405)(scope,receive,send)
   if r.url.path.startswith(('/riwayat-qc/','/api/halaman-bertahap/qc-')):
    state['reads']+=1
    if state.get('fail_next_page') and int(r.query_params.get('halaman','1'))>1:
     state['fail_next_page']=False;return await Response(status_code=503)(scope,receive,send)
  return await C.app(scope,receive,send)
 sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(32);sock.setblocking(False)
 data=dict(origin='http://127.0.0.1:'+str(sock.getsockname()[1]),cookie_name=C.security.NAMA_COOKIE,cookie=C.security.buat_token(pairs[2][0]),tenant=C.tenant)
 path=C.ROOT/'private/browser.json';path.write_text(json.dumps(data));path.chmod(0o600)
 server=uvicorn.Server(uvicorn.Config(tracked,log_level='error',lifespan='off',timeout_graceful_shutdown=3))
 try:await server.serve(sockets=[sock])
 finally:
  if mask is not None:
   async with C.Session() as db:
    await db.execute(C.text('UPDATE lini_produksi SET aktif=(id=ANY(:ids))'),dict(ids=mask));await db.commit()
  assert not state['writes'];assert before==await C.snapshot()
  C.receipt('browser-server.json',dict(**state,business_unchanged=True));sock.close();await C.close(pairs)
asyncio.run(main())
