import pytest
from app.web.pelanggan_rust import _pilihan
@pytest.mark.parametrize('data',[None,{},[{'value':'1','label':None}],[{'value':'1','label':'A'},{'value':'1','label':'B'}],[{'value':'-1','label':'A'}],[{'value':'1','label':'A','secret':True}],[{'value':'99999999999','label':'A'}]])
def test_invalid_reader_payload_fails_closed(data):
 with pytest.raises(ValueError):_pilihan(data)
def test_zero_rows_is_valid_and_names_are_preserved():
 assert _pilihan([])==[]
 rows=[{'value':'1','label':'<script> Aman & Anak'},{'value':'2','label':'字'}]
 assert _pilihan(rows)==rows

@pytest.mark.asyncio
@pytest.mark.parametrize('ready_after',[5,None])
async def test_cold_start_has_bounded_deadline_and_clean_fallback(monkeypatch,ready_after):
 import asyncio,httpx,time
 from types import SimpleNamespace
 from app.web import pelanggan_rust as reader
 from hmu_identitas import ruang_data
 clock=[0.0];child_env={};closed=[]
 class Binary:
  def __init__(self,*args):pass
  def is_file(self):return True
  def __str__(self):return '/fixture/binary'
 class Process:
  returncode=None
  def terminate(self):self.returncode=0
  def kill(self):self.returncode=-9
  async def wait(self):return self.returncode
 async def spawn(*args,env):child_env.update(env);return Process()
 async def sleep(delay):clock[0]+=delay
 class Client:
  def __init__(self,**kwargs):pass
  async def get(self,*args,**kwargs):
   clock[0]+=.01
   if ready_after is None or clock[0]<ready_after:raise httpx.ConnectError('fixture starting')
   return httpx.Response(200,json=dict(instance=child_env['PADIFLOW_RUST_INSTANCE'],contract=1,database='read-only-ready',framework='laravel-rust/0.2.0'))
  async def aclose(self):closed.append(True)
 monkeypatch.setenv('PADIFLOW_RUST_PELANGGAN','1');monkeypatch.setenv('PADIFLOW_RUST_PORT','19091')
 monkeypatch.setattr(ruang_data,'klaim_sesi',lambda:dict(company_id=41,ruang_id='00000000-0000-4000-8000-000000000041'))
 monkeypatch.setattr(reader,'Path',Binary);monkeypatch.setattr(reader,'_rahasia',lambda:'f'*64)
 monkeypatch.setattr(reader,'time',SimpleNamespace(monotonic=lambda:clock[0],time=time.time))
 monkeypatch.setattr(reader,'asyncio',SimpleNamespace(create_subprocess_exec=spawn,sleep=sleep,wait_for=asyncio.wait_for,TimeoutError=asyncio.TimeoutError))
 monkeypatch.setattr(reader,'httpx',SimpleNamespace(AsyncClient=Client,Limits=httpx.Limits,HTTPError=httpx.HTTPError))
 monkeypatch.setattr(reader,'_PROSES',None);monkeypatch.setattr(reader,'_KLIEN',None);monkeypatch.setattr(reader,'_KUNCI',None)
 await reader.mulai()
 if ready_after is None:assert reader._PROSES is None and closed
 else:assert reader._PROSES is not None and 5<=clock[0]<8
 assert clock[0]<8.2
 await reader.tutup()
