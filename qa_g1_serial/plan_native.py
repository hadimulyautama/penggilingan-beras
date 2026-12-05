"""Synthetic stopped-app SQL plan diagnosis; no global planner override."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import time
from decimal import Decimal
from datetime import date,datetime
from helper_native import guard,BASELINE,CANDIDATE,canonical,require

def category(sql):
    if 'WITH sumber AS (' not in sql:return 'other'
    if ' SELECT DISTINCT nama FROM dasar' in sql:return 'name_choices'
    if ' SELECT count(*) FROM dasar' in sql:
        suffix=sql.rsplit(' SELECT count(*) FROM dasar',1)[1]
        return 'filtered_count' if 'cari ILIKE' in suffix else 'scope_total'
    if ' SELECT * FROM dasar' in sql:return 'page_rows'
    return 'other'

def literal_sql(value):
    from sqlalchemy import literal,Integer,String,Boolean,Numeric
    from sqlalchemy.dialects.postgresql import dialect,ARRAY
    kind=None
    if isinstance(value,(tuple,list)):
        values=[x for x in value if x is not None]
        if not values:kind=ARRAY(Integer())
        elif all(type(x) is int for x in values):kind=ARRAY(Integer())
        elif all(type(x) is bool for x in values):kind=ARRAY(Boolean())
        elif all(type(x) is str for x in values):kind=ARRAY(String())
        elif all(isinstance(x,(int,Decimal)) for x in values):kind=ARRAY(Numeric())
        else:raise ValueError('Unsupported synthetic array type')
        return 'ARRAY['+', '.join(literal_sql(x) for x in value)+']::'+str(kind.compile(dialect=dialect(paramstyle='numeric_dollar')))
    elif not (value is None or isinstance(value,(str,bool,int,float,Decimal,date,datetime))):
        raise ValueError('Unsupported synthetic literal type')
    return str(literal(value,type_=kind).compile(dialect=dialect(paramstyle='numeric_dollar'),compile_kwargs={'literal_binds':True}))

async def execute():
    env=dict(os.environ);require(env.get('BENCH_OP')=='plan','UNKNOWN_PLAN_MODE')
    identity=guard(dict(env,BENCH_OP='reader'),lambda:Path('/app/KOMIT').read_text())
    require(identity['source'] in (BASELINE,CANDIDATE),'PLAN_SOURCE_NOT_REVIEWED')
    from sqlalchemy import event,select,text
    from app.config import settings
    from app.database import SessionLocal
    from app.models import ProduksiAkun
    from app import performa
    from app.services import barang_masuk_daftar
    from hmu_identitas.ruang_data import RuangData
    require(settings.database_url==env['DATABASE_URL'],'SETTINGS_DATABASE_MISMATCH')
    scope=RuangData.lingkungan(wajib=True)
    require(scope.company_id==identity['company_id'] and scope.ruang_id==identity['ruang_id'],'PLAN_SCOPE_MISMATCH')
    require(not settings.teraflow_web_url and not settings.console_website_url,'EXTERNAL_INTEGRATION_NOT_ALLOWED')
    async with SessionLocal() as db:
        await db.execute(text('SET TRANSACTION READ ONLY'))
        account=await db.scalar(select(ProduksiAkun).where(ProduksiAkun.username=='fixture-g1'))
        require(account and account.user.role=='operator','FIXTURE_OPERATOR_REQUIRED')
        settings_before={k:await db.scalar(text('SHOW '+k)) for k in ('plan_cache_mode','jit','jit_above_cost','work_mem','server_version')}
        require(settings_before['plan_cache_mode']=='auto','PLANNER_MUST_REMAIN_AUTO')
        groups={}
        def before(conn,cursor,sql,params,ctx,many):ctx._g1_plan_start=time.perf_counter()
        def after(conn,cursor,sql,params,ctx,many):
            if not sql.lstrip().upper().startswith(('SELECT','WITH')):return
            ms=(time.perf_counter()-ctx._g1_plan_start)*1000
            key=hashlib.sha256(sql.encode()).hexdigest()
            group=groups.setdefault(key,dict(sql=sql,count=0,total_exec_ms=0,max_exec_ms=0,params=tuple(params or ())))
            group['count']+=1;group['total_exec_ms']+=ms
            if ms>group['max_exec_ms']:group.update(max_exec_ms=ms,params=tuple(params or ()))
        engine=SessionLocal.kw['bind'].sync_engine
        event.listen(engine,'before_cursor_execute',before);event.listen(engine,'after_cursor_execute',after)
        marker=performa._konteks.set(dict(memo={},sql=0,boleh_memo=True));started=time.perf_counter()
        try:
            result=await barang_masuk_daftar.daftar(db,g1=True,g2=False,admin=False,status='diterima',user=account.user,batas=20)
        finally:
            performa._konteks.reset(marker)
            event.remove(engine,'before_cursor_execute',before);event.remove(engine,'after_cursor_execute',after)
        elapsed=(time.perf_counter()-started)*1000
        require(result['total_diterima']==99800 and len(result['riwayat'])==20,'NATIVE_PAGE_OR_VOLUME')
        ordered=sorted(groups.items(),key=lambda x:x[1]['total_exec_ms'],reverse=True)
        ranked=[dict(sha256=k,category=category(g['sql']),sql=g['sql'],count=g['count'],total_exec_ms=g['total_exec_ms'],max_exec_ms=g['max_exec_ms']) for k,g in ordered]
        conn=await db.connection();plans=[]
        selected=[(k,g) for k,g in ordered if category(g['sql'])!='other']
        require(len(selected)==4,'EXACT_FOUR_RECEIVED_QUERIES_REQUIRED')
        for index,(key,g) in enumerate(selected):
            name='g1_plan_'+str(index)
            require(';' not in g['sql'],'MULTISTATEMENT_NOT_ALLOWED')
            await conn.exec_driver_sql('PREPARE '+name+' AS '+g['sql'])
            arguments=','.join(literal_sql(x) for x in g['params'])
            execution='EXECUTE '+name+('('+arguments+')' if g['params'] else '')
            runs=[]
            try:
                for attempt in range(1,8):
                    value=(await conn.exec_driver_sql('EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON) '+execution)).scalar_one()
                    if isinstance(value,str):value=json.loads(value)
                    stats=(await conn.exec_driver_sql('SELECT generic_plans,custom_plans FROM pg_prepared_statements WHERE name=$1',(name,))).one()
                    runs.append(dict(attempt=attempt,generic_plans=stats[0],custom_plans=stats[1],plan=value))
            finally:await conn.exec_driver_sql('DEALLOCATE '+name)
            plans.append(dict(category=category(g['sql']),sql_sha256=key,sql=g['sql'],parameter_types=[type(x).__name__ for x in g['params']],runs=runs))
        settings_after={k:await db.scalar(text('SHOW '+k)) for k in settings_before}
        require(settings_before==settings_after,'PLANNER_CONFIGURATION_CHANGED')
        return dict(identity=identity,read_only=True,source=identity['source'],fixture_tickets=100000,
            business_sha256=hashlib.sha256(canonical(result).encode()).hexdigest(),
            native_reader_elapsed_ms=elapsed,sql_exec_total_ms=sum(x['total_exec_ms'] for x in groups.values()),
            sql_count=sum(x['count'] for x in groups.values()),ranked=ranked,plans=plans,
            settings=settings_before,planner_forced=False,raw_parameters_saved=False,
            interpretation='Instrumented helper diagnosis, not HTTP benchmark or p95/p99')

if __name__=='__main__':
    print('PLAN_RESULT='+json.dumps(asyncio.run(execute()),sort_keys=True))
