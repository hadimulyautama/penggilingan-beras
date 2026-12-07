import pytest
from types import SimpleNamespace
from app.web import pelanggan_rust as reader

@pytest.mark.parametrize('value', [None, [], {}, {'pemasok': []},
    dict(pemasok=[], pelanggan=[], silo=[], pengering=[], secret='x'),
    dict(pemasok=[], pelanggan=[], silo=None, pengering=[]),
    dict(pemasok=[], pelanggan=[], silo=[12], pengering=[])])
def test_kontrak_rusak_tidak_menjadi_daftar_kosong(value):
    with pytest.raises(ValueError):
        reader._acuan(value)

def test_nama_tetap_utuh_dan_daftar_kosong_sah():
    value = dict(pemasok=['<script> & 字'], pelanggan=['Sama', 'Sama'], silo=[], pengering=[])
    assert reader._acuan(value) == value

@pytest.mark.asyncio
@pytest.mark.parametrize('status,payload,expected', [
    (200, dict(pemasok=[], pelanggan=[], silo=[], pengering=[]), True),
    (200, {}, False), (403, {}, False), (503, {}, False)])
async def test_adapter_memakai_proof_khusus_dan_fallback_utuh(monkeypatch, status, payload, expected):
    import httpx, json, base64
    from hmu_identitas import ruang_data
    monkeypatch.setenv('PADIFLOW_RUST_PELANGGAN', '1')
    monkeypatch.setenv('PADIFLOW_RUST_ACUAN', '1')
    monkeypatch.setattr(ruang_data, 'klaim_sesi', lambda: dict(company_id=41, ruang_id='r'))
    monkeypatch.setattr(reader, '_PROSES', SimpleNamespace(returncode=None))
    monkeypatch.setattr(reader, '_KUNCI', b'f'*64)
    def handler(request):
        assert request.url.path == '/api/v1/acuan'
        proof = json.loads(base64.urlsafe_b64decode(request.headers['x-reader-proof']+'=='))
        assert proof['path'] == '/api/acuan' and proof['ability'] == 'acuan:baca'
        assert proof['actor'] == 2  # Operator juga berhak; bukan izin finansial.
        return httpx.Response(status, json=payload)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url='http://uji') as client:
        monkeypatch.setattr(reader, '_KLIEN', client)
        result = await reader.baca_acuan(SimpleNamespace(id=2))
    assert (result is not None) == expected

@pytest.mark.asyncio
async def test_saklar_acuan_tidak_mematikan_pelanggan(monkeypatch):
    monkeypatch.setenv('PADIFLOW_RUST_ACUAN', '0')
    monkeypatch.setenv('PADIFLOW_RUST_PELANGGAN', '1')
    assert reader._aktif()
    assert await reader.baca_acuan(SimpleNamespace(id=1)) is None
