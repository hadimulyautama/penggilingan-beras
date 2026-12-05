"""Owned synthetic fixture distribution; never a production migration/writer."""
import asyncio
import json
import os
from pathlib import Path
from helper_native import guard,require

def percentage(mode):
    require(mode in ('distribution-0','distribution-50','distribution-100'),'UNKNOWN_DISTRIBUTION')
    return int(mode.split('-')[-1])

async def execute():
    env=dict(os.environ);pct=percentage(env.get('BENCH_OP'))
    identity=guard(dict(env,BENCH_OP='reader'),lambda:Path('/app/KOMIT').read_text())
    from sqlalchemy import text
    from app.config import settings
    from app.database import SessionLocal
    from hmu_identitas.ruang_data import RuangData
    scope=RuangData.lingkungan(wajib=True)
    require(settings.database_url==env['DATABASE_URL'],'SETTINGS_DATABASE_MISMATCH')
    require(scope.company_id==identity['company_id'] and scope.ruang_id==identity['ruang_id'],'DISTRIBUTION_SCOPE_MISMATCH')
    require(not settings.teraflow_web_url and not settings.console_website_url,'EXTERNAL_INTEGRATION_NOT_ALLOWED')
    world=json.loads(env['FIXTURE_WORLD']);warehouse=world['warehouses']['g1']
    async with SessionLocal() as db:
        count=await db.scalar(text("SELECT count(*) FROM purchase_batches WHERE kode_batch LIKE 'BM-PB-%' AND peristiwa_id IS NULL"))
        require(count==99800,'DISTRIBUTION_REQUIRES_EXACT_LEGACY_FIXTURE')
        require(await db.scalar(text("SELECT count(*) FROM purchase_batches WHERE kode_batch LIKE 'BM-PB-%' AND (dryer_id IS NOT NULL OR dibatalkan_pada IS NOT NULL)"))==0,'DISTRIBUTION_FIXTURE_UNEXPECTED_SOURCE')
        await db.execute(text("""UPDATE purchase_batches
          SET warehouse_id=CASE WHEN id%100<:pct THEN NULL ELSE :warehouse END
          WHERE kode_batch LIKE 'BM-PB-%' AND peristiwa_id IS NULL
            AND warehouse_id IS DISTINCT FROM CASE WHEN id%100<:pct THEN NULL ELSE :warehouse END"""),dict(pct=pct,warehouse=warehouse))
        await db.commit()
        await db.execute(text('ANALYZE purchase_batches'))
        await db.commit()
        nulls=await db.scalar(text("SELECT count(*) FROM purchase_batches WHERE kode_batch LIKE 'BM-PB-%' AND warehouse_id IS NULL"))
        require(nulls==998*pct,'DISTRIBUTION_COUNTS_MISMATCH')
        return dict(identity=identity,total=99800,null_rows=nulls,percent_null=pct,scope='owned BM-PB legacy synthetic rows only',statistics_refreshed='purchase_batches only',production_access=False)

if __name__=='__main__':
    print('DISTRIBUTION_RESULT='+json.dumps(asyncio.run(execute()),sort_keys=True))
