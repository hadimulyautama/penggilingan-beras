"""Synthetic-only QA sidecar. Shares ONLY the owned PG network namespace."""
from pathlib import Path
import asyncio,hashlib,json,math,os,re,statistics,sys,time
from urllib.parse import urlsplit

def check(ok,code):
    if not ok:raise RuntimeError(code)
def quantile(values):
    n=len(values);return {'n':n,'p50_ms':statistics.median(values),'p95_ms':sorted(values)[math.ceil(.95*n)-1] if n>=20 else None,'p95_method':'nearest rank; below20 suppressed','target_evaluable':n>=120,'samples_ms':values}

def smoke_foreign(cfg):
    from app.web import security
    from hmu_identitas import token
    aid,version=security.baca_token(cfg['cookies']['admin'])
    return token.buat_token(security._kunci(),akun_id=aid,versi=version,umur_detik=3600,ekstra={'company_id':283-cfg['company'],'ruang_id':cfg['env']['HMU_RUANG_DATA']})

async def smoke_http(action,h,get,cfg,canonical,on):
    if action=='smoke-health':
        deadline=time.monotonic()+25
        while True:
            try:
                q=await h.get('/health',timeout=1)
                if q.status_code==200 and q.json().get('status')=='ok' and q.json().get('company_id')==cfg['company'] and q.json().get('skema',{}).get('selaras'):return {'ready':True,'company':cfg['company'],'schema':True}
            except Exception:pass
            check(time.monotonic()<deadline,'SMOKE_HEALTH_TIMEOUT');await asyncio.sleep(.15)
    check(action in ('smoke','smoke-fallback'),'SMOKE_ACTION_ENUM')
    if action=='smoke-fallback':
        for kind in ('giling','sosoh'):
            q=await get('/api/padiflow/v1/riwayat/'+kind+'/'+str(cfg['ids'][kind])+'/jeda')
            check(q.status_code==503,'MISSING_READER_NOT_FAIL_CLOSED')
        return {'fallback_503':True,'requests':2}
    cfg['cookies']['foreign_other']=smoke_foreign(cfg)
    result={'parity':True,'permissions':True,'reads':[],'first_html_ms':{},'fixture_rows_actual':cfg['row_counts'],'scope':'small first smoke only; no p50/p95, warmup or DOM claim'}
    for kind,allowed,denied in [('giling','g1','g2'),('sosoh','g2','g1')]:
        url='/api/padiflow/v1/riwayat/'+kind+'/'+str(cfg['ids'][kind])+'/jeda';leaf='/riwayat-'+kind+'/'+str(cfg['ids'][kind])
        for role,status in [(allowed,200 if on else 503),(denied,403),('guest',401),('foreign_other',401)]:
            q=await get(url,role);check(q.status_code==status,'SMOKE_ROLE_OR_FOREIGN_SCOPE')
        for page in (1,2,999):
            expected=await canonical(kind,page);params={'halaman_jeda':str(page)};api=await get(url,params=params)
            if on:check(api.status_code==200 and api.json()==expected and api.headers.get('cache-control')=='private, no-store','SMOKE_CANONICAL_REST')
            else:check(api.status_code==503,'SMOKE_DEFAULT_OFF_API')
            started=time.monotonic();html=await get(leaf,params=params);elapsed=(time.monotonic()-started)*1000;check(html.status_code==200,'SMOKE_CANONICAL_HTML')
            from bs4 import BeautifulSoup
            body=BeautifulSoup(html.text,'html.parser').get_text(' ',strip=True);check(all(row['sebab'] in body for row in expected['items']),'SMOKE_HTML_HISTORY')
            if page==1:result['first_html_ms'][kind]=elapsed
            result['reads'].append({'kind':kind,'requested_page':page,'canonical_page':expected['halaman'],'canonical_total':expected['jumlah']})
    asset=await h.get('/riwayat-ui/riwayat-nav.js')
    if on:check(asset.status_code==200 and hashlib.sha256(asset.content).hexdigest()=='127da952a2b9d8a553e67ac95ef82faaa721ab3835f42c69117cdd0a5fd8205d','SMOKE_BUNDLE_HASH')
    else:check(asset.status_code==404,'SMOKE_DEFAULT_OFF_ASSET')
    return result

