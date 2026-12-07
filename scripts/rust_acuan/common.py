import os,sys,json,re,asyncio,hashlib
from pathlib import Path
from urllib.parse import urlsplit
BINARY=Path(os.environ['UJI_RUST_BINARY']).resolve()
ROOT=Path(os.environ['UJI_RUST_OUT']).resolve();SOURCE=Path(__file__).resolve().parents[2]
ROOT.joinpath('evidence').mkdir(parents=True,exist_ok=True)
tenant=sys.argv[1] if len(sys.argv)>1 else 'pf_a'
assert tenant in ('pf_a','pf_b')
fixture=json.loads((ROOT/'private/fixture.json').read_text());cfg=fixture['tenants'][tenant]
u=urlsplit(cfg['url']);assert u.hostname=='127.0.0.1' and u.path=='/uji_rust_'+tenant and not u.query
os.environ.update(DATABASE_URL=cfg['url'],SECRET_KEY=cfg['secret'],HMU_COMPANY_ID=str(cfg['company']),HMU_RUANG_DATA=cfg['room'],HMU_SESI_LAMA_SAMPAI='0',PADIFLOW_RUST_BIN=os.environ['UJI_RUST_BINARY'],PADIFLOW_RUST_PELANGGAN='1',PERAN_PROSES='web',KLEDO_API_KEY='',INTERNAL_API_TOKEN='',CONSOLE_WEBSITE_URL='',HMU_MONITORING_ENABLED='0')
sys.path.insert(0,str(SOURCE))
import httpx
from sqlalchemy import text,select,event
from sqlalchemy.ext.asyncio import create_async_engine,async_sessionmaker
from app import database
engine=create_async_engine(cfg['url'],connect_args={'server_settings':{'timezone':'Asia/Jakarta'}});Session=async_sessionmaker(engine,expire_on_commit=False)
database.SessionLocal=Session
from app.main import app
from app.models import ProduksiAkun,User,Pelanggan
from app.web import pelanggan_rust as reader,security
from hmu_identitas.ruang_data import pasang_pagar
pasang_pagar(engine,wajib=True)
queries=[]
@event.listens_for(engine.sync_engine,'before_cursor_execute')
def record(conn,cursor,statement,*args):queries.append(statement)
async def clients():
 async with Session() as db:accounts=list(await db.scalars(select(ProduksiAkun).order_by(ProduksiAkun.id)))
 return [(a,httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://uji',cookies={security.NAMA_COOKIE:security.buat_token(a)})) for a in accounts]
async def snapshot():
 async with Session() as db:
  names=list(await db.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")));out={}
  for n in names:
   if n in ('hmu_usage_events','hmu_monitoring_sources'):continue
   assert re.fullmatch('[a-zA-Z0-9_]+',n)
   out[n]=tuple((await db.execute(text('SELECT count(*),md5(coalesce(string_agg(md5(row_to_json(x)::text),\'\' ORDER BY md5(row_to_json(x)::text)),\'\')) FROM "'+n+'" x'))).one())
  return out
async def close(pairs=()):
 for _,c in pairs:await c.aclose()
 await reader.tutup();await engine.dispose();await database.engine.dispose()
def receipt(name,data):
 (ROOT/'evidence'/name).write_text(json.dumps(data,indent=2,default=str))
