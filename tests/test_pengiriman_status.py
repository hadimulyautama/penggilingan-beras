"""Kontrak baru ketat; tidak memakai akun, jaringan atau database operasional."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import pytest
from jsonschema import Draft202012Validator, FormatChecker
from app.web.internal_pengiriman_status import decode

def data():return dict(contract=1,tiket_id=7,kode='terverifikasi',alasan=None,perintah=[dict(id=1,kode='UJI',status='selesai',href='/barang-keluar/1')])

def test_kontrak_openapi_dan_pemisahan_status():
    root=Path(__file__).resolve().parents[1]
    spec=json.loads((root/'contracts/openapi/pengiriman-status-v1.json').read_text())
    assert spec['openapi']=='3.1.0'
    op=next(iter(spec['paths'].values()))['get']
    schema=op['responses']['200']['content']['application/json']['schema']
    v=Draft202012Validator(schema,format_checker=FormatChecker())
    for code,reason,rows in [('belum',None,[]),('tidak_pasti','tautan_ambigu',[]),('terverifikasi',None,data()['perintah']),('menunggu',None,[dict(id=1,kode='UJI',status='dimuat',href='/barang-keluar/1')])]:
        value={**data(), 'kode':code,'alasan':reason,'perintah':rows}
        assert decode(value,7)==value
        v.validate({**value,'checked_at':datetime.now(timezone.utc).isoformat()})
    assert set(spec['paths'])=={'/internal/pengiriman/v1/tiket/{tid}/status'}
    assert set(next(iter(spec['paths'].values())))=={'get'}

@pytest.mark.parametrize('patch',[
    dict(contract=True),dict(tiket_id=True),dict(tiket_id=8),dict(extra='rahasia'),
    dict(kode='belum'),dict(alasan='asing'),dict(kode='menunggu'),dict(kode='tidak_pasti',perintah=[]),
    dict(perintah=[dict(id=1,kode='UJI',status='selesai',href='https://lain/')]),
    dict(perintah=[dict(id=1,kode='UJI',status='batal',href='/barang-keluar/1')]),
    dict(perintah=[dict(id=1,kode='UJI',status='selesai',href='/barang-keluar/1',harga=500)]),
    dict(perintah=data()['perintah']*2),
])
def test_tolak_payload_rusak_dan_tautan_luar(patch):
    with pytest.raises(ValueError):decode({**deepcopy(data()),**patch},7)

@pytest.mark.asyncio
async def test_metadata_ruang_gagal_memberi_503_tanpa_payload_sukses(monkeypatch):
    import httpx
    from fastapi import FastAPI
    from hmu_identitas.ruang_data import RuangDataTidakCocok
    from app.web import internal_pengiriman_status as S
    async def tolak(*args):raise RuangDataTidakCocok('fixture')
    monkeypatch.setattr(S,'aktor',tolak)
    app=FastAPI();app.include_router(S.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://uji') as c:
        r=await c.get('/internal/pengiriman/v1/tiket/7/status',headers={'X-Operator-Akun':'1','X-Operator-Versi':'1'})
    assert r.status_code==503 and r.headers['cache-control']=='private, no-store'
    assert r.json()=={'code':'READ_UNAVAILABLE','message':'Status pengiriman belum dapat dibaca.'}

@pytest.mark.asyncio
@pytest.mark.parametrize('header,value',[('X-Operator-Akun','0'),('X-Operator-Akun','2147483648'),('X-Operator-Versi','0'),('X-Operator-Versi','2147483648')])
async def test_batas_identitas_sebelum_auth_db(monkeypatch,header,value):
    import httpx
    from fastapi import FastAPI
    from app.web import internal_pengiriman_status as S
    async def tidak_boleh(*args):raise AssertionError('Input tidak sah menyentuh auth DB')
    monkeypatch.setattr(S,'aktor',tidak_boleh)
    app=FastAPI();app.include_router(S.router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://uji') as c:
        r=await c.get('/internal/pengiriman/v1/tiket/7/status',headers={**{'X-Operator-Akun':'1','X-Operator-Versi':'1'},header:value})
    assert r.status_code==422

@pytest.mark.asyncio
@pytest.mark.parametrize('warehouse,expected',[(2,True),(1,False),(None,False)])
async def test_operator_gudang_dengan_pool_satu_koneksi(monkeypatch,warehouse,expected):
    """Helper gudang native harus bisa meminjam setelah auth melepas koneksi."""
    from types import SimpleNamespace
    from contextlib import asynccontextmanager
    from fastapi import HTTPException,Request
    from hmu_identitas.ruang_data import RuangData
    from hmu_identitas.model import Akun
    from app.web import api,internal_pengiriman_status as S
    held=0
    class DB:
        def get_bind(self):return SimpleNamespace(dialect=SimpleNamespace(name='postgresql'))
        async def execute(self,statement):
            return SimpleNamespace(scalars=lambda:SimpleNamespace(first=lambda:2))
        async def get(self,model,ident):
            if model is Akun:return SimpleNamespace(user_id=7,status='aktif',token_version=1)
            return SimpleNamespace(id=7,role='operator',default_warehouse_id=warehouse,status='aktif')
    @asynccontextmanager
    async def session():
        nonlocal held
        assert held==0,'Nested checkout would exhaust a one-connection pool'
        held+=1
        try:yield DB()
        finally:held-=1
    async def permitted(*args):pass
    room=RuangData(company_id=41,ruang_id='00000000-0000-4000-8000-000000000041',sesi_lama_sampai=0)
    monkeypatch.setattr(RuangData,'lingkungan',lambda **kw:room)
    monkeypatch.setattr(S,'_pastikan_token',lambda token:None)
    monkeypatch.setattr(S,'perusahaan_integrasi',permitted)
    monkeypatch.setattr(S,'_hak_operator_produk',permitted)
    monkeypatch.setattr(S,'SessionLocal',session)
    monkeypatch.setattr(api,'SessionLocal',session)
    request=Request({'type':'http','headers':[(b'x-hmu-company',b'41'),(b'x-hmu-ruang',room.ruang_id.encode())]})
    if expected:
        assert (await S.aktor(request,'fixture',7,1,None))[0]==7
    else:
        with pytest.raises(HTTPException) as exc:await S.aktor(request,'fixture',7,1,None)
        assert exc.value.status_code==403
    assert held==0
