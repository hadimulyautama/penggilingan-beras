"""Kabar mengikuti tugas native; tidak menambah izin atau menggerakkan stok."""
import re
from types import SimpleNamespace
import pytest
from bs4 import BeautifulSoup
from sqlalchemy import select,func
from app.models import User,Notification,PermintaanPk,ActivityLog
from app.services import kabar
from tests.pg.test_kabar import orang,_tulis
from tests.pg.test_permintaan_pk import pabrik,_minta
from tests.pg.test_transfer_barang import lokasi,world,minta as minta_barang
from tests.pg.test_barang_keluar import gudang,_perintah,_pelanggan
from tests.pg.test_grup_keputusan_http import _klien
pytestmark=pytest.mark.asyncio


@pytest.mark.parametrize('jenis',['pk','barang','campuran'])
async def test_kabar_keluar_mengikuti_jenis_tugas_dan_pintu_native(pg,pabrik,gudang,jenis):
    from app.services import barang_keluar as bk
    customer=await _pelanggan(pg,'Penerima Kabar Uji')
    rows=[]
    if jenis!='barang':rows.append(bk.BarisPerintah(tipe='pk_langsung',milling_process_id=pabrik['lot_id'],berat_kg=1000))
    if jenis!='pk':rows.append(bk.BarisPerintah(tipe='finished_goods',sku_id=gudang['sku'],std_id=gudang['std'],jumlah_karung=20))
    async with pg() as db:
        result=await bk.buat_perintah(db,user=await db.get(User,pabrik['adm']),baris=rows,pelanggan_id=customer)
        nid=await db.scalar(select(Notification.id).where(Notification.table_name=='outgoing_records',Notification.record_id==result.rec.id))
        assert nid
        g1=await kabar.daftar(db,await db.get(User,pabrik['op1']))
        g2=await kabar.daftar(db,await db.get(User,pabrik['op2']))
        assert (nid in [x.id for x in g1])==(jenis!='barang')
        assert (nid in [x.id for x in g2])==(jenis!='pk')
        for uid in [pabrik['op1'],pabrik['op2']]:
            u=await db.get(User,uid)
            assert await kabar.jumlah_baru(db,u)==sum(x.baru for x in await kabar.daftar(db,u))
    async with await _klien(pg,pabrik['op1']) as c:
        c.follow_redirects=False
        r=await c.get('/kabar');token=re.search(r'name="_csrf" value="([^"]+)"',r.text)[1]
        response=await c.post(f'/kabar/{nid}/buka',data={'_csrf':token})
        if jenis=='barang':assert response.status_code==404
        else:
            assert response.status_code==303
            target=response.headers['location']
            assert target.startswith(f'/barang-keluar/{result.rec.id}/muatan?')
            assert (await c.get(target)).status_code==200
        # Izin Pengiriman tidak dilonggarkan untuk memperbaiki notifikasinya.
        assert (await c.get(f'/barang-keluar/{result.rec.id}')).status_code==403


async def test_transfer_barang_buka_dokumen_yang_ada_dan_company_diperiksa(pg,lokasi,monkeypatch):
    from hmu_identitas.ruang_data import RuangData
    from app.services.transfer_lokasi import daftar
    w=lokasi;rid=await minta_barang(pg,w,'barang',w['source'],5)
    async with pg() as db:
        n=await db.scalar(select(Notification).where(Notification.table_name=='permintaan_transfer_barang',Notification.record_id==rid))
        u=await db.get(User,w['user']);route=f'/transfer-bertahap?tab=permintaan&permintaan={-rid}'
        assert await kabar.tujuan(db,u,n)==route
        locations=await daftar(db);company=locations[w['target']]['company_id']
        with monkeypatch.context() as m:
            m.setattr(RuangData,'lingkungan',classmethod(lambda cls:SimpleNamespace(company_id=company)))
            assert await kabar.tujuan(db,u,n)==route
            m.setattr(RuangData,'lingkungan',classmethod(lambda cls:SimpleNamespace(company_id=company+10000)))
            assert await kabar.tujuan(db,u,n) is None
        nid=n.id
    async with await _klien(pg,w['user']) as c:
        c.follow_redirects=False
        r=await c.get('/kabar');token=re.search(r'name="_csrf" value="([^"]+)"',r.text)[1]
        r=await c.post(f'/kabar/{nid}/buka',data={'_csrf':token})
        assert r.status_code==303 and r.headers['location'].startswith(route)
        assert (await c.get(r.headers['location'])).status_code==200


