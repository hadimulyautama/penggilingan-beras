"""Stopped-app native helper recipe; never provision/seed or import app on import.

Actual execution is still subject to the serial runner's native admission gate.
The only executable entry validates source and isolated fixture BEFORE imports.
Access output contains ephemeral tokens: consume privately, never save raw.
"""
from __future__ import annotations
import asyncio
import dataclasses
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import UUID

BASELINE='750cfa17b8283daa6be2d9af8a80da998269803c'
CANDIDATE='402bf7e7a59b674a6e7f5823bfd951043b3e38d5'
PAGE_SIZE=20
STREAM_CHUNK=500
EXPECTED_COUNTS={'timbangan_transaksi':100000,'purchase_batches':99802,
                 'purchase_batch_qc':99800,'purchase_batch_qc_samples':99800}
EXCLUDED_TABLES=frozenset({'hmu_monitoring_sources','hmu_usage_events'})

class HelperRefused(RuntimeError):pass

def require(value,reason):
    if not value:raise HelperRefused(reason)

def guard(env,read_commit):
    """Pure pre-import fence. No connection, token creation or app imports."""
    owner=env.get('FIXTURE_OWNER','')
    require(bool(re.fullmatch(r'g1-serial-[a-f0-9]{12}',owner)),'FIXTURE_OWNER_REQUIRED')
    source=env.get('RAILWAY_GIT_COMMIT_SHA')
    require(source in (BASELINE,CANDIDATE),'UNREVIEWED_SOURCE')
    require(read_commit().strip()==source,'IMAGE_SOURCE_MISMATCH')
    mode=env.get('BENCH_OP');require(mode in ('snapshot','reader','access'),'UNKNOWN_HELPER_MODE')
    try:
        u=urlsplit(env.get('DATABASE_URL',''))
        valid=(u.scheme=='postgresql+asyncpg' and u.username=='fixture' and bool(u.password)
               and u.hostname==owner+'-pg' and u.port==5432
               and u.path=='/uji_g1_serial_'+owner.removeprefix('g1-serial-')
               and not u.query and not u.fragment)
    except ValueError:valid=False
    require(valid,'NOT_EXACT_SYNTHETIC_DATABASE')
    try:
        cid=int(env.get('HMU_COMPANY_ID',''));room=str(UUID(env.get('HMU_RUANG_DATA','')))
        require(cid>0 and env.get('FIXTURE_RUANG_ID')==room,'FIXTURE_COMPANY_ROOM_MISMATCH')
    except (ValueError,TypeError,AttributeError):raise HelperRefused('FIXTURE_COMPANY_ROOM_MISMATCH') from None
    require(env.get('APP_TIMEZONE')=='Asia/Jakarta','FIXTURE_TIMEZONE_MISMATCH')
    return dict(owner=owner,source=source,mode=mode,company_id=cid,ruang_id=room,database=u.path[1:])

def canonical(value):
    return json.dumps(value,sort_keys=True,default=lambda z:dataclasses.asdict(z) if dataclasses.is_dataclass(z) else str(z))

async def streamed_fingerprint(rows):
    h=hashlib.sha256();count=0
    async for row in rows:
        require(isinstance(row,str),'INVALID_NATIVE_ROW')
        h.update(row.encode());h.update(b'\n');count+=1
    return dict(count=count,sha256=h.hexdigest())

def require_primary_counts(tables):
    require(all(tables.get(k,{}).get('count')==v for k,v in EXPECTED_COUNTS.items()),'FIXTURE_VOLUME_OR_DISTRIBUTION_CHANGED')

async def execute(env=None,read_commit=None):
    env=dict(os.environ) if env is None else env
    identity=guard(env,read_commit or (lambda:Path('/app/KOMIT').read_text()))
    # Everything above this point is stdlib and cannot load production settings.
    from sqlalchemy import select,text
    from app.config import settings
    from app.database import SessionLocal
    require(settings.database_url==env['DATABASE_URL'],'SETTINGS_DATABASE_MISMATCH')
    from hmu_identitas.ruang_data import RuangData
    scope=RuangData.lingkungan()
    require(scope.company_id==identity['company_id'] and scope.ruang_id==identity['ruang_id'],'SETTINGS_SCOPE_MISMATCH')
    async with SessionLocal() as db:
        await db.execute(text('SET TRANSACTION READ ONLY'))
        mode=identity['mode']
        if mode=='snapshot':
            tables={}
            names=list(await db.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")))
            for name in names:
                if name in EXCLUDED_TABLES:continue
                require(bool(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',name)),'UNSAFE_TABLE_IDENTIFIER')
                hasid=await db.scalar(text("SELECT EXISTS(SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name=:t AND column_name='id')"),{'t':name})
                sql='SELECT row_to_json(x)::text FROM "'+name+'" x ORDER BY '+('id' if hasid else 'row_to_json(x)::text')
                rows=await db.stream_scalars(text(sql).execution_options(yield_per=STREAM_CHUNK))
                tables[name]=await streamed_fingerprint(rows)
            require_primary_counts(tables)
            result=dict(tables=tables,settings={k:await db.scalar(text('SHOW '+k)) for k in ('server_version','work_mem','plan_cache_mode','max_parallel_workers_per_gather','jit')})
        else:
            from app.models import ProduksiAkun,Warehouse
            account=await db.scalar(select(ProduksiAkun).where(ProduksiAkun.username=='fixture-g1'))
            require(account is not None and account.user.role=='operator','FIXTURE_OPERATOR_REQUIRED')
            warehouse=await db.scalar(select(Warehouse.id).where(Warehouse.kode_fungsi=='g1'))
            require(warehouse is not None and account.user.default_warehouse_id==warehouse,'FIXTURE_G1_SCOPE_REQUIRED')
            if mode=='access':
                from app.web import security,csrf
                from hmu_tampilan import CAP_ASET
                result=dict(cookie_name=security.NAMA_COOKIE,cookie=security.buat_token(account),csrf_name=csrf.NAMA_COOKIE,csrf=csrf.terbitkan_baru(),cap=CAP_ASET)
            else:
                from app import performa
                from app.services import barang_masuk_daftar,berjalan
                marker=performa._konteks.set(dict(memo={},sql=0,boleh_memo=True))
                try:
                    received=await barang_masuk_daftar.daftar(db,g1=True,g2=False,admin=False,status='diterima',user=account.user,batas=PAGE_SIZE)
                    pending=await berjalan._tiket_belum_ditaut(db)
                finally:performa._konteks.reset(marker)
                require(received['total_diterima']==99800 and len(received['riwayat'])==PAGE_SIZE and len(pending)==200,'READER_VOLUME_OR_PAGE_MISMATCH')
                result=dict(received_hash=hashlib.sha256(canonical(received).encode()).hexdigest(),pending_hash=hashlib.sha256(canonical(pending).encode()).hexdigest(),total_received=received['total_diterima'],pending_count=len(pending),page_size=PAGE_SIZE)
    return dict(identity=identity,read_only=True,stream_chunk=STREAM_CHUNK,**result)

if __name__=='__main__':
    print('SERIAL_HELPER_RESULT='+json.dumps(asyncio.run(execute()),sort_keys=True))
