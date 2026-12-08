import asyncio,os,time,statistics,math,resource,psutil
import common_qc as C
from sqlalchemy import event
connection_state={'active':0,'peak':0}
@event.listens_for(C.engine.sync_engine.pool,'checkout')
def checkout(*args):
 connection_state['active']+=1;connection_state['peak']=max(connection_state['peak'],connection_state['active'])
@event.listens_for(C.engine.sync_engine.pool,'checkin')
def checkin(*args):connection_state['active']-=1
async def main():
 pairs=await C.clients();before=await C.snapshot();await C.reader.mulai();assert C.reader._PROSES
 c=pairs[0][1];result={};path='/riwayat-qc/pk-hasil-giling?batas=20'
 try:
  for flag in ('0','1'):
   os.environ['PADIFLOW_RUST_QC']=flag
   for _ in range(5):assert (await c.get(path)).status_code==200
  native_process=psutil.Process();rust_process=psutil.Process(C.reader._PROSES.pid)
  def cpu(proc):
   t=proc.cpu_times();return t.user+t.system
  for workers in (1,4):
   cpu_samples={'native':[],'laravel-rust':[]};rss_samples={'native':[],'laravel-rust':[]};times={'native':[],'laravel-rust':[]};counts={'native':[],'laravel-rust':[]};connection_peaks={'native':[],'laravel-rust':[]};expected=None
   for block in range(10):
    for flag,label in ([('0','native'),('1','laravel-rust')] if block%2==0 else [('1','laravel-rust'),('0','native')]):
     os.environ['PADIFLOW_RUST_QC']=flag
     connection_state['peak']=connection_state['active']
     sem=asyncio.Semaphore(workers)
     async def one():
      async with sem:
       t=time.perf_counter();r=await c.get(path);elapsed=(time.perf_counter()-t)*1000
       assert r.status_code==200 and r.headers['x-padiflow-qc-reader']==label
       times[label].append(elapsed)
       return r.text
     ncpu=cpu(native_process);rcpu=cpu(rust_process);C.queries.clear();documents=await asyncio.gather(*(one() for _ in range(10)))
     cpu_samples[label].append(dict(native_ms_per_request=(cpu(native_process)-ncpu)*100,rust_ms_per_request=(cpu(rust_process)-rcpu)*100))
     rss_samples[label].append(dict(native=native_process.memory_info().rss,rust=rust_process.memory_info().rss))
     counts[label].append(len(C.queries)/10)
     connection_peaks[label].append(connection_state['peak'])
     # Canonical DOM comparison runs after the timed concurrent block and CPU
     # snapshots; it must not stall other requests on the ASGI event loop.
     for document in documents:
      data=C.canonical(document)
      if expected is None:expected=data
      assert data==expected
   result[str(workers)]={}
   for label,values in times.items():
    values.sort();result[str(workers)][label]=dict(n=len(values),p50_ms=values[49],p95_ms=values[94],p99_ms=values[98],native_sql_per_request=statistics.mean(counts[label]),native_pool_checkout_peak=max(connection_peaks[label]),min_ms=values[0],max_ms=values[-1],native_cpu_ms_per_request=statistics.mean(x['native_ms_per_request'] for x in cpu_samples[label]),rust_cpu_ms_per_request=statistics.mean(x['rust_ms_per_request'] for x in cpu_samples[label]),native_rss_max_bytes=max(x['native'] for x in rss_samples[label]),rust_rss_max_bytes=max(x['rust'] for x in rss_samples[label]))
  # Actual PG backend pool bound and application name, read-only metadata only.
  async with C.Session() as db:
   pool=await db.scalar(C.text("SELECT count(*) FROM pg_stat_activity WHERE application_name='padiflow-pelanggan-laravel-rust' AND datname=current_database()"));assert pool<=2
  rss=psutil.Process(C.reader._PROSES.pid).memory_info().rss
  assert before==await C.snapshot()
  C.receipt(C.tenant+'-qc-benchmark.json',dict(results=result,payload_bytes=len(expected.encode()),category='pk-hasil-giling',other_categories='functional parity and browser gates; not timed',transport='native full ASGI GET; no TCP/TLS',warmup=5,order='crossed paired blocks',rust_pool_observed=pool,rust_pool_limit=2,rust_rss_bytes=rss,business_unchanged=True,framework_sql_body='QC: SET isolation/timezone, tenant fence, count, page, raw rounds, owners; PK giling adds direct and drying lot sources',control_statements='BEGIN/COMMIT separately; pool init SET read_only/timeout only on new connections',limits='DOM comparison is outside timed request blocks and CPU snapshots. Native RSS includes the prior comparison harness. Single CI runner; p99 of 100 samples is descriptive, not production SLO. Process CPU/RSS snapshots reported; PG SQL/I/O not instrumented; Rust statement count from source only, not included in native counter. Rust child remains resident in both timed variants; process CPU/RSS are separate snapshots, not a native-image memory comparison.'))
  print('Paired 400 GET benchmark PASS',flush=True)
 finally:await C.close(pairs)
asyncio.run(main())
