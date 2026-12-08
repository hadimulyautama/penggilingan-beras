import pytest
from types import SimpleNamespace
from app.web import pelanggan_rust as reader

@pytest.mark.parametrize('value', [None, {}, [{'value':'1','label':'A','warehouse_id':1}],
    [{'value':True,'label':'A','warehouse_id':1}], [{'value':1,'label':'A','warehouse_id':None}],
    [{'value':1,'label':'A','warehouse_id':1,'secret':'x'}],
    [{'value':2,'label':'A','warehouse_id':1},{'value':1,'label':'B','warehouse_id':2}],
    [{'value':1,'label':'A','warehouse_id':1},{'value':1,'label':'B','warehouse_id':2}]])
def test_payload_tidak_sah_kembali_ke_native(value):
    with pytest.raises(ValueError): reader._lini(value)

def test_value_integer_nama_sama_tetap_berbeda():
    rows=[dict(value=1,label='Sama <&>',warehouse_id=1),dict(value=2,label='Sama <&>',warehouse_id=2)]
    assert reader._lini(rows)==rows and reader._lini([])==[]

@pytest.mark.asyncio
@pytest.mark.parametrize('status,payload,expected', [(200,[],[]),(503,{},None),(200,[{'value':1}],None)])
async def test_header_jenis_terikat_capability(monkeypatch,status,payload,expected):
    import httpx,json,base64
    from hmu_identitas import ruang_data
    monkeypatch.setenv('PADIFLOW_RUST_PELANGGAN','1');monkeypatch.setenv('PADIFLOW_RUST_LINI','1')
    monkeypatch.setattr(ruang_data,'klaim_sesi',lambda:dict(company_id=41,ruang_id='scope'))
    monkeypatch.setattr(reader,'_PROSES',SimpleNamespace(returncode=None));monkeypatch.setattr(reader,'_KUNCI',b'f'*64)
    def handler(req):
        proof=json.loads(base64.urlsafe_b64decode(req.headers['x-reader-proof']+'=='))
        assert proof['path']=='/api/actions/lini-produksi?jenis=penggilingan'
        assert proof['ability']=='lini-produksi:baca' and req.headers['x-reader-jenis']=='penggilingan'
        return httpx.Response(status,json=payload)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler),base_url='http://uji') as c:
        monkeypatch.setattr(reader,'_KLIEN',c)
        assert await reader.baca_lini(SimpleNamespace(id=2),'penggilingan')==expected

@pytest.mark.asyncio
async def test_jenis_kustom_dan_flag_off_tidak_mematikan_pembaca_lain(monkeypatch):
    monkeypatch.setenv('PADIFLOW_RUST_LINI','0');monkeypatch.setenv('PADIFLOW_RUST_PELANGGAN','1')
    assert reader._aktif()
    assert await reader.baca_lini(SimpleNamespace(id=2),'penggilingan') is None
    monkeypatch.setenv('PADIFLOW_RUST_LINI','1')
    assert await reader.baca_lini(SimpleNamespace(id=2),'jenis_baru') is None
