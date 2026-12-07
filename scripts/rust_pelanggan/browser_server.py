import asyncio,json,socket
import common as C
import uvicorn
from starlette.requests import Request
from starlette.responses import Response
async def main():
 pairs=await C.clients();before=await C.snapshot();await C.reader.mulai();assert C.reader._PROSES
 state={'writes':[],'reads':0}
 async def local(scope,receive,send):
  if scope['type']=='http':
   r=Request(scope)
   if r.url.hostname!='127.0.0.1':return await Response(status_code=403)(scope,receive,send)
   if r.url.path=='/__fixture/stop':server.should_exit=True;return await Response(status_code=204)(scope,receive,send)
   if r.url.path=='/__fixture/native':
    import os;os.environ['PADIFLOW_RUST_PELANGGAN']='0';return await Response(status_code=204)(scope,receive,send)
   if r.url.path=='/__fixture/rust':
    import os;os.environ['PADIFLOW_RUST_PELANGGAN']='1';return await Response(status_code=204)(scope,receive,send)
   if r.url.path.startswith('/monitoring/') and r.method=='POST':return await Response(status_code=202)(scope,receive,send)
   if r.url.path=='/api/aliran':return await Response(status_code=503)(scope,receive,send)
   if r.method=='PUT' and r.url.path.startswith('/api/actions/draf-perintah/'):
    return await C.app(scope,receive,send)
   if r.method not in ('GET','HEAD'):state['writes'].append(r.url.path);return await Response(status_code=405)(scope,receive,send)
   if r.url.path=='/api/actions/pelanggan-kledo':state['reads']+=1
  return await C.app(scope,receive,send)
 sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(32);sock.setblocking(False)
 data=dict(origin='http://127.0.0.1:'+str(sock.getsockname()[1]),cookie_name=C.security.NAMA_COOKIE,cookie=C.security.buat_token(pairs[0][0]),tenant=C.tenant)
 path=C.ROOT/'private/browser.json';path.write_text(json.dumps(data));path.chmod(0o600)
 server=uvicorn.Server(uvicorn.Config(local,log_level='error',lifespan='off',timeout_graceful_shutdown=3))
 try:await server.serve(sockets=[sock])
 finally:
  async with C.Session() as db:
   await db.execute(C.text('DELETE FROM draf_keluar WHERE pemilik_id=1'));await db.commit()
  assert not state['writes'];assert before==await C.snapshot()
  C.receipt('browser-server.json',dict(**state,business_unchanged=True));sock.close();await C.close(pairs)
asyncio.run(main())
