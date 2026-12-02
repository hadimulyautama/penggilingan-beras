"""Pelanggan tujuan tidak bergantung pada pesanan yang sedang berjalan."""
from decimal import Decimal as D
import asyncio
import pytest
from sqlalchemy import select,func
from app.models import User,Pelanggan,Jasa,Peristiwa,FinishedGoodsStock
from app.services import kepemilikan_detail as s,kepemilikan as native,stok_pindah_fifo as fifo,kepemilikan_otomatis as auto
from tests.pg.test_kepemilikan_koreksi import world
from tests.pg.test_kepemilikan_detail import req
from tests.pg.test_stok_pindah_fifo import request as fifo_request
from tests.pg.test_kepemilikan_broken_otomatis import seed as auto_seed,body as auto_body
pytestmark=pytest.mark.asyncio

async def customer(db,name='Pelanggan tanpa pesanan'):
    p=Pelanggan(nama_pelanggan=name);db.add(p);await db.flush();return p

async def test_daftar_semua_pelanggan_tanpa_duplikasi_pesanan(pg,world):
    async with pg() as db:
        made=[await customer(db,f'Pilihan lengkap {i:02}') for i in range(45)]
        db.add_all([Jasa(kode='JAS-PILIHAN-1',pelanggan_id=made[0].id),Jasa(kode='JAS-PILIHAN-2',pelanggan_id=made[0].id),Jasa(kode='JAS-SELESAI',pelanggan_id=made[1].id,status='selesai')])
        inactive=await customer(db,'Pilihan lengkap nonaktif');inactive.status='nonaktif';await db.commit()
        u=await db.get(User,world['user']);pages=[await s.pelanggan(db,user=u,kind='barang',id=world['source'],q='Pilihan lengkap',page=n) for n in [1,2,3]]
        assert all(x['total']==45 for x in pages)
        values=[r['value'] for p in pages for r in p['items']]
        assert len(values)==len(set(values))==45
        assert set(values)=={'pelanggan:'+str(p.id) for p in made}
        assert not await db.scalar(select(Peristiwa.id))

@pytest.mark.parametrize('kind',['barang','curah','curah_barang'])
async def test_pratinjau_murni_dan_simpan_pelanggan_baru_atomik_idempoten(pg,world,kind):
    async with pg() as db:
        p=await customer(db);await db.commit();pid=p.id
        rid=world['source'] if kind=='barang' else world['broken']
        if kind=='curah_barang':
            base=await db.get(FinishedGoodsStock,world['source'])
            base.curah_kemas_ulang=True;base.jumlah_karung=0;await db.commit();rid=base.id
        identity=s.identity(await db.get(native.MODELS[kind],rid),kind)
        physical=await native.physical(db,kind,identity)
        body=await req(db,world,kind,rid,'pelanggan:'+str(pid),10)
        before=await db.scalar(select(func.count()).select_from(Jasa))
        checked=await s.periksa(db,user=await db.get(User,world['user']),kind=kind,id=rid,req=body)
        assert checked['plan']['target']['new_order'] and checked['plan']['target']['customer']==pid
        assert all(D(v)==0 for v in checked['plan']['parts'][0]['destination_before'].values())
        await db.commit()
        assert await db.scalar(select(func.count()).select_from(Jasa))==before
        assert not await db.scalar(select(Peristiwa.id))
    body.update(review=checked['review'],confirm=True)
    async with pg() as db:
        result=await s.simpan(db,user=await db.get(User,world['user']),kind=kind,id=rid,req=body);await db.commit()
        order=await db.scalar(select(Jasa).where(Jasa.pelanggan_id==pid))
        assert order and order.peristiwa_id==result['events'][0]
        event=await db.get(Peristiwa,result['events'][0]);assert event.muatan['customer']==order.id
        assert await native.physical(db,kind,identity)==physical
        again=await s.simpan(db,user=await db.get(User,world['user']),kind=kind,id=rid,req=body);await db.commit()
        assert again['retry'] and again['events']==result['events']
        assert await db.scalar(select(func.count()).select_from(Jasa).where(Jasa.pelanggan_id==pid))==1

