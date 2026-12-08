"""One fixture HTTP server, serial Chromium/WebKit, graceful owned cleanup."""
import asyncio,json,os,sys
from pathlib import Path
import httpx
async def main():
 root=Path(os.environ['UJI_RUST_OUT']);here=Path(__file__).parent
 log=(root/'evidence/browser-server.log').open('w');server=await asyncio.create_subprocess_exec(sys.executable,str(here/'browser_server.py'),'pf_a',stdout=log,stderr=log)
 try:
  path=root/'private/browser.json'
  for _ in range(200):
   if path.exists():
    try:
     origin=json.loads(path.read_text())['origin']
     async with httpx.AsyncClient(trust_env=False) as c:
      if (await c.get(origin+'/masuk')).status_code==200:break
    except (OSError,ValueError,httpx.HTTPError):pass
   assert server.returncode is None,'See browser-server.log';await asyncio.sleep(.05)
  else:raise AssertionError('Browser fixture server not ready')
  for engine in (('webkit',) if os.environ.get('UJI_LINI_DIAG')=='1' else ('chromium','webkit')):
   proc=await asyncio.create_subprocess_exec(sys.executable,str(here/'browser_client.py'),engine)
   assert await proc.wait()==0,engine
 finally:
  if server.returncode is None:
   try:
    async with httpx.AsyncClient(trust_env=False) as c:await c.get(origin+'/__fixture/stop')
    await asyncio.wait_for(server.wait(),15)
   except (httpx.HTTPError,asyncio.TimeoutError,UnboundLocalError):
    server.terminate();await server.wait()
  log.close()
 assert server.returncode==0,'Browser server cleanup/fingerprint failed'
asyncio.run(main())
