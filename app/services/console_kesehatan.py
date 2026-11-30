"""Metadata kesehatan baca-saja; jaringan berjalan setelah sesi DB ditutup."""
import asyncio,copy,ipaddress,json,os,re,time
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlsplit
import httpx
from sqlalchemy import select
from hmu_core import ProdukAplikasiPerusahaan as CP
from hmu_identitas.ruang_data import RuangData
from hmu_identitas.produk import KODE
from app.services import console_operasi as ops

BATAS_DETIK=2
TTL=30
_CACHE={}

def sekarang():return datetime.now(timezone.utc).isoformat()

def identitas():
    from hmu_tampilan import VERSI
    try:ruang=RuangData.lingkungan()
    except RuntimeError:ruang=None
    env=os.getenv('RAILWAY_GIT_COMMIT_SHA','').strip()
    try:berkas=(Path(__file__).resolve().parents[2]/'KOMIT').read_text().strip()
    except OSError:berkas=''
    valid=lambda v:bool(re.fullmatch('[0-9a-f]{40}',v))
    commit=env if valid(env) else berkas if valid(berkas) else None
    if valid(env) and valid(berkas) and env!=berkas:commit=None
    return dict(health_schema=1,app='padiflow',company_id=ruang.company_id if ruang else None,
        checked_at=sekarang(),build=dict(commit=commit,version=str(VERSI)))

async def lokal():
    from app.web.skema import keadaan
    skema=await keadaan()
    return dict(identitas(),status='ok' if skema['selaras'] else 'skema-tidak-selaras',skema=skema)

async def cached(key,loader):
    code=key[1];entry=_CACHE.get(key);now=time.monotonic()
    if entry and entry['value'] is not None and not entry['busy'] and now-entry['t']<TTL:return copy.deepcopy(entry['value'])
    if entry and entry['busy']:return kosong(code,'pending')
    if not entry:
        if len(_CACHE)>=32:
            expired=[k for k,v in _CACHE.items() if not v['busy']]
            if expired:_CACHE.pop(expired[0])
        entry=dict(value=None,t=0,busy=False);_CACHE[key]=entry
    entry['busy']=True
    try:result=await asyncio.wait_for(loader(),BATAS_DETIK)
    except asyncio.TimeoutError:result=kosong(code,'timeout')
    except (httpx.HTTPError,ValueError,TypeError,OSError):result=kosong(code,'network')
    finally:entry['busy']=False
    entry.update(value=result,t=time.monotonic());return copy.deepcopy(result)

async def remote(origin):
    async with httpx.AsyncClient(timeout=BATAS_DETIK,follow_redirects=False,trust_env=False) as client:
        async with client.stream('GET',origin+'/health',headers={'Accept':'application/json','Cache-Control':'no-cache'}) as response:
            response.raise_for_status();raw=bytearray()
            async for chunk in response.aiter_bytes():
                raw.extend(chunk)
                if len(raw)>16384:raise ValueError('Oversized health')
            return json.loads(raw)

async def baca(code,cid,origin):
    async def load():return bersihkan(await lokal() if code=='padiflow' else await remote(origin),code,cid)
    return await cached((cid,code,origin),load)

async def rencana(db,company_id=None,produk=''):
    ops.periksa(db,company_id,produk)
    ctx=await ops.scope(db,company_id,lokal=True)
    codes=set(await db.scalars(select(CP.produk).where(CP.company_id==ctx['company_id'],CP.aktif.is_(True)))) if ctx['tersedia'] and ctx['aktif'] else set()
    return dict(cakupan=ctx,produk=produk,layanan=[dict(kode=k,aktif=k in codes) for k in KODE if not produk or k==produk])

def kosong(code,reason):
    return dict(kode=code,status='inactive' if reason=='inactive' else 'unknown',reason=reason,checked_at=sekarang(),build=None,skema=None)

def bersihkan(data,code,cid):
    if not isinstance(data,dict) or type(data.get('health_schema')) is not int or data['health_schema']!=1 or data.get('app')!=code or type(data.get('company_id')) is not int or data['company_id']!=cid:return kosong(code,'identity')
    try:
        stamp=datetime.fromisoformat(data['checked_at'].replace('Z','+00:00'))
        if not stamp.tzinfo or not -30<=(datetime.now(timezone.utc)-stamp).total_seconds()<=90:return kosong(code,'time')
    except (ValueError,TypeError,KeyError,AttributeError):return kosong(code,'time')
    s=data.get('skema');b=data.get('build');build=None
    if isinstance(b,dict):
        c=b.get('commit');v=b.get('version')
        build=dict(commit=c if isinstance(c,str) and re.fullmatch('[0-9a-f]{40}',c) else None,
            version=v if isinstance(v,str) and re.fullmatch(r'[A-Za-z0-9._+-]{1,64}',v) else None)
    if not isinstance(s,dict) or type(s.get('selaras')) is not bool:return kosong(code,'response')
    rev=s.get('revisi');head=s.get('head')
    if any(x is not None and (not isinstance(x,str) or not re.fullmatch(r'[A-Za-z0-9_+.-]{1,100}',x)) for x in (rev,head)):return kosong(code,'response')
    status='unknown' if not rev or not head else 'ok' if s['selaras'] and rev==head and data.get('status')=='ok' else 'degraded' if not s['selaras'] and data.get('status')=='skema-tidak-selaras' else 'unknown'
    return dict(kode=code,status=status,reason='schema' if status!='ok' else '',checked_at=data['checked_at'],build=build,skema=dict(revisi=rev,head=head,selaras=s['selaras']))

def asal(value):
    if not isinstance(value,str):return None
    try:
        u=urlsplit(value)
        if u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment or u.path not in ('','/') or u.port not in (None,443):return None
        host=u.hostname.lower()
        if host=='localhost' or host.endswith(('.localhost','.local')):return None
        try:
            if not ipaddress.ip_address(host).is_global:return None
        except ValueError:pass
        return value.rstrip('/')
    except ValueError:return None

async def periksa(plan):
    from app.config import settings
    cid=plan['cakupan']['company_id'];connected=plan['cakupan']['tersedia']
    url=asal(settings.teraflow_web_url)
    async def one(p):
        code=p['kode']
        if not connected:return kosong(code,'scope')
        if not p['aktif']:return kosong(code,'inactive')
        if code=='teraflow' and not url:return kosong(code,'configuration')
        return await baca(code,cid,url if code=='teraflow' else '')
    return dict(cakupan=plan['cakupan'],produk=plan['produk'],layanan=await asyncio.gather(*(one(p) for p in plan['layanan'])))