async def test_pesanan_selesai_tidak_dibuka_kembali(pg,world):
    async with pg() as db:
        p=await customer(db);old=Jasa(kode='JAS-LAMA-TUTUP',pelanggan_id=p.id,status='selesai');db.add(old);await db.commit();pid=p.id;oldid=old.id
        body=await req(db,world,'barang',world['source'],'pelanggan:'+str(pid),1)
        checked=await s.periksa(db,user=await db.get(User,world['user']),kind='barang',id=world['source'],req=body);await db.rollback()
        body.update(review=checked['review'],confirm=True)
        await s.simpan(db,user=await db.get(User,world['user']),kind='barang',id=world['source'],req=body);await db.commit()
        assert (await db.get(Jasa,oldid)).status=='selesai'
        assert await db.scalar(select(func.count()).select_from(Jasa).where(Jasa.pelanggan_id==pid,Jasa.status=='berjalan'))==1

async def test_gagal_simpan_membatalkan_pesanan_baru_dan_stok(pg,world,monkeypatch):
    async with pg() as db:
        p=await customer(db);await db.commit();pid=p.id
        body=await req(db,world,'barang',world['source'],'pelanggan:'+str(pid),10)
        checked=await s.periksa(db,user=await db.get(User,world['user']),kind='barang',id=world['source'],req=body);await db.rollback()
        body.update(review=checked['review'],confirm=True)
        async def fail(*a,**k):raise native.InventoryError('Gagal fixture sesudah persiapan tujuan')
        monkeypatch.setattr(native,'initial',fail)
        with pytest.raises(native.InventoryError,match='fixture'):
            async with db.begin_nested():await s.simpan(db,user=await db.get(User,world['user']),kind='barang',id=world['source'],req=body)
        assert not await db.scalar(select(Jasa.id).where(Jasa.pelanggan_id==pid))
        assert (await db.get(FinishedGoodsStock,world['source'])).jumlah_karung==100
        assert not await db.scalar(select(Peristiwa.id))

@pytest.mark.parametrize('route',['fifo','otomatis'])
async def test_pelanggan_tanpa_pesanan_di_kedua_jalur_stok(pg,world,route):
    async with pg() as db:
        p=await customer(db);await db.commit();pid=p.id;u=await db.get(User,world['user'])
        if route=='fifo':
            selection=fifo.token(u,'beras_putih',world['owners'][0],sku=world['sku'],form='kemasan',wid=world['wh'])
            body=await fifo_request(db,u,selection,'pelanggan:'+str(pid),10)
        else:
            source=await auto_seed(pg,world)
            body=await auto_body(db,world,source,None,n='10.00');body['destination']='pelanggan:'+str(pid)
        checked=await (fifo.periksa(db,user=u,selection=selection,req=body) if route=='fifo' else auto.periksa(db,user=u,kind=auto.KIND,id=source,req=body));await db.rollback()
        body.update(review=checked['review'],confirm=True)
        result=await (fifo.simpan(db,user=await db.get(User,world['user']),selection=selection,req=body) if route=='fifo' else auto.simpan(db,user=await db.get(User,world['user']),kind=auto.KIND,id=source,req=body));await db.commit()
        order=await db.scalar(select(Jasa).where(Jasa.pelanggan_id==pid));assert order.peristiwa_id==result['events'][0]
        assert (await db.get(Peristiwa,result['events'][0])).muatan['customer']==order.id
        old=baseline_service('stok_pindah_fifo' if route=='fifo' else 'kepemilikan_otomatis')
        again=await (old.simpan(db,user=u,selection=selection,req=body) if route=='fifo' else old.simpan(db,user=u,kind=auto.KIND,id=source,req=body))
        assert again['retry'] and again['events']==result['events'];await db.commit()
        other=await customer(db,'Tujuan rollback belum disimpan');await db.commit();other_id=other.id
        if route=='fifo':pending=await fifo_request(db,u,selection,'pelanggan:'+str(other_id),1)
        else:
            pending=await auto_body(db,world,source,None,n='1.00');pending['destination']='pelanggan:'+str(other_id)
        snapshot=(list((await db.execute(select(FinishedGoodsStock.id,FinishedGoodsStock.jumlah_karung,FinishedGoodsStock.berat_total_kg).order_by(FinishedGoodsStock.id))).all()),
                  list((await db.execute(select(native.MODELS['curah'].id,native.MODELS['curah'].berat_kg).order_by(native.MODELS['curah'].id))).all()),
                  await db.scalar(select(func.count()).select_from(Peristiwa)))
        with pytest.raises(native.InventoryError):
            pending.update(confirm=True,review='not-a-valid-review')
            await (old.simpan(db,user=u,selection=selection,req=pending) if route=='fifo' else old.simpan(db,user=u,kind=auto.KIND,id=source,req=pending))
        await db.rollback()
        assert not await db.scalar(select(Jasa.id).where(Jasa.pelanggan_id==other_id))
        assert snapshot==(list((await db.execute(select(FinishedGoodsStock.id,FinishedGoodsStock.jumlah_karung,FinishedGoodsStock.berat_total_kg).order_by(FinishedGoodsStock.id))).all()),
                          list((await db.execute(select(native.MODELS['curah'].id,native.MODELS['curah'].berat_kg).order_by(native.MODELS['curah'].id))).all()),
                          await db.scalar(select(func.count()).select_from(Peristiwa)))

