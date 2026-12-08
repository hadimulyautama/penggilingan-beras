"""Linux/amd64 image startup and code rollback on the existing synthetic DB only."""
import asyncio,json,os,subprocess,time
import common_qc as C

def docker(*args):
 p=subprocess.run(['docker',*args],capture_output=True,text=True,timeout=40)
 if p.returncode:raise AssertionError(p.stderr[-1200:])
 return p.stdout.strip()

async def main():
 pairs=await C.clients();before=await C.snapshot();outputs=[];report=[]
 path=C.ROOT/'private/image.env'
 values=dict(DATABASE_URL=C.cfg['url'],SECRET_KEY=C.cfg['secret'],TIMBANGAN_SECRET_KEY=C.cfg['secret'],HMU_COMPANY_ID=str(C.cfg['company']),HMU_RUANG_DATA=C.cfg['room'],HMU_SESI_LAMA_SAMPAI='0',APP_TIMEZONE='Asia/Jakarta',PORT='18080',PERAN_PROSES='web',WEB_CONCURRENCY='1',PRODUKSI_API_URL='',CONSOLE_WEBSITE_URL='',INTERNAL_API_TOKEN='')
 path.write_text('\n'.join(k+'='+v for k,v in values.items())+'\n');path.chmod(0o600)
 cookie={C.security.NAMA_COOKIE:C.security.buat_token(pairs[0][0])}
 try:
  for n,(image,flag,expected) in enumerate([('pf-rust-baseline','0',None),('pf-rust-candidate','1','laravel-rust'),('pf-rust-baseline','0',None),('pf-rust-candidate','0','native')]):
   name='uji-rust-image-'+str(n);cid=None
   try:
    cid=docker('run','--detach','--name',name,'--network','host','--memory','1024m','--memory-swap','1024m','--cpus','2','--env-file',str(path),'-e','PADIFLOW_RUST_QC='+flag,image,'python','-m','uvicorn','app.main:app','--host','0.0.0.0','--port','18080')
    async with C.httpx.AsyncClient(base_url='http://127.0.0.1:18080',trust_env=False,timeout=10,cookies=cookie) as c:
     for _ in range(150):
      try:
       h=await c.get('/health')
       if h.status_code==200 and h.json()['status']=='ok':break
      except C.httpx.HTTPError:pass
      await asyncio.sleep(.2)
     else:raise AssertionError('Image startup timeout')
     pieces=[]
     for kind in C.KINDS:
      r=await C.get(c,kind);assert r.status_code==200
      assert r.headers.get('x-padiflow-qc-reader')==expected,(image,flag,kind,r.headers.get('x-padiflow-qc-reader'))
      pieces.append(C.canonical(r.text))
     # Reuse the server-issued synthetic double-submit cookie across rebuilds,
     # so complete-document comparison does not conflate a fresh nonce with data.
     if c.cookies.get('produksi_csrf'):cookie['produksi_csrf']=c.cookies['produksi_csrf']
     import hashlib
     payload=json.dumps(pieces,ensure_ascii=False,separators=(',',':'))
     outputs.append(hashlib.sha256(payload.encode()).hexdigest());assert outputs[-1]==outputs[0]
     assert (await c.get('/api/v1/qc')).status_code==404
     customer=await c.get('/api/actions/pelanggan-kledo');assert customer.status_code==200 and customer.headers.get('x-padiflow-pelanggan-reader')=='laravel-rust'
     ref=await c.get('/api/acuan');assert ref.status_code==200 and ref.headers.get('x-padiflow-acuan-reader')=='laravel-rust'
     async with C.httpx.AsyncClient(trust_env=False) as guest:
      assert (await guest.get('http://127.0.0.1:18080/api/actions/lini-produksi?jenis=penggilingan')).status_code in (303,401)
     # Same child instance: inspect only owned fixture process, never expose nonce.
     check=docker('exec',name,'python','-c',"import os,json,urllib.request;from pathlib import Path;ps=[p for p in Path('/proc').iterdir() if p.name.isdigit()];envs=[dict(x.split('=',1) for x in (p/'environ').read_text().split(chr(0)) if '=' in x) for p in ps if (p/'cmdline').exists() and b'/app/bin/padiflow-pelanggan-reader' in (p/'cmdline').read_bytes()];e=next(e for e in envs if 'PADIFLOW_RUST_INSTANCE' in e);r=urllib.request.urlopen(urllib.request.Request(e['APP_URL']+'/api/v1/qc/readiness',headers={'x-reader-instance':e['PADIFLOW_RUST_INSTANCE']}));print(json.dumps(json.load(r)))") if image=='pf-rust-candidate' else None
     if check:
      meta=json.loads(check);assert meta['read_only'] and meta['isolation']=='repeatable read' and meta['pool_max']==2
     report.append(dict(image=image,image_id=docker('image','inspect',image,'--format','{{.Id}}'),flag=flag,reader=expected,health=h.json(),payload_hash=outputs[-1]))
   finally:
    if cid:
     (C.ROOT/'evidence'/f'image-{n}.log').write_text(docker('logs',name))
     docker('stop','--time','8',name);docker('rm',name)
  assert before==await C.snapshot(),'Image startup/rollback changed business or schema'
  (C.ROOT/'evidence/images.json').write_text(json.dumps(dict(cycles=report,business_unchanged=True,production_image=False,baseline='source rebuild of 31ee6928, not original Railway image'),indent=2))
  print('Image startup, native fallback and baseline rollback 4 PASS',flush=True)
 finally:await C.close(pairs)
asyncio.run(main())
