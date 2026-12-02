"""Independent arithmetic worksheet: displayed preview vs committed native stock.

Expected numbers come from fixed physical quantities, not the correction plan.
All writes target the disposable PostgreSQL fixture and use native handlers.
"""
import json,os
from pathlib import Path
from decimal import Decimal as D
from urllib.parse import urlsplit,parse_qs
import pytest
from bs4 import BeautifulSoup
from sqlalchemy import select,func
from app.models import (User,Peristiwa,PackagingPurchase,ProductSku,KemasUlang,
    FinishedGoodsStock as FG,CustomerReturn,CustomerReturnItem,OutgoingItem,ByproductStock,ProyeksiPkMasukG2)
from app.services import koreksi_pembelian_karung as purchase_s,koreksi_kemas_ulang as repack_s,koreksi_packing as packing_s,kepemilikan as ownership
from app.penggilingan.inventory.packaging import hitung_stok_kemasan
from tests.pg.test_koreksi_persediaan import purchase,repack,sosoh,sosoh_jasa
from tests.pg.test_koreksi_packing import kasus
from tests.pg.test_koreksi_retur_pelanggan import received,asal,update_fixture_ticket
from tests.pg.test_kepemilikan_koreksi import world,create,body
from tests.pg.test_koreksi_pengiriman_selesai import gudang,completed,request as shipping_request,preview as shipping_preview,apply as shipping_apply,_stok
from tests.pg.test_barang_keluar import _klien
from tests.pg.test_koreksi_sesi_aman import cap as csrf_cap
from tests.pg.test_halaman_bertahap import _sidik
pytestmark=pytest.mark.asyncio

def idkg(value):
    return format(D(value),',.2f').replace(',','_').replace('.',',').replace('_','.')

def worksheet(name,rows):
    Path(os.environ['DETAIL_OUT'],name+'.json').write_text(json.dumps(dict(status='PASS',production=False,rows=rows),indent=2,default=str)+'\n')

async def http_preview(client,pg,url,values,*,open_path=None):
    page=await client.get(open_path or url);assert page.status_code==200
    key=BeautifulSoup(page.text,'html.parser').select_one('[name=kunci]')['value']
    form=dict(values,kunci=key,_csrf=csrf_cap(client))
    before=await _sidik(pg)
    preview=await client.post(url+'/periksa',data=form);assert preview.status_code==200,preview.text[:600]
    assert await _sidik(pg)==before,'Preview changed business rows or audit'
    doc=BeautifulSoup(preview.text,'html.parser');proof=doc.select_one('[name=dasar]')['value']
    return form,proof,doc

async def http_save(client,pg,url,form,proof):
    form=dict(form,dasar=proof,konfirmasi='ya')
    result=await client.post(url+'/simpan',data=form,follow_redirects=False);assert result.status_code==303,result.text
    eid=int(parse_qs(urlsplit(result.headers['location']).query)['tersimpan'][0])
    after=await _sidik(pg)
    again=await client.post(url+'/simpan',data=form,follow_redirects=False);assert again.status_code==303 and again.headers['location']==result.headers['location']
    assert await _sidik(pg)==after,'Exact retry duplicated a mutation or audit'
    return eid

@pytest.fixture(params=['purchase','repack'])
def inventory_case(request):
    return request.getfixturevalue(request.param)

