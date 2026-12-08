"""Isolated archive QA: actual Native count/page vs fixed Rust SQL, no schema changes."""
import asyncio,base64,json,os,re,time,statistics
from pathlib import Path
from urllib.parse import urlsplit
import asyncpg
from sqlalchemy import text,event
from bs4 import BeautifulSoup
import common_qc as C
from app.web.qc_rust import MODELS

N=2000;ROUNDS=20
PREFIX=dict(zip(C.KINDS,('ARC-b','ARC-k','ARC-m','ARC-p','ARC-s')))

def ident(v):
 assert re.fullmatch('[a-z_]+',v);return v

def copy_sql(cls,template,from_,overrides):
 cols=[c.name for c in cls.__table__.columns if c.name!='id']
 names=','.join(ident(c) for c in cols)
 vals=','.join(overrides.get(c,template+'.'+ident(c)) for c in cols)
 return 'INSERT INTO '+ident(cls.__tablename__)+'('+names+') SELECT '+vals+' FROM '+from_

async def seed():
 assert C.tenant=='pf_a' and not (C.ROOT/'evidence/archive-seed.json').exists(),'Inspect prior receipt; never seed twice'
 tables=set();counts={}
 async with C.Session() as db:
  assert not await db.scalar(text("SELECT count(*) FROM purchase_batches WHERE kode_batch LIKE 'ARC-%'"))
  for kind in C.KINDS:
   parent,qc,sample,fk=MODELS[kind];p=parent.__tablename__;q=qc.__tablename__;prefix=PREFIX[kind]
   code='kode_batch' if 'kode_batch' in parent.__table__.c else 'kode_proses';wid=2 if kind in ('pk-luar','beras-hasil-sosoh') else 1
   rounds=5 if sample else ROUNDS
   condition="WHERE kondisi_gabah='"+kind.split('-')[1]+"'" if sample else ''
   template=f'(SELECT * FROM {p} {condition} ORDER BY id LIMIT 1) original'
   values={code:"'"+prefix+"-'||lpad(n::text,5,'0')",'jasa_id':'NULL','dibatalkan_pada':'NULL'}
   if 'warehouse_id' in parent.__table__.c:values['warehouse_id']=str(wid)
   if 'lini_produksi_id' in parent.__table__.c:
    process='penggilingan' if kind=='pk-hasil-giling' else 'penyosohan'
    values['lini_produksi_id']=f"(SELECT l.id FROM lini_produksi l JOIN jenis_proses_produksi j ON j.id=l.jenis_proses_id WHERE l.warehouse_id={wid} AND j.kode='{process}' AND l.aktif ORDER BY l.id LIMIT 1)"
   await db.execute(text(copy_sql(parent,'original',f'generate_series(1,{N}) n CROSS JOIN '+template,values)))
   selected=f"(SELECT id FROM {p} WHERE {code} LIKE '{prefix}-%') p"
   if sample:
    await db.execute(text(copy_sql(qc,'original',selected+f' CROSS JOIN (SELECT * FROM {q} ORDER BY id LIMIT 1) original',{fk:'p.id'})))
    ts="TIMESTAMPTZ '2026-12-01 00:00:00+00'+((p.id/3)::integer*interval '1 second')+(n*interval '1 microsecond')"
    src=selected+f' JOIN {q} h ON h.{fk}=p.id CROSS JOIN generate_series(1,{rounds}) n CROSS JOIN (SELECT * FROM {sample.__tablename__} ORDER BY id LIMIT 1) original'
    await db.execute(text(copy_sql(sample,'original',src,{'purchase_batch_qc_id':'h.id','nomor_sampel':'n','created_at':ts})))
    tables.add(sample.__tablename__)
   else:
    ts="TIMESTAMPTZ '2026-12-01 00:00:00+00'+((p.id/3)::integer*interval '1 second')+(n*interval '1 microsecond')"
    vals={fk:'p.id','waktu':ts,'waktu_sampel':ts,'dicatat_pada':ts,'hasil_pada':'NULL','pemeriksa_id':'NULL','dibatalkan_pada':'NULL','dibatalkan_oleh_id':'NULL','alasan_batal':'NULL','kunci_kiriman':'NULL'}
    src=selected+f' CROSS JOIN generate_series(1,{rounds}) n CROSS JOIN (SELECT * FROM {q} ORDER BY id LIMIT 1) original'
    await db.execute(text(copy_sql(qc,'original',src,vals)))
   counts[kind]=dict(added_parents=N,added_rounds=N*rounds,rounds_per_parent=rounds,warehouse=wid)
   tables.update((p,q))
  await db.commit()
  for table in sorted(tables):await db.execute(text('ANALYZE '+ident(table)))
  await db.commit()
 C.receipt('archive-seed.json',dict(tenant=C.tenant,kinds=counts,total_added_parents=5*N,total_added_rounds=2*N*5+3*N*ROUNDS,production=False,schema_changes=False,index_changes=False,analyze='synthetic tables only'))

