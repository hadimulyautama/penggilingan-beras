import asyncio,os,time,statistics,math,resource
import common as C
async def main():
 pairs=await C.clients();before=await C.snapshot();await C.reader.mulai();assert C.reader._PROSES
 c=pairs[0][1];result={};path='/api/actions/pelanggan-kledo'
 try:
  for flag in ('0','1'):
   os.environ['PADIFLOW_RUST_PELANGGAN']=flag
   for _ in range(5):assert (await c.get(path)).status_code==200
  for workers in (1,4):
   times={'native':[],'laravel-rust':[]};counts={'native':[],'laravel-rust':[]};expected=None
   for block in range(10):
    for flag,label in ([('0','native'),('1','laravel-rust')] if block%2==0 else [('1','laravel-rust'),('0','native')]):
     os.environ['PADIFLOW_RUST_PELANGGAN']=flag
     sem=asyncio.Semaphore(workers)
     async def one():
      nonlocal expected
      async with sem:
       t=time.perf_counter();r=await c.get(path);elapsed=(time.perf_counter()-t)*1000
       assert r.status_code==200 and r.headers['x-padiflow-pelanggan-reader']==label
       data=r.json()
       if expected is None:expected=data
       assert data==expected
       times[label].append(elapsed)
     C.queries.clear();await asyncio.gather(*(one() for _ in range(10)))
     counts[label].append(len(C.queries)/10)
   result[str(workers)]={}
   for label,values in times.items():
    values.sort();result[str(workers)][label]=dict(n=len(values),p50_ms=values[49],p95_ms=values[94],p99_ms=values[98],native_sql_per_request=statistics.mean(counts[label]),min_ms=values[0],max_ms=values[-1])
  # Actual PG backend pool bound and application name, read-only metadata only.
  async with C.Session() as db:
   pool=await db.scalar(C.text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-pelanggan-laravel-rust' AND datname=current_database()"));assert pool<=2
  import psutil
  rss=psutil.Process(C.reader._PROSES.pid).memory_info().rss
  assert before==await C.snapshot()
  C.receipt(C.tenant+'-benchmark.json',dict(results=result,rows=1005,transport='native full ASGI GET; no TCP/TLS',warmup=5,order='crossed paired blocks',rust_pool_observed=pool,rust_pool_limit=2,rust_rss_bytes=rss,business_unchanged=True,framework_sql_body=2,control_statements='BEGIN/COMMIT separately; pool init SET read_only/timeout only on new connections',limits='Single CI runner; p99 of 100 samples is descriptive, not production SLO. CPU/I/O not separately isolated.'))
  print(json.dumps(result) if False else 'Paired 400 GET benchmark PASS',flush=True)
 finally:await C.close(pairs)
asyncio.run(main())