async def test_inventory_display_and_native_balances_match_independent_math(pg,inventory_case):
    obj=inventory_case
    kind=obj['kind'];svc=purchase_s if kind=='pembelian-karung' else repack_s;rows=[]
    async with pg() as db:
        if svc is purchase_s:
            source=await db.get(PackagingPurchase,obj['id']);sku=None
            old_quantity=source.jumlah_lembar
        else:
            source=await db.get(FG,obj['source']);initial_mass=D(await db.scalar(select(func.sum(FG.berat_total_kg))))
            origin=await db.scalar(select(Peristiwa).where(Peristiwa.jenis==svc.ASAL));original_source=origin.muatan['sumber_sebelum']
            old_quantity=(await db.get(KemasUlang,obj['id'])).karung_baru
    url=f'/koreksi-persediaan/{kind}/{obj["id"]}'
    async with await _klien(pg,obj['uid'],'impact-inventory') as client:
      for i,n in enumerate((73,129,0) if svc is purchase_s else (1,2,0)):
        async with pg() as db:
            if svc is purchase_s:
                row=await db.get(PackagingPurchase,obj['id'])
                available=await hitung_stok_kemasan(db,row.packaging_material_id,row.package_size_id,row.brand_id,warehouse_id=getattr(row,'warehouse_id',None))
                expected_free=available+n-old_quantity
                expected=[f'Jumlah pembelian: {old_quantity} → {n} lembar',f'Saldo karung di lokasi asal: {available} → {expected_free} lembar']
            else:
                weight=D(n)*40;remainder=D(100)-weight if n else D(0)
                expected=[f'Karung hasil: {old_quantity} → {n}',f'Berat hasil: {idkg(D(old_quantity)*40)} → {idkg(weight)} kg',f'Sisa curah: {idkg(D(100)-D(old_quantity)*40)} → {idkg(remainder)} kg']
        form,proof,doc=await http_preview(client,pg,url,dict(aksi='batal' if not n else 'ubah',jumlah=str(n),alasan='Periksa hitungan independen pada fixture'))
        shown=[e.get_text(' ',strip=True) for e in doc.select('[aria-label="Dampak koreksi"] > ul > li')]
        assert shown[:len(expected)]==expected
        eid=await http_save(client,pg,url,form,proof)
        async with pg() as db:
            event=await db.get(Peristiwa,eid);assert event.muatan['dampak']==shown
            if svc is purchase_s:
                row=await db.get(PackagingPurchase,obj['id']);assert row.jumlah_lembar==n
                actual=await hitung_stok_kemasan(db,row.packaging_material_id,row.package_size_id,row.brand_id,warehouse_id=getattr(row,'warehouse_id',None))
                assert D(str(actual))==D(str(expected_free))
            else:
                row=await db.get(KemasUlang,obj['id']);assert row.karung_baru==n and D(row.berat_baru_kg)==weight and D(row.sisa_kg)==remainder
                assert D(await db.scalar(select(func.sum(FG.berat_total_kg))))==initial_mass
                if not n:
                    source=await db.get(FG,obj['source']);assert D(source.berat_total_kg)==D(original_source['berat_total_kg']) and source.jumlah_karung==original_source['jumlah_karung']
        rows.append(dict(quantity=n,displayed=shown,expected=expected,committed_matches=True,preview_readonly=True,retry_no_mutation=True));old_quantity=n
    worksheet('inventory-'+kind,rows)

async def test_manual_packing_display_matches_mass_empty_bags_and_unallocated_output(pg,kasus):
    obj=kasus;url=f'/koreksi-catatan/packing/{obj["id"]}';rows=[];old=10
    async with pg() as db:
        sku=await db.get(ProductSku,obj['sku']);initial_free=await hitung_stok_kemasan(db,sku.packaging_material_id,sku.package_size_id,sku.brand_id,warehouse_id=obj['warehouse'])
        from app.penggilingan.gudang2.models import PolishingOutputLog
        total=D(await db.scalar(select(func.sum(PolishingOutputLog.berat_kg)).where(PolishingOutputLog.polishing_process_id==obj['pid'],PolishingOutputLog.jenis=='medium')))
    async with await _klien(pg,obj['uid'],'impact-manual-packing') as client:
      for n in (7,11,0):
        form,proof,doc=await http_preview(client,pg,url,dict(aksi='batal' if not n else 'ubah',jumlah=str(n),alasan='Periksa neraca packing independen'),open_path=url+'/koreksi')
        pairs={dt.get_text(' ',strip=True):dt.find_next_sibling('dd').get_text(' ',strip=True) for dt in doc.select('[aria-label="Dampak koreksi packing"] dt')}
        expected_free=initial_free+10-n
        assert pairs['Karung']==f'{old} → {n}'
        assert pairs['Bobot']==f'{idkg(old*25)} → {idkg(n*25)} kg'
        before_free=initial_free+10-old
        assert pairs['Karung kosong pemilik di lokasi asal']==f'{before_free} → {expected_free} lembar'
        assert pairs['Hasil proses belum dialokasikan']==f'{idkg(total-old*25)} → {idkg(total-n*25)} kg'
        await http_save(client,pg,url,form,proof)
        async with pg() as db:
            row=await db.get(FG,obj['id']);assert row.jumlah_karung==n and D(row.berat_total_kg)==D(n)*25
            assert await hitung_stok_kemasan(db,sku.packaging_material_id,sku.package_size_id,sku.brand_id,warehouse_id=obj['warehouse'])==expected_free
        rows.append(dict(quantity=n,displayed=pairs,committed_matches=True));old=n
    worksheet('manual-packing',rows)