async def main():
 await seed();pairs=await C.clients();await C.reader.mulai();assert C.reader._PROSES;before=await C.snapshot();captures=[];headers={}
 def capture(conn,cursor,statement,parameters,*args):captures.append((statement,tuple(parameters)))
 event.listen(C.engine.sync_engine,'before_cursor_execute',capture)
 async def transport(r):
  if r.url.path=='/api/v1/qc':headers.update(dict(r.headers))
 C.reader._KLIEN.event_hooks['request'].append(transport)
 g2=C.httpx.AsyncClient(transport=C.httpx.ASGITransport(app=C.app),base_url='http://uji',cookies={C.security.NAMA_COOKIE:C.security.buat_token(pairs[1][0]),'produksi_lihat':'operator:g2'})
 u=urlsplit(C.cfg['url']);assert u.hostname=='127.0.0.1' and u.path=='/uji_rust_pf_a'
 conn=await asyncpg.connect(C.cfg['url'].replace('postgresql+asyncpg','postgresql'),server_settings={'timezone':'UTC','application_name':'qc-archive-profile-fixture'})
 defs=json.loads((C.SOURCE/'rust-reader/src/qc_sql.json').read_text())['kinds'];report=[]
 try:
  marker=json.loads(await conn.fetchval("SELECT nilai FROM setelan_pabrik WHERE kunci='ruang_data_perusahaan'"));assert marker['company_id']==C.cfg['company'] and marker['ruang_id']==C.cfg['room']
  io=await conn.fetchval('SHOW track_io_timing')
  for kind in C.KINDS:
   parent=MODELS[kind][0].__tablename__;client=g2 if kind in ('pk-luar','beras-hasil-sosoh') else pairs[1][1]
   for search in ('',PREFIX[kind]):
    for requested in (1,999999):
     captures.clear();os.environ['PADIFLOW_RUST_QC']='0';native=await C.get(client,kind,cari=search,halaman=requested)
     assert native.status_code==200 and native.headers['x-padiflow-qc-reader']=='native'
     relevant=[(sql,args) for sql,args in captures if 'GROUP BY '+parent+'.id' in ' '.join(sql.split())]
     count=[x for x in relevant if 'SELECT count(*)' in x[0] and ' LIMIT ' not in ' '.join(x[0].split())]
     page=[x for x in relevant if ' LIMIT ' in ' '.join(x[0].split()) and ' OFFSET ' in ' '.join(x[0].split()) and 'SELECT count(*) AS count_1' not in x[0]]
     assert len(count)==len(page)==1,(kind,len(count),len(page),[s[:120] for s,_ in relevant])
     os.environ['PADIFLOW_RUST_QC']='1';rust=await C.get(client,kind,cari=search,halaman=requested)
     assert rust.status_code==200 and rust.headers['x-padiflow-qc-reader']=='laravel-rust'
     assert C.canonical(native.text)==C.canonical(rust.text),(kind,search,requested)
     doc=BeautifulSoup(rust.text,'html.parser')
     if search:
      cards=doc.select('[data-daftar-page] [data-dl-row]')
      if kind=='beras-hasil-sosoh':assert all(str(ROUNDS)+' sampel' in row.get_text(' ',strip=True) for row in cards)
      else:assert all(int(row['data-dl-units'])==(5 if kind.startswith('gabah-') else ROUNDS) for row in cards)
     p=json.loads(base64.urlsafe_b64decode(headers['x-reader-params']+'=='));assert not p['all'] and p['warehouses']==([2] if kind in ('pk-luar','beras-hasil-sosoh') else [1])
     root=BeautifulSoup(rust.text,'html.parser').select_one('[data-daftar-page]');total=int(root['data-dl-total']);current=int(root['data-dl-page']);assert total>=N
     pattern=None if not search else '%'+search+'%';base=(p['all'],p['warehouses'],pattern);selection=base+(20,(current-1)*20)
     tasks=[('native-count',*count[0]),('rust-count',defs[kind]['count'],base),('native-page',*page[0]),('rust-page',defs[kind]['page'],selection)]
     observations={name:[] for name,_,_ in tasks};plans={};ids={};prepared={};plan_usage={}
     async with conn.transaction(isolation='repeatable_read',readonly=True):
      for name,sql,args in tasks:
       prepared[name]=await conn.prepare(sql);rows=await prepared[name].fetch(*args)
       if name.endswith('count'):assert rows[0][0]==total
       else:ids[name]=[json.loads(r['data'])['id'] if name.startswith('rust') else r['id'] for r in rows]
       for _ in range(4):await prepared[name].fetch(*args)
      assert ids['native-page']==ids['rust-page']
      for i in range(100):
       for name,sql,args in (tasks if i%2==0 else list(reversed(tasks))):
        start=time.perf_counter();await prepared[name].fetch(*args);observations[name].append((time.perf_counter()-start)*1000)
      for name,sql,args in tasks:
       stmt=prepared[name].get_name();assert re.fullmatch('[a-zA-Z_0-9]+',stmt)
       literals=[]
       for arg in args:
        if arg is None:literal='NULL'
        elif type(arg) is bool:literal='true' if arg else 'false'
        elif type(arg) is int:literal=str(arg)
        elif isinstance(arg,list):
         assert all(type(x) is int for x in arg);literal='ARRAY['+','.join(map(str,arg))+']::integer[]'
        else:
         assert isinstance(arg,str);literal=await conn.fetchval('SELECT quote_literal($1::text)',arg)
        literals.append(literal)
       plans[name]=json.loads(await conn.fetchval('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) EXECUTE '+stmt+'('+','.join(literals)+')'))[0]
       usage=await conn.fetchrow('SELECT generic_plans,custom_plans FROM pg_prepared_statements WHERE name=$1',stmt);plan_usage[name]=dict(usage)
     stats={}
     for name,times in observations.items():
      times.sort();stats[name]=dict(n=100,p50_ms=times[49],p95_ms=times[94],p99_ms=times[98])
     tag=f"{kind}-{'filtered' if search else 'plain'}-{'first' if requested==1 else 'deep'}"
     C.receipt('archive-plan-'+tag+'.json',plans)
     report.append(dict(kind=kind,filter=search,requested_page=requested,effective_page=current,total=total,page_ids_equal=True,complete_http_html_equal=True,samples=stats,prepared_plan_usage=plan_usage,plan_file='archive-plan-'+tag+'.json',native_page_scope='Beras native page also aggregates sample/wait counts; Rust selection aggregates identity metadata and fetches row counts separately. Other categories are identity selection only.'))
     C.receipt('archive-profile-partial.json',report);print(tag,'PASS',flush=True)
  assert before==await C.snapshot()
  C.receipt('archive-profile.json',dict(cases=report,added_parents_per_kind=N,rounds_per_added_parent={'gabah':5,'pk_beras':ROUNDS},paired_order='crossed each sample',plan_cache_mode=await conn.fetchval('SHOW plan_cache_mode'),pool='one direct diagnostic connection, not HTTP concurrency benchmark',transport='explicit prepared asyncpg SQL wall time; EXPLAIN EXECUTE inspects the same prepared statement; not full HTTP latency or driver ORM materialization',track_io_timing=io,plans='actual rows/loops/shared/temp blocks captured; EXPLAIN execution time is one sample, not p95',algorithm='GROUP BY before LIMIT/OFFSET is retained in both variants; no cursor, new index, schema, projection or cache. Does not prove large-archive O(page_size) cost.',limits='Warm synthetic 2000 added parents/category: 5 rounds/gabah (the canonical DB maximum), 20 rounds/PK and beras. Not millions or live production. No cross-request immutable pagination snapshot is claimed; later QC can reorder parents, as in Native. Full HTTP paired benchmark remains separate.',business_unchanged_after_seed=True,production=False))
 finally:await conn.close();await g2.aclose();await C.close(pairs)
asyncio.run(main())