async def main(action):
    cfgpath=Path(os.environ['GS_CFG']);check(cfgpath.parent==Path('/proof') and cfgpath.is_file() and not cfgpath.is_symlink(),'FIXTURE_FILE_SCOPE');cfg=json.loads(cfgpath.read_text());owner=cfg['owner']
    check(re.fullmatch('gs-[0-9a-f]{16}',owner) and cfg['company'] in (141,142),'FIXTURE_IDENTITY')
    u=urlsplit(os.environ['DATABASE_URL']);check(u.hostname=='127.0.0.1' and u.port==5432 and re.fullmatch('uji_gs_'+owner[3:]+'_(141|142)_(small|medium)',u.path[1:]),'DATABASE_NOT_OWNED_LOOPBACK')
    os.environ.update(cfg['env'])
    from app import database
    from sqlalchemy import text
    from app.services.riwayat_jeda import riwayat_jeda
    async def canonical(kind,page):
        async with database.SessionLocal() as db:return await riwayat_jeda(db,jenis='giling' if kind=='giling' else 'penyosohan',id_=cfg['ids'][kind],params={'halaman_jeda':str(page)})
    async def fingerprint():
        out={}
        async with database.SessionLocal() as db:
            check(re.match(r'^18\.6(?:\s|$)',str(await db.scalar(text('SHOW server_version')))) is not None,'WRONG_PG_VERSION')
            names=list(await db.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename NOT LIKE 'alembic%'")))
            for n in names:
                if n in ('hmu_monitoring_sources','hmu_usage_events'):continue
                check(re.fullmatch('[a-z][a-z0-9_]*',n),'TABLE_IDENTIFIER')
                row=(await db.execute(text('SELECT count(*),md5(coalesce(string_agg(to_jsonb(t)::text,\'\' ORDER BY to_jsonb(t)::text),\'\')) FROM "'+n+'" t'))).one();out[n]=list(row)
        return out
    try:
        if action=='fingerprint':result=await fingerprint()
        else:
            import httpx
            origin=os.environ['GS_ORIGIN'];check(re.fullmatch('http://'+owner+'-app-(141|142)-(small|medium)-(baseline|on|off|rollback):8080',origin),'ORIGIN_ALLOWLIST')
            on=os.environ['GS_EXPECT_OFF']!='1';fallback=os.environ['GS_EXPECT_FALLBACK']=='1';base=os.environ.get('GS_RUNTIME_KIND')=='baseline'
            async with httpx.AsyncClient(base_url=origin,trust_env=False,timeout=12,follow_redirects=False) as h:
                async def get(path,role='admin',params=None):
                    headers={} if role=='guest' else {'Cookie':cfg['cookie_name']+'='+cfg['cookies'][role]}
                    return await h.get(path,headers=headers,params=params)
                if action.startswith('smoke'):
                    result=await asyncio.wait_for(smoke_http(action,h,get,cfg,canonical,on),timeout=27 if action=='smoke-health' else 14)
                elif action=='health':
                    deadline=time.monotonic()+60
                    while True:
                        try:
                            q=await h.get('/health',timeout=2)
                            if q.status_code==200 and q.json().get('status')=='ok' and q.json().get('company_id')==cfg['company'] and q.json().get('skema',{}).get('selaras'):break
                        except (httpx.HTTPError,ValueError):pass
                        check(time.monotonic()<deadline,'APP_STARTUP_TIMEOUT');await asyncio.sleep(.15)
                    result={'ready':True,'schema':True,'company':cfg['company']}
                elif action=='probe':
                    result={'parity':True,'permissions':True,'reads':[],'cold_html':{},'warm_html':{},'warm_rest':{},'connections_peak_sampled':0,'query_plans':[],'dom_shell':'NOT_MEASURED_HTTP_IS_NOT_DOM','production':False,'fixture_rows_actual':cfg['row_counts']}
                    for kind,allowed,denied in [('giling','g1','g2'),('sosoh','g2','g1')]:
                        url='/api/padiflow/v1/riwayat/'+kind+'/'+str(cfg['ids'][kind])+'/jeda';leaf='/riwayat-'+kind+'/'+str(cfg['ids'][kind])
                        if fallback:
                            q=await get(url);check(q.status_code==503,'MISSING_READER_NOT_FAIL_CLOSED');continue
                        first=time.monotonic();first_html=await get(leaf);first_ms=(time.monotonic()-first)*1000;check(first_html.status_code==200,'FIRST_HTML_FAILED');result['cold_html'][kind]=quantile([first_ms]);result['cold_scope']='firstHTML per kind in fresh app; health polled; PG/OS cache not flushed; four-worker routing; no DOM measurement'
                        if on:
                            for role,expected in [(allowed,200),(denied,403),('guest',401),('foreign',401)]:
                                q=await get(url,role);check(q.status_code==expected,'ROLE_OR_FOREIGN_SCOPE_REGRESSION')
                        for page in (1,2,999):
                            expected=await canonical(kind,page)
                            q=await get(url,params={'halaman_jeda':str(page)})
                            if on:
                                check(q.status_code==200 and q.json()==expected,'REST_CANONICAL_PARITY');check(q.headers.get('cache-control')=='private, no-store','REST_CACHE_POLICY')
                            else:check(q.status_code==(404 if base else 503),'DEFAULT_OFF_SURFACE')
                            started=time.monotonic();html=await get(leaf,params={'halaman_jeda':str(page)});elapsed=(time.monotonic()-started)*1000
                            check(html.status_code==200,'CANONICAL_LEAF_FAILED')
                            from bs4 import BeautifulSoup
                            body=BeautifulSoup(html.text,'html.parser').get_text(' ',strip=True)
                            check(all(x['sebab'] in body for x in expected['items']),'HTML_HISTORY_PARITY')
                            result['reads'].append({'kind':kind,'page':page,'canonical_page':expected['halaman'],'canonical_total':expected['jumlah']})
                        async def sample(path,n,warmup):
                            for _ in range(warmup):q=await get(path);check(q.status_code==200,'WARMUP_READ_FAILED')
                            values=[]
                            for i in range(n):
                                start=time.monotonic();q=await get(path);values.append((time.monotonic()-start)*1000);check(q.status_code==200,'MEASURED_READ_FAILED')
                                if i%20==0:
                                    async with database.SessionLocal() as db:
                                        count=int(await db.scalar(text('SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()')));result['connections_peak_sampled']=max(result['connections_peak_sampled'],count)
                            return quantile(values)
                        result['warm_html'][kind]=await sample(leaf,20,5)
                        if on:result['warm_rest'][kind]=await sample(url,120,10)
                        # Exact Native oracle count/page plans, NOT claimed as captured Rust statements.
                        from app.models import JedaProses
                        from app.penggilingan.gudang1.services.jeda import _kolom
                        from sqlalchemy import select,func
                        from sqlalchemy.dialects import postgresql
                        queries=[select(func.count()).select_from(JedaProses).where(_kolom('giling' if kind=='giling' else 'penyosohan')==cfg['ids'][kind]),select(JedaProses).where(_kolom('giling' if kind=='giling' else 'penyosohan')==cfg['ids'][kind]).order_by(JedaProses.mulai.desc(),JedaProses.id.desc()).limit(20)]
                        async with database.SessionLocal() as db:
                            for sql in queries:
                                rendered=str(sql.compile(dialect=postgresql.dialect(),compile_kwargs={'literal_binds':True}));plan=(await db.execute(text('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) '+rendered))).scalar_one()
                                result['query_plans'].append({'kind':kind,'scope':'exact Native oracle count/page query; not Rust request counter','sql_sha256':hashlib.sha256(rendered.encode()).hexdigest(),'plan':plan})
                    asset=await h.get('/riwayat-ui/riwayat-nav.js')
                    if not fallback:
                        if on:check(asset.status_code==200 and hashlib.sha256(asset.content).hexdigest()=='127da952a2b9d8a553e67ac95ef82faaa721ab3835f42c69117cdd0a5fd8205d','HTTP_BUNDLE_HASH')
                        else:check(asset.status_code==404,'DEFAULT_OFF_ASSET')
                    result['fallback_503']=fallback
                else:raise RuntimeError('UNKNOWN_ACTION')
        dest=Path(os.environ['GS_RESULT']);check(dest.parent==Path('/proof'),'RESULT_SCOPE');dest.write_text(json.dumps(result));dest.chmod(0o600)
    finally:await database.engine.dispose()
def write_failure(action,error,proof=Path('/proof')):
    # Only fixed categories reach the receipt. Exception text/SQL/env never do.
    try:
        owner=os.environ.get('GS_OWNER','');attempt=os.environ.get('GS_QA_ATTEMPT','')
        if action not in ('fingerprint','health','probe','smoke-health','smoke','smoke-fallback') or not re.fullmatch('gs-[0-9a-f]{16}',owner) or not re.fullmatch('[0-9a-f]{16}',attempt):return
        category='IMPORT_ERROR' if isinstance(error,ImportError) else 'TIMEOUT' if isinstance(error,TimeoutError) else 'ASSERTION' if isinstance(error,AssertionError) else 'OTHER'
        payload={'schema':1,'owner':owner,'action':action,'attempt':attempt,'category':category}
        path=proof/('qa-error-'+attempt+'.json')
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'w') as stream:stream.write(json.dumps(payload,separators=(',',':')))
    except Exception:pass  # Diagnostic failure must never replace the first failure.

if __name__=='__main__':
    try:asyncio.run(main(sys.argv[1]))
    except Exception as error:
        write_failure(sys.argv[1] if len(sys.argv)>1 else '',error)
        print('QA_STOP');raise SystemExit(2)