async def test_return_five_types_preview_matches_received_mass_and_never_rewrites_ticket(pg,received):
    obj=received;url=f'/koreksi-persediaan/retur-pelanggan/{obj["id"]}';old=D(250 if obj['kind']=='finished_goods' else 100);rows=[]
    async with await _klien(pg,obj['uid'],'impact-return') as client:
      for n in (('9','8','0') if obj['kind']=='finished_goods' else ('90.25','80.01','0')):
        kg=D(n)*25 if obj['kind']=='finished_goods' else D(n)
        if kg:await update_fixture_ticket(pg,obj,str(kg))
        async with pg() as db:
            item_before=(await db.get(OutgoingItem,obj['iid'])).berat_kg
            from sqlalchemy import text
            ticket_before=(await db.execute(text('SELECT timbang1_kg,timbang2_kg,berat_barang_kg FROM timbangan_transaksi WHERE id=:id'),{'id':obj['tiket'][0]})).one()
        form,proof,doc=await http_preview(client,pg,url,{'aksi':'batal' if not kg else 'ubah','jumlah_'+str(obj['item']):n,'catatan':'Hitungan retur fixture','alasan':'Periksa hitungan retur independen'})
        shown=doc.select_one('[aria-label="Dampak koreksi"] > ul > li').get_text(' ',strip=True)
        assert shown==f'Bobot rincian: {idkg(old)} → {idkg(kg)} kg'
        await http_save(client,pg,url,form,proof)
        async with pg() as db:
            receipt=await db.get(CustomerReturn,obj['id']);item=await db.get(CustomerReturnItem,obj['item']);assert D(receipt.berat_rincian_kg)==kg==D(item.berat_total_kg)
            assert (await db.get(OutgoingItem,obj['iid'])).berat_kg==item_before
            assert (await db.execute(text('SELECT timbang1_kg,timbang2_kg,berat_barang_kg FROM timbangan_transaksi WHERE id=:id'),{'id':obj['tiket'][0]})).one()==ticket_before
            if obj['kind']=='finished_goods':
                assert D(await db.scalar(select(func.sum(FG.berat_total_kg)).where(FG.source_type=='retur',FG.source_id==obj['id'])))==kg
            elif obj['kind']=='byproduct_curah':
                assert D(await db.scalar(select(func.sum(ByproductStock.berat_kg)).where(ByproductStock.source_type=='retur',ByproductStock.source_id==obj['id'])))==kg
            elif obj['kind']=='pk_g2':
                projection=await db.scalar(select(ProyeksiPkMasukG2))
                assert projection.status=='dibatalkan' if not kg else D(projection.berat_kg)==kg
        rows.append(dict(expected_kg=kg,displayed=shown,committed_matches=True,ticket_unchanged=True));old=kg
    worksheet('return-'+obj['kind'],rows)

async def test_completed_dispatch_preview_delta_matches_free_stock(pg,gudang):
    rid=await completed(pg,gudang);rows=[];old=D(500)
    for n in (17,23,16):
        req=await shipping_request(pg,rid,jumlah=n);before=await _sidik(pg)
        plan,proof=await shipping_preview(pg,rid,gudang['adm'],req)
        assert await _sidik(pg)==before
        kg=D(n)*25;assert D(str(plan['sumber'][0]['delta_kg']))==kg-old
        await shipping_apply(pg,rid,gudang['adm'],req,proof)
        assert D(str(await _stok(pg,gudang)))==D(10000)-kg
        async with pg() as db:assert D(await db.scalar(select(func.sum(OutgoingItem.berat_kg)).where(OutgoingItem.outgoing_record_id==rid)))==kg
        rows.append(dict(expected_sent_kg=kg,expected_free_kg=D(10000)-kg,preview_delta=plan['sumber'][0]['delta_kg'],committed_matches=True));old=kg
    worksheet('completed-dispatch',rows)

@pytest.mark.parametrize('kind',['barang','karung','broken','bekatul'])
async def test_ownership_preview_and_actual_owner_balances_match_fixed_arithmetic(pg,world,kind):
    w=world;ident=await create(pg,w,kind,400 if kind=='karung' else D('2000.25') if kind in ('broken','bekatul') else 40);rows=[]
    identity=dict(sku=w['sku'],std=None) if kind=='barang' else dict(material=w['material'],size=w['size'],brand=None) if kind=='karung' else dict(jenis=kind)
    pool='curah' if kind in ('broken','bekatul') else kind
    for n in ((300,425,0) if kind=='karung' else (D('1900.11'),D('2100.39'),D(0)) if pool=='curah' else (30,45,0)):
        req=await body(pg,w,ident,n);req.update(mode='batal' if not n else 'ubah',quantity=n if n else None)
        before=await _sidik(pg)
        async with pg() as db:pre=await ownership.inspect(db,user=await db.get(User,w['user']),ident=ident,req=req);await db.rollback()
        assert await _sidik(pg)==before
        if kind=='barang':expected={str(w['owners'][0]):dict(karung=100-n,kg=(100-n)*50),'None':dict(karung=20+n,kg=(20+n)*50)}
        elif kind=='karung':expected={'None':dict(lembar=1200-n),str(w['customers'][0]):dict(lembar=n)}
        else:expected={str(w['owners'][0]):dict(kg=D('5000.55')-n),'None':dict(kg=n)}
        for owner,values in expected.items():
            for key,value in values.items():assert D(str(pre['plan']['balances_after'][owner][key]))==D(value)
        req.update(review=pre['review'],confirm=True)
        async with pg() as db:await ownership.save(db,user=await db.get(User,w['user']),ident=ident,req=req);await db.commit()
        async with pg() as db:
            for owner,values in expected.items():
                actual=await ownership.balance(db,pool,identity,None if owner=='None' else int(owner))
                for key,value in values.items():assert D(str(actual[key]))==D(value)
        rows.append(dict(effective_quantity=n,expected=expected,committed_matches=True,preview_readonly=True))
    worksheet('ownership-'+kind,rows)