@pytest.mark.parametrize('change',['customer','order'])
async def test_tujuan_diperiksa_ulang_sebelum_dipakai(pg,world,change):
    from app.services import kepemilikan_tujuan as target
    async with pg() as db:
        u=await db.get(User,world['user']);jid=world['owners'][2];j=await db.get(Jasa,jid)
        src=dict(kind='barang',owner=world['owners'][0])
        plan=await target.rencana(db,u,src,'pelanggan:'+str(j.pelanggan_id))
        assert not plan['new_order'] and plan['owner']==jid
        if change=='customer':(await db.get(Pelanggan,j.pelanggan_id)).status='nonaktif'
        else:j.status='selesai'
        await db.commit()
        with pytest.raises(native.InventoryError,match='berubah'):await target.simpan(db,u,plan)
        await db.rollback();assert not await db.scalar(select(Peristiwa.id))

async def test_dua_sumber_ke_pelanggan_baru_tidak_menyimpan_review_basi(pg,world):
    async with pg() as db:
        p=await customer(db);await db.commit();pid=p.id;requests=[]
        for rid in [world['source'],world['other']]:
            body=await req(db,world,'barang',rid,'pelanggan:'+str(pid),10)
            checked=await s.periksa(db,user=await db.get(User,world['user']),kind='barang',id=rid,req=body)
            body.update(review=checked['review'],confirm=True);requests.append((rid,body))
        await db.rollback()
    async def save(item):
        rid,body=item
        async with pg() as db:
            try:
                await s.simpan(db,user=await db.get(User,world['user']),kind='barang',id=rid,req=body);await db.commit();return 'ok'
            except native.InventoryError:
                await db.rollback();return 'review_baru'
    assert sorted(await asyncio.gather(*(save(x) for x in requests)))==['ok','review_baru']
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(Jasa).where(Jasa.pelanggan_id==pid))==1
        assert await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis==s.OP))==1

async def test_nama_pelanggan_persen_dan_garis_bawah_literal(pg,world):
    async with pg() as db:
        exact=await customer(db,'Nama 100%_Uji');await customer(db,'Nama 100xxUji');await db.commit()
        rows=await s.pelanggan(db,user=await db.get(User,world['user']),kind='barang',id=world['source'],q='100%_Uji')
        assert rows['items']==[{'value':'pelanggan:'+str(exact.id),'label':'Nama 100%_Uji'}]

