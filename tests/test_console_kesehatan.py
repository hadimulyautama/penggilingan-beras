import asyncio,copy,uuid
from datetime import datetime,timezone,timedelta
from unittest.mock import AsyncMock,patch
import httpx,pytest
from app.services import console_kesehatan as h

@pytest.fixture(autouse=True)
def clear():h._CACHE.clear()

def payload(code='teraflow',cid=1):
 return dict(health_schema=1,app=code,company_id=cid,checked_at=datetime.now(timezone.utc).isoformat(),status='ok',skema=dict(revisi='0135_uji',head='0135_uji',selaras=True),build=dict(commit='a'*40,version='603'))

def test_metadata_versus_heartbeat():
 d=payload();before=copy.deepcopy(d);r=h.bersihkan(d,'teraflow',1);assert r['status']=='ok' and r['build']['commit']=='a'*40;assert d==before
 for field,value in [('company_id',2),('company_id',True),('app','padiflow'),('health_schema',True),('checked_at','bad'),('checked_at',(datetime.now(timezone.utc)-timedelta(minutes=5)).isoformat())]:
  broken=copy.deepcopy(d);broken[field]=value;out=h.bersihkan(broken,'teraflow',1);assert out['status']=='unknown' and out['build'] is None
 d['skema'].update(head='0136_uji',selaras=False);d['status']='skema-tidak-selaras';assert h.bersihkan(d,'teraflow',1)['status']=='degraded'
 d['skema']['revisi']=None;assert h.bersihkan(d,'teraflow',1)['status']=='unknown'

def test_build_tidak_ditebak_dari_versi():
 d=payload();d['build']={'commit':'secret/not-a-commit','version':'603'};r=h.bersihkan(d,'teraflow',1);assert r['status']=='ok' and r['build']['commit'] is None

@pytest.mark.parametrize('url',['http://127.0.0.1','https://u:p@server.example','https://server.example/path','https://server.example?x=1','https://127.0.0.1','https://server.example:444'])
def test_target_tidak_aman(url):assert h.asal(url) is None

def test_target_terkonfigurasi():assert h.asal('https://server.example/')=='https://server.example'

@pytest.mark.asyncio
async def test_singleflight_cache_dan_batas_waktu():
 loader=AsyncMock(return_value=h.bersihkan(payload(),'teraflow',1))
 a=await h.cached((1,'teraflow','https://server.example'),lambda:loader());b=await h.cached((1,'teraflow','https://server.example'),lambda:loader());assert a==b and loader.await_count==1
 started=asyncio.Event();release=asyncio.Event()
 async def slow():started.set();await release.wait();return a
 task=asyncio.create_task(h.cached((2,'teraflow','https://server.example'),slow));await started.wait()
 other=await h.cached((2,'teraflow','https://server.example'),slow);assert other['status']=='unknown';release.set();await task
 async def forever():await asyncio.sleep(10)
 with patch.object(h,'BATAS_DETIK',.01):assert (await h.cached((3,'teraflow','https://server.example'),forever))['reason']=='timeout'

@pytest.mark.asyncio
async def test_scope_asing_dan_produk_nonaktif_tidak_probe():
 with patch.object(h,'baca',new=AsyncMock()) as probe:
  d=await h.periksa(dict(cakupan=dict(company_id=2,tersedia=False),produk='',layanan=[dict(kode='padiflow',aktif=False),dict(kode='teraflow',aktif=False)]));assert all(r['reason']=='scope' for r in d['layanan']);probe.assert_not_awaited()

@pytest.mark.asyncio
async def test_probe_dibatasi_cache_dan_singleflight(monkeypatch):
 calls=[];gate=asyncio.Event()
 async def remote(_):calls.append(1);await gate.wait();return payload()
 monkeypatch.setattr(h,'remote',remote)
 task=asyncio.create_task(h.baca('teraflow',1,'https://timbangan.example'))
 await asyncio.sleep(0)
 other=await h.baca('teraflow',1,'https://timbangan.example');assert other['status']=='unknown'
 gate.set();first=await task;assert first['status']=='ok'
 assert (await h.baca('teraflow',1,'https://timbangan.example'))==first and len(calls)==1
 h._CACHE.clear();monkeypatch.setattr(h,'BATAS_DETIK',.01)
 async def slow(_):await asyncio.sleep(2)
 monkeypatch.setattr(h,'remote',slow)
 assert (await h.baca('teraflow',1,'https://timbangan.example'))['reason']=='timeout'

@pytest.mark.asyncio
async def test_target_tidak_mengikuti_redirect_tidak_membawa_kredensial(monkeypatch):
 requests=[];client=httpx.AsyncClient
 def route(request):
  requests.append(request);assert 'authorization' not in request.headers and 'cookie' not in request.headers
  return httpx.Response(302,headers={'Location':'https://other.example/secret'})
 monkeypatch.setattr(h.httpx,'AsyncClient',lambda **kw:client(transport=httpx.MockTransport(route),**kw))
 result=await h.baca('teraflow',1,'https://timbangan.example')
 assert result['status']=='unknown' and len(requests)==1

@pytest.mark.asyncio
async def test_produk_nonaktif_dan_registry_tidak_probe(monkeypatch):
 fn=AsyncMock();monkeypatch.setattr(h,'baca',fn)
 for connected,active in ((False,True),(True,False)):
  plan=dict(cakupan=dict(company_id=2,tersedia=connected),produk='',layanan=[dict(kode=k,aktif=active) for k in ('padiflow','teraflow')])
  result=await h.periksa(plan);assert all(s['status'] in ('unknown','inactive') for s in result['layanan'])
 fn.assert_not_called()
