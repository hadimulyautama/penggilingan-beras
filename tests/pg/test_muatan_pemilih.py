"""Pemilih GET terpisah: kelompok utuh, LIMIT server dan editor native."""
import json,os,time,statistics
from pathlib import Path
import pytest
from bs4 import BeautifulSoup
from sqlalchemy import event,select
from app.models import OutgoingRecord
from tests.pg.test_barang_keluar import gudang,_perintah,_klien,_stok
from tests.pg.test_kiriman_pelanggan import _data,_buat
from tests.pg.test_halaman_bertahap import _sidik
pytestmark=pytest.mark.asyncio

async def seed(pg,g,n=25):
    ids=[]
    for i in range(n):ids.append((await _perintah(pg,g,karung=1,pembeli=f'UJI Muatan {i:03}')).rec.id)
    shared=await _buat(pg,g,await _data(pg,g,(4,3)))
    return ids,shared

def soup(response):
    assert response.status_code==200
    return BeautifulSoup(response.text,'html.parser')

def ids(doc):return [int(r['data-dl-row']) for r in doc.select('[data-dl-row]')]

async def test_limit_search_group_and_legacy_contract(pg,gudang,monkeypatch):
    singles,shared=await seed(pg,gudang);expected=[shared[-1].rec.id,*reversed(singles)]
    from app.web import muatan
    original=muatan.papan
    async def forbidden(*a,**k):raise AssertionError('Pemilih tidak boleh memuat editor/stock')
    before=await _sidik(pg);stock=await _stok(pg,gudang)
    async with await _klien(pg,gudang['op'],'pemilih-http',mode='operator') as c:
        monkeypatch.setattr(muatan,'papan',forbidden)
        for size,want in [('10',10),('20',20),('50',26),('100',26),('0',20),('999999',20),('bad',20)]:
            d=soup(await c.get('/muatan',params={'batas':size}));assert ids(d)==expected[:want]
            assert d.select_one('[data-daftar-page]')['data-dl-total']=='26'
            assert not d.select_one('#lembar-awal') and not d.select_one('[data-editor-perintah]')
            assert [o['value'] for o in d.select('[data-dl-size-form] option')]==['10','20','50','100']
        d=soup(await c.get('/muatan?batas=10&halaman=2'));assert ids(d)==expected[10:20]
        d=soup(await c.get('/muatan?cari=Penerima+A&batas=10'));assert ids(d)==[shared[-1].rec.id]
        assert 'Penerima A' in d.select_one('[data-dl-row]').text and 'Penerima B' in d.select_one('[data-dl-row]').text
        d=soup(await c.get('/muatan?cari=UJI+Muatan+000'));assert ids(d)==[singles[0]]
        d=soup(await c.get('/muatan?cari=%25_no_match'));assert not ids(d) and d.select_one('[data-dl-empty]')
        monkeypatch.setattr(muatan,'papan',original)
        api=await c.get('/api/actions/papan-selesai-muat',params={'perintah':shared[0].rec.id});assert api.status_code==200
        direct=soup(await c.get('/muatan',params={'perintah':shared[0].rec.id}))
        assert json.loads(direct.select_one('#lembar-awal').text)==api.json()
        recovery=soup(await c.get('/muatan?pulihkan=1'));assert len(json.loads(recovery.select_one('#lembar-awal').text)['kiriman'])==26
        old=soup(await c.get('/muatan?item=1'));assert old.select_one('#lembar-awal')
    # Login account creation is outside business fingerprint; stock and rows unchanged.
    after=await _sidik(pg)
    assert all(before[k]==after[k] for k in before if k not in ('produksi_akun',))
    assert await _stok(pg,gudang)==stock

async def test_same_fixture_profile(pg,gudang):
    await seed(pg,gudang);queries=[];profiles=[];engine=pg.kw['bind'].sync_engine
    def before(conn,cursor,statement,params,ctx,many):ctx.measure=time.perf_counter()
    def after(conn,cursor,statement,params,ctx,many):queries.append((statement,(time.perf_counter()-ctx.measure)*1000))
    async with await _klien(pg,gudang['op'],'pemilih-profile',mode='operator') as c:
        event.listen(engine,'before_cursor_execute',before);event.listen(engine,'after_cursor_execute',after)
        try:
            for path in ('/muatan?pulihkan=1','/muatan','/muatan?perintah=26'):
                samples=[]
                for _ in range(3):
                    queries.clear();t=time.perf_counter();d=soup(await c.get(path));elapsed=(time.perf_counter()-t)*1000
                    samples.append(dict(http_ms=elapsed,sql_count=len(queries),cursor_sql_ms=sum(x[1] for x in queries),bytes=len(str(d).encode()),groups=len(ids(d)) if ids(d) else len(json.loads(d.select_one('#lembar-awal').text)['kiriman'])))
                profiles.append(dict(path=path,samples=samples))
        finally:event.remove(engine,'before_cursor_execute',before);event.remove(engine,'after_cursor_execute',after)
    assert max(s['sql_count'] for s in profiles[1]['samples'])<min(s['sql_count'] for s in profiles[0]['samples'])-200
    Path(os.environ['PHASE_OUT'],'profile.json').write_text(json.dumps(dict(fixture_groups=26,measurements=profiles,fixture_only=True,no_p95_claim=True),indent=2))