async def test_nama_sama_dibedakan_juga_di_pratinjau(pg,world):
    async with pg() as db:
        a=await customer(db,'Nama pelanggan sama');b=await customer(db,'Nama pelanggan sama');await db.commit()
        u=await db.get(User,world['user']);rows=await s.pelanggan(db,user=u,kind='barang',id=world['source'],q='Nama pelanggan sama')
        assert rows['total']==2 and {x['label'] for x in rows['items']}=={f'Nama pelanggan sama · pelanggan #{p.id}' for p in [a,b]}
        body=await req(db,world,'barang',world['source'],'pelanggan:'+str(b.id),1)
        plan=await s.periksa(db,user=u,kind='barang',id=world['source'],req=body)
        assert plan['plan']['to_label']==f'Nama pelanggan sama · pelanggan #{b.id}'

@pytest.mark.parametrize('kind,amount',[
    ('barang',10),('curah',10),('curah_barang',10),
    ('curah','0.01'),('curah','0.50'),('curah','1.00'),
    ('curah_barang','0.01'),('curah_barang','0.50'),('curah_barang','1.00')])
async def test_administrasi_baru_tidak_bisa_dibatalkan_dan_selesai_setelah_stok_habis(pg,world,kind,amount):
    from app.services import jasa
    async with pg() as db:
        p=await customer(db,'Pelanggan lifecycle');await db.commit();pid=p.id
        rid=world['source'] if kind=='barang' else world['broken']
        if kind=='curah_barang':
            row=await db.get(FinishedGoodsStock,world['source'])
            row.curah_kemas_ulang=True;row.jumlah_karung=0;await db.commit();rid=row.id
        body=await req(db,world,kind,rid,'pelanggan:'+str(pid),amount)
        checked=await s.periksa(db,user=await db.get(User,world['user']),kind=kind,id=rid,req=body)
        body.update(review=checked['review'],confirm=True)
        await s.simpan(db,user=await db.get(User,world['user']),kind=kind,id=rid,req=body);await db.commit()
        order=await db.scalar(select(Jasa).where(Jasa.pelanggan_id==pid));jid=order.id
        assert await jasa.pernah_ada_barang(db,jid)
        with pytest.raises(jasa.JasaError,match='sudah pernah menerima barang'):
            await jasa.batalkan_pesanan(db,user=await db.get(User,world['user']),jasa_id=jid,sebab='Fixture tidak boleh meninggalkan stok')
        await db.rollback()
        assert (await db.get(Jasa,jid)).status=='berjalan'
        assert not (await jasa.boleh_ditutup(db,jid))[0]
        target=await db.scalar(select(native.MODELS[kind]).where(native.MODELS[kind].jasa_id==jid))
        assert target is not None
        back=await req(db,world,kind,target.id,'pabrik',amount)
        reviewed=await s.periksa(db,user=await db.get(User,world['user']),kind=kind,id=target.id,req=back)
        back.update(review=reviewed['review'],confirm=True)
        await s.simpan(db,user=await db.get(User,world['user']),kind=kind,id=target.id,req=back);await db.commit()
        assert (await jasa.boleh_ditutup(db,jid))[0]
        await jasa.tutup_pesanan(db,user=await db.get(User,world['user']),jasa_id=jid)
        assert (await db.get(Jasa,jid)).status=='selesai'

