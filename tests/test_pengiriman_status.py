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