@pytest.mark.parametrize('aksi',['setujui','tolak'])
async def test_keputusan_dan_kabar_gagal_rollback_bersama(pg,pabrik,monkeypatch,aksi):
    from app.services import permintaan_pk as svc
    r=await _minta(pg,pabrik['op2'])
    async def gagal(*a,**kw):raise RuntimeError('UJI kabar gagal')
    monkeypatch.setattr(svc,'_kabar',gagal)
    async with pg() as db:
        with pytest.raises(RuntimeError,match='UJI kabar gagal'):
            args=dict(user=await db.get(User,pabrik['adm']),permintaan_id=r.id)
            if aksi=='setujui':await svc.setujui(db,**args,tujuan='A',berat=1000)
            else:await svc.tolak(db,**args,sebab='UJI tolak')
    async with pg() as db:
        assert (await db.get(PermintaanPk,r.id)).status=='diminta'
        assert await db.scalar(select(func.count()).select_from(Notification).where(Notification.table_name=='permintaan_pk',Notification.record_id==r.id,Notification.target_role=='operator'))==0


async def test_pk_luar_tidak_menagih_verifikasi_harga_dan_arsip_tetap_utuh(pg,orang):
    from app.penggilingan.gudang2.service import create_pk_purchase
    async with pg() as db:
        result=await create_pk_purchase(db,user=await db.get(User,orang['admin']),nama_supplier='Pemasok Kabar',berat_kg=1234.56,jenis_pk='ks',no_polisi='B 1234 UJI')
        n=await db.scalar(select(Notification).where(Notification.table_name=='pk_purchase_batches',Notification.record_id==result.batch.id))
        assert 'verifikasi harga' not in n.pesan.lower() and '1.234,56 kg' in n.pesan
        # Pesan lama tidak ditulis ulang. Panduan konteks tidak menjadi tugas.
        n.pesan='Pesan historis: menunggu verifikasi harga';await db.commit()
        rows=await kabar.daftar(db,await db.get(User,orang['admin']));await kabar.lengkapi(db,rows)
        row=next(x for x in rows if x.id==n.id)
        assert row.pesan==n.pesan and 'tidak dikerjakan' in row.petunjuk


@pytest.mark.parametrize('size',[10,20,50,100])
async def test_ukuran_kabar_limit_server_total_filter_dan_kursor(pg,orang,size):
    for i in range(105):await _tulis(pg,tipe='dipilih' if i<103 else 'lain',untuk='admin',pesan=f'KABAR-UJI-{i}')
    # Isi yang diambil dari server tepat sebanyak pilihan, total tetap semua hasil.
    async with await _klien(pg,orang['admin']) as c:
        next_url=f'/kabar?batas={size}&jenis=dipilih';ids=[]
        while next_url:
            r=await c.get(next_url,headers={'X-Pindah':'1'});assert r.status_code==200
            dom=BeautifulSoup(r.text,'html.parser');root=dom.select_one('section.kb');rows=root.select('[data-kabar-id]')
            assert 0<len(rows)<=size and root['data-kabar-total']=='103'
            ids.extend(int(x['data-kabar-id']) for x in rows)
            more=root.select_one('[data-kb-older]');next_url=more['href'] if more else None
        assert len(ids)==103 and len(set(ids))==103 and ids==sorted(ids,reverse=True)
        r=await c.get('/kabar',headers={'X-Pindah':'1'});dom=BeautifulSoup(r.text,'html.parser')
        assert len(dom.select('[data-kabar-id]'))==20
        assert [o['value'] for o in dom.select('#kb-size option')]==['10','20','50','100']
        assert dom.select_one('[data-kb-size] [name=tab]') and not dom.select_one('[data-kb-size] [name=sebelum]')
        for n in ('1','30','60'):
            dom=BeautifulSoup((await c.get('/kabar?batas='+n,headers={'X-Pindah':'1'})).text,'html.parser')
            assert len(dom.select('[data-kabar-id]'))==20


async def test_limit_sql_mengikuti_ukuran_tanpa_mengambil_semua_arsip(pg,orang):
    from sqlalchemy import event
    for i in range(105):await _tulis(pg,tipe='uji_limit',untuk='admin',pesan=f'LIMIT-{i}')
    limits=[]
    def sql(conn,cursor,statement,parameters,context,executemany):
        if 'FROM notifications' in statement and 'ORDER BY notifications.created_at DESC' in statement:
            value=getattr(context.compiled.statement,'_limit_clause',None)
            name=context.compiled.bind_names.get(value) if value is not None else None
            limits.append(context.compiled_parameters[0].get(name) if name else None)
    engine=pg.kw['bind'].sync_engine;event.listen(engine,'before_cursor_execute',sql)
    try:
        async with await _klien(pg,orang['admin']) as c:
            for n in kabar.UKURAN_HALAMAN:
                before=len(limits)
                r=await c.get('/kabar?batas='+str(n),headers={'X-Pindah':'1'})
                assert r.status_code==200 and len(BeautifulSoup(r.text,'html.parser').select('[data-kabar-id]'))==n
                assert limits[before:]==[n]
    finally:event.remove(engine,'before_cursor_execute',sql)