async def test_cookie_perusahaan_lain_dan_peran_tidak_membuka_daftar_pelanggan(pg,world,monkeypatch):
    from tests.pg.test_ruang_perusahaan import siapkan,aktifkan,konfigurasi,B
    from hmu_identitas.ruang_data import pasang_pagar
    from hmu_identitas import token
    from tests.pg.test_riwayat_giling import _klien
    from app.web import security
    ruang=await siapkan(pg);await aktifkan(pg,ruang);konfigurasi(monkeypatch,ruang)
    async with pg() as db:pasang_pagar(db.bind,wajib=True)
    path=f'/api/stok-sumber/barang/{world["source"]}/pelanggan'
    async with await _klien(pg,peran='admin') as c:
        assert (await c.get(path)).status_code==200
        saved=c.cookies.get(security.NAMA_COOKIE);aid,versi=security.baca_token(saved)
        foreign=token.buat_token(security._kunci(),akun_id=aid,versi=versi,umur_detik=3600,
            ekstra={'company_id':ruang.company_id+1,'ruang_id':B})
        c.cookies.set(security.NAMA_COOKIE,foreign)
        denied=await c.get(path);assert denied.status_code in (401,403)
        assert 'Pelanggan B' not in denied.text
    async with await _klien(pg,peran='operator',gudang='Gudang 2') as c:
        assert (await c.get(path)).status_code==403


def baseline_detail():
    """Pinned old service for writer-off rollback; lifecycle guards stay on."""
    return baseline_service('kepemilikan_detail')


def baseline_service(name):
    import subprocess,types
    code=subprocess.check_output(['git','show',f'03055fefe0fe14753ac7ffdd3780c26395ecb2bf:app/services/{name}.py'])
    module=types.ModuleType('fixture_baseline_'+name)
    exec(compile(code,'baseline134/'+name+'.py','exec'),module.__dict__)
    if name!='kepemilikan_detail':module.detail=baseline_detail()
    return module


async def test_rollback_writer_lama_retry_koreksi_dan_batal_tetap_aman(pg,world):
    from tests.pg.test_kepemilikan_koreksi import change
    from app.services import jasa
    old=baseline_detail()
    async with pg() as db:
        p=await customer(db,'Pelanggan rollback');q=await customer(db,'Tujuan belum disimpan')
        await db.commit();pid=p.id;qid=q.id;u=await db.get(User,world['user'])
        body=await req(db,world,'barang',world['source'],'pelanggan:'+str(pid),10)
        pre=await s.periksa(db,user=u,kind='barang',id=world['source'],req=body)
        body.update(review=pre['review'],confirm=True)
        saved=await s.simpan(db,user=u,kind='barang',id=world['source'],req=body);await db.commit()
        jid=await db.scalar(select(Jasa.id).where(Jasa.pelanggan_id==pid))
        retry=await old.simpan(db,user=u,kind='barang',id=world['source'],req=body)
        assert retry['retry'] and retry['events']==saved['events'];await db.commit()
        pending=await req(db,world,'barang',world['source'],'pelanggan:'+str(qid),1)
        with pytest.raises(native.InventoryError):
            await old.simpan(db,user=u,kind='barang',id=world['source'],req={**pending,'confirm':True,'review':'stale-review'})
        await db.rollback()
        assert not await db.scalar(select(Jasa.id).where(Jasa.pelanggan_id==qid))
        assert (await db.get(FinishedGoodsStock,world['source'])).jumlah_karung==90
    event=saved['events'][0]
    await change(pg,world,event,5,customer=jid)
    async with pg() as db:
        assert not (await jasa.boleh_ditutup(db,jid))[0]
        with pytest.raises(jasa.JasaError):
            await jasa.batalkan_pesanan(db,user=await db.get(User,world['user']),jasa_id=jid,sebab='Fixture harus menolak')
        await db.rollback()
    await change(pg,world,event,mode='batal',quantity=None)
    async with pg() as db:
        assert (await jasa.boleh_ditutup(db,jid))[0]
        # Native correction restores through traced rows, not by rewriting
        # the historical source row. Check the owner's complete stock pool.
        assert await db.scalar(select(func.sum(FinishedGoodsStock.jumlah_karung)).where(
            FinishedGoodsStock.jasa_id==world['owners'][0],FinishedGoodsStock.product_sku_id==world['sku']))==100
        assert await db.scalar(select(func.sum(FinishedGoodsStock.berat_total_kg)).where(
            FinishedGoodsStock.jasa_id==world['owners'][0],FinishedGoodsStock.product_sku_id==world['sku']))==5000
