import asyncio,os,time,statistics,math,resource,psutil
import common as C
async def main():
 pairs=await C.clients();before=await C.snapshot();await C.reader.mulai();assert C.reader._PROSES
 c=pairs[0][1];result={};path='/api/actions/pelanggan-kledo'
 try:
  for flag in ('0','1'):
   os.environ['PADIFLOW_RUST_PELANGGAN']=flag
   for _ in range(5):assert (await c.get(path)).status_code==200
  native_process=psutil.Process();rust_process=psutil.Process(C.reader._PROSES.pid)
  def cpu(proc):
   t=proc.cpu_times();return t.user+t.system
  for workers in (1,4):
   cpu_samples={'native':[],'laravel-rust':[]};rss_samples={'native':[],'laravel-rust':[]};times={'native':[],'laravel-rust':[]};counts={'native':[],'laravel-rust':[]};expected=None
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
     ncpu=cpu(native_process);rcpu=cpu(rust_process);C.queries.clear();await asyncio.gather(*(one() for _ in range(10)))
     cpu_samples[label].append(dict(native_ms_per_request=(cpu(native_process)-ncpu)*100,rust_ms_per_request=(cpu(rust_process)-rcpu)*100))
     rss_samples[label].append(dict(native=native_process.memory_info().rss,rust=rust_process.memory_info().rss))
     counts[label].append(len(C.queries)/10)
   result[str(workers)]={}
   for label,values in times.items():
    values.sort();result[str(workers)][label]=dict(n=len(values),p50_ms=values[49],p95_ms=values[94],p99_ms=values[98],native_sql_per_request=statistics.mean(counts[label]),min_ms=values[0],max_ms=values[-1],native_cpu_ms_per_request=statistics.mean(x['native_ms_per_request'] for x in cpu_samples[label]),rust_cpu_ms_per_request=statistics.mean(x['rust_ms_per_request'] for x in cpu_samples[label]),native_rss_max_bytes=max(x['native'] for x in rss_samples[label]),rust_rss_max_bytes=max(x['rust'] for x in rss_samples[label]))
  # Actual PG backend pool bound and application name, read-only metadata only.
  async with C.Session() as db:
   pool=await db.scalar(C.text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-pelanggan-laravel-rust' AND datname=current_database()"));assert pool<=2
  rss=psutil.Process(C.reader._PROSES.pid).memory_info().rss
  async with C.Session() as db:
   plan=await db.scalar(C.text("EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) SELECT id,nama_pelanggan FROM pelanggan WHERE deleted_at IS NULL AND status='aktif' AND kledo_contact_id IS NOT NULL ORDER BY nama_pelanggan"))
  C.receipt(C.tenant+'-customer-plan.json',dict(plan=plan,scope='Shared equivalent customer SELECT only, separate from HTTP timing. Synthetic PostgreSQL; not a production plan.'))
  assert before==await C.snapshot()
  C.receipt(C.tenant+'-benchmark.json',dict(results=result,rows=1005,transport='native full ASGI GET; no TCP/TLS',warmup=5,order='crossed paired blocks',rust_pool_observed=pool,rust_pool_limit=2,rust_rss_bytes=rss,business_unchanged=True,framework_sql_body=2,control_statements='BEGIN/COMMIT separately; pool init SET read_only/timeout only on new connections',limits='Single CI runner; p99 of 100 samples is descriptive, not production SLO. Process CPU/RSS snapshots reported; PG I/O from separate equivalent SELECT plan, not per-request resource attribution. Rust child remains resident in both timed variants; process CPU/RSS are separate snapshots, not a native-image memory comparison.'))
  print('Paired 400 GET benchmark PASS',flush=True)
 finally:await C.close(pairs)
asyncio.run(main())
