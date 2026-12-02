"""Native FG correction, origin/replay/locks and mass/packaging conservation."""
import asyncio
from decimal import Decimal as D
from unittest.mock import AsyncMock
import pytest
from sqlalchemy import select, func
from bs4 import BeautifulSoup
from app.models import (User, FinishedGoodsStock as FG, Peristiwa, ProductSku,
    ActivityLog, PackagingPurchase, PolishingProcess, ProduksiAkun)
from app.services import koreksi_packing as s
from app.services.koreksi_pengiriman import cap
from app.penggilingan.inventory import finished_goods as fg
from app.penggilingan.inventory.packaging import hitung_stok_kemasan
from tests.pg.test_stok_produk import sosoh
from tests.pg.test_riwayat_giling import _klien
from tests.pg.test_halaman_bertahap import _sidik
from tests.pg.test_koreksi_sesi_aman import cap as csrf_cap

pytestmark=pytest.mark.asyncio

@pytest.fixture
async def kasus(pg,sosoh):
    async with pg() as db:
        operator=await db.get(User,sosoh['user'])
        from app.penggilingan.inventory.packaging import beli_kemasan
        await beli_kemasan(db,user=operator,material_kode='biasa',ukuran=25,jumlah=100,brand_nama='polos')
        await fg.catat_packing(db,user=operator,kode_pol=sosoh['kode'],kategori='beras_putih',grade='medium',brand_nama='polos',material_kode='biasa',ukuran=25,jumlah_karung=10)
        row=await db.scalar(select(FG));sku=await db.get(ProductSku,row.product_sku_id)
        admin=User(nama='Admin koreksi packing',role='admin',status='aktif',default_warehouse_id=operator.default_warehouse_id)
        db.add(admin);await db.flush()
        await db.commit()
        return dict(id=row.id,uid=admin.id,pid=sosoh['proses_id'],sku=sku.id,warehouse=row.warehouse_id)

async def plan(pg,k,qty='8',aksi='ubah',alasan='Membetulkan salah input fixture'):
    req=dict(aksi=aksi,jumlah=qty,alasan=alasan)
    async with pg() as db:return req,await s.rencana(db,k['id'],await db.get(User,k['uid']),req)

async def save(pg,k,req,p,key):
    async with pg() as db:
        e=await s.simpan(db,k['id'],await db.get(User,k['uid']),req,dasar=cap(p),kunci=key)
        await db.commit();return e.id

async def test_dua_koreksi_batal_dan_replay_menjaga_neraca(pg,kasus):
    k=kasus
    async with pg() as db:
        row=await db.get(FG,k['id']);sku=await db.get(ProductSku,k['sku'])
        before=await hitung_stok_kemasan(db,sku.packaging_material_id,sku.package_size_id,sku.brand_id,warehouse_id=k['warehouse'])
        origin=await db.scalar(select(Peristiwa).where(Peristiwa.jenis==s.ASAL))
        original=dict(origin.muatan)
    for i,n in enumerate(('8','6','0')):
        req,p=await plan(pg,k,n,'batal' if n=='0' else 'ubah')
        e=await save(pg,k,req,p,f'packing-native-{i:016d}')
        assert await save(pg,k,req,p,f'packing-native-{i:016d}')==e
        async with pg() as db:
            row=await db.get(FG,k['id'])
            assert row.jumlah_karung==int(n) and D(row.berat_total_kg)==D(n)*25
            assert await hitung_stok_kemasan(db,sku.packaging_material_id,sku.package_size_id,sku.brand_id,warehouse_id=k['warehouse'])==before+10-int(n)
    async with pg() as db:
        assert (await db.get(Peristiwa,origin.id)).muatan==original
        assert await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis==s.KOREKSI))==3
        assert await db.scalar(select(func.count()).select_from(ActivityLog).where(ActivityLog.aksi==s.KOREKSI))==3
        row=await db.get(FG,k['id']);assert await s.batal_sah(db,[row])=={row.id}
        from app.penggilingan.gudang2.polishing import alasan_koreksi_hasil
        assert await alasan_koreksi_hasil(db,k['pid']) is None
        from app.services.penghalang_koreksi import daftar
        assert not await daftar(db,'sosoh',k['pid'])
    with pytest.raises(ValueError,match='sudah dibatalkan'):await plan(pg,k,'1')

@pytest.mark.parametrize('qty',['-1','0','1.5','NaN','Infinity','1e999','wat','8.001'])
async def test_angka_tidak_sah_tanpa_mutasi(pg,kasus,qty):
    before=await _sidik(pg)
    with pytest.raises(ValueError):await plan(pg,kasus,qty)
    assert await _sidik(pg)==before

async def test_kenaikan_bahan_dan_karung_diperiksa_lagi(pg,kasus):
    with pytest.raises(ValueError,match='sisa hasil'):await plan(pg,kasus,'1000')
    req,p=await plan(pg,kasus,'11')
    async with pg() as db:
        sku=await db.get(ProductSku,kasus['sku'])
        # Existing purchases are reduced only in this disposable fixture.
        for r in await db.scalars(select(PackagingPurchase).where(PackagingPurchase.package_size_id==sku.package_size_id,PackagingPurchase.packaging_material_id==sku.packaging_material_id)):
            r.jumlah_lembar=0
        await db.commit()
    before=await _sidik(pg)
    with pytest.raises(ValueError,match='Karung kosong'):await save(pg,kasus,req,p,'packing-change-0000000000000000')
    assert await _sidik(pg)==before

async def test_stale_dua_tab_dan_kunci_beda_payload(pg,kasus):
    a,p=await plan(pg,kasus,'8');b,q=await plan(pg,kasus,'7')
    await save(pg,kasus,a,p,'packing-tab-a-0000000000000000')
    with pytest.raises(ValueError,match='berubah'):await save(pg,kasus,b,q,'packing-tab-b-0000000000000000')
    with pytest.raises(ValueError,match='isian berbeda'):await save(pg,kasus,b,q,'packing-tab-a-0000000000000000')

async def test_konkurensi_kiriman_identik_satu_event(pg,kasus):
    req,p=await plan(pg,kasus,'8')
    results=await asyncio.gather(*(save(pg,kasus,req,p,'packing-concurrent-000000000000') for _ in range(2)))
    assert len(set(results))==1

async def test_fault_setelah_event_rollback_seluruhnya(pg,kasus,monkeypatch):
    req,p=await plan(pg,kasus,'8');before=await _sidik(pg)
    monkeypatch.setattr(s,'log_activity',AsyncMock(side_effect=RuntimeError('fixture fault')))
    with pytest.raises(RuntimeError,match='fixture fault'):await save(pg,kasus,req,p,'packing-fault-0000000000000000')
    assert await _sidik(pg)==before

async def test_zero_tanpa_event_batal_tidak_membuka_guard(pg,kasus):
    async with pg() as db:
        row=await db.get(FG,kasus['id']);row.jumlah_karung=0;row.berat_total_kg=0;await db.commit()
        assert not await s.batal_sah(db,[row])
        from app.penggilingan.gudang2.polishing import alasan_koreksi_hasil
        assert await alasan_koreksi_hasil(db,kasus['pid'])
    with pytest.raises(ValueError,match='berubah'):await plan(pg,kasus,'8')

async def test_http_preview_csrf_simpan_prg_dan_role(pg,kasus):
    async with await _klien(pg,peran='admin') as c:
        url=f'/koreksi-catatan/packing/{kasus["id"]}'
        before=await _sidik(pg)
        r=await c.get(url+'/koreksi');assert r.status_code==200
        soup=BeautifulSoup(r.text,'html.parser');key=soup.select_one('[name=kunci]')['value']
        assert await _sidik(pg)==before
        data=dict(aksi='ubah',jumlah='8',alasan='Koreksi lewat form native',kunci=key,_csrf=csrf_cap(c))
        assert (await c.post(url+'/periksa',data={k:v for k,v in data.items() if k!='_csrf'})).status_code==403
        p=await c.post(url+'/periksa',data=data);assert p.status_code==200,p.text[:200]
        assert await _sidik(pg)==before
        doc=BeautifulSoup(p.text,'html.parser');data['dasar']=doc.select_one('[name=dasar]')['value'];data['konfirmasi']='ya'
        ok=await c.post(url+'/simpan',data=data,follow_redirects=False);assert ok.status_code==303,ok.text[:200]
        assert (await c.get(ok.headers['location'])).status_code==200
        after=await _sidik(pg)
        assert (await c.post(url+'/simpan',data=data,follow_redirects=False)).status_code==303
        assert await _sidik(pg)==after
    async with await _klien(pg,peran='operator',gudang='Gudang 2') as c:
        assert (await c.get(url+'/koreksi')).status_code==403
        assert (await c.post(url+'/periksa',data=dict(data,_csrf=csrf_cap(c)))).status_code==403

async def test_log_aksi_null_menahan_aba(pg,kasus):
    from app.services.activity_log import log_activity
    async with pg() as db:
        await log_activity(db,table_name=FG.__tablename__,record_id=kasus['id'],action='UPDATE',changed_by=kasus['uid'],new_value='dipakai lalu dipulihkan')
        await db.commit()
    with pytest.raises(ValueError,match='perubahan lain'):await plan(pg,kasus,'8')

async def test_post_missing_receipt_dan_noop(pg,kasus):
    async with await _klien(pg,peran='admin') as c:
        for action in ('periksa','simpan'):
            r=await c.post('/koreksi-catatan/packing/2147483647/'+action,data=dict(aksi='ubah',jumlah='8',alasan='Koreksi fixture',kunci='packing-missing-00000000000000',konfirmasi='ya',_csrf=csrf_cap(c)))
            assert r.status_code==404
        assert (await c.get(f'/koreksi-catatan/packing/{kasus["id"]}/koreksi?tersimpan=1234567')).status_code==404
    with pytest.raises(ValueError,match='Tidak ada perubahan'):await plan(pg,kasus,'10')

async def test_curah_dua_desimal_dan_batal_tidak_mengembalikan_karung(pg,kasus):
    k=dict(kasus)
    async with pg() as db:
        pr=await db.get(PolishingProcess,k['pid'])
        await fg.catat_curah(db,user=await db.get(User,k['uid']),kode_pol=pr.kode_proses,jenis='medium')
        row=await db.scalar(select(FG).where(FG.curah_kemas_ulang.is_(True)))
        k['id']=row.id
        sku=await db.get(ProductSku,k['sku'])
        before=await hitung_stok_kemasan(db,sku.packaging_material_id,sku.package_size_id,sku.brand_id,warehouse_id=k['warehouse'])
    for i,qty in enumerate(('8000.25','7999.99','0')):
        req,p=await plan(pg,k,qty,'batal' if qty=='0' else 'ubah')
        assert p['dampak']['karung_kosong_sebelum']==p['dampak']['karung_kosong_sesudah']
        await save(pg,k,req,p,f'curah-native-{i:016d}')
        async with pg() as db:
            row=await db.get(FG,k['id']);assert row.jumlah_karung==0 and D(row.berat_total_kg)==D(qty)
            assert await hitung_stok_kemasan(db,sku.packaging_material_id,sku.package_size_id,sku.brand_id,warehouse_id=k['warehouse'])==before

@pytest.mark.parametrize('kind',['perintah','kemas-ulang','kepemilikan','transfer','silo'])
async def test_native_pemakaian_hilir_menahan_save_setelah_preview(pg,kasus,kind):
    k=kasus;req,p=await plan(pg,k,'8')
    async with pg() as db:
        u=await db.get(User,k['uid']);row=await db.get(FG,k['id']);pr=await db.get(PolishingProcess,k['pid'])
        if kind=='perintah':
            from tests.pg.kontak import pelanggan_kledo
            from app.services import barang_keluar as bk
            pel=pelanggan_kledo(nama_pelanggan='Pelanggan fixture');db.add(pel);await db.flush()
            await bk.buat_perintah(db,user=u,pelanggan_id=pel.id,baris=[bk.BarisPerintah(tipe='finished_goods',sku_id=row.product_sku_id,std_id=row.rice_quality_standard_id,jumlah_karung=1)])
        elif kind=='kemas-ulang':
            from app.services import kemas_ulang
            opts=await kemas_ulang.pilihan(db,k['sku'],row.rice_quality_standard_id,None,u.id)
            o=next(x for x in opts if x['id']==row.id)
            from app.models import Brand
            sku=await db.get(ProductSku,row.product_sku_id);brand=await db.get(Brand,sku.brand_id)
            await kemas_ulang.simpan(db,user=u,sumber_id=row.id,kunci=o['kunci'],jumlah_asal=1,material='biasa',ukuran=25,merk=brand.nama,jumlah_baru=1)
        elif kind=='kepemilikan':
            from app.services import kepemilikan
            from app.models import Jasa
            from tests.pg.kontak import pelanggan_kledo
            pel=pelanggan_kledo(nama_pelanggan='Pemilik baru fixture');db.add(pel);await db.flush()
            j=Jasa(kode='JAS-PACK-UJI',pelanggan_id=pel.id,status='berjalan');db.add(j);await db.flush()
            await kepemilikan.initial(db,user=u,kind='barang',identity={'sku':row.product_sku_id,'std':row.rice_quality_standard_id},owners=[None],amount=D(1),customer=j.id,source_ids=[row.id],from_detail=True)
        elif kind=='transfer':
            from app.services import transfer_barang
            from app.models import Warehouse
            wh=await db.scalar(select(Warehouse).where(Warehouse.id!=k['warehouse'],Warehouse.aktif.is_(True)))
            if not wh:
                wh=Warehouse(nama_gudang='Gudang tujuan fixture',kode_fungsi='g1');db.add(wh);await db.flush()
            from hmu_core.organisasi import Perusahaan,LokasiPabrik,PenempatanGudang
            co=Perusahaan(kode='PACK-TRANSFER',nama='Perusahaan fixture');db.add(co);await db.flush()
            site=LokasiPabrik(company_id=co.id,kode='PACK-SITE',nama='Pabrik fixture');db.add(site);await db.flush()
            db.add_all([PenempatanGudang(warehouse_id=wid,company_id=co.id,lokasi_pabrik_id=site.id) for wid in (k['warehouse'],wh.id)]);await db.flush()
            await transfer_barang.minta(db,user=u,jenis='barang',id=str(row.id),tujuan_id=wh.id,jumlah=1,kunci_kiriman='packing-transfer-fixture',kabari=False)
        else:
            from app.models import Silo
            from app.penggilingan.gudang2.service import masukkan_beras_ke_silo
            silo=Silo(nama_silo='Koreksi tujuan',warehouse_id=k['warehouse'],jenis_isi='beras',status='kosong');db.add(silo);await db.flush();await db.commit()
            await masukkan_beras_ke_silo(db,user=u,jenis='medium',kode_pol=pr.kode_proses,nama_silo='Koreksi tujuan',berat_kg=100)
    before=await _sidik(pg)
    with pytest.raises(ValueError):await save(pg,k,req,p,'packing-downstream-0000000000')
    assert await _sidik(pg)==before

async def test_pool_riwayat_ownership_aba_tetap_ditolak(pg,kasus):
    # Native event shape, with values restored: guards must inspect immutable
    # history, not only a byte-equal stock snapshot.
    from app.services.peristiwa import catat
    from app.services.kepemilikan import AWAL
    async with pg() as db:
        row=await db.get(FG,kasus['id'])
        await catat(db,jenis=AWAL,pelaku_id=kasus['uid'],kunci_kiriman='fixture-ownership-aba',terapkan=False,
            muatan={'kind':'barang','identity':{'sku':row.product_sku_id,'std':row.rice_quality_standard_id},'status':'dibatalkan'})
        await db.commit()
    with pytest.raises(ValueError,match='riwayat pindah'):await plan(pg,kasus,'8')

async def test_company_cookie_asing_tidak_membaca_form_atau_menulis(pg,kasus,monkeypatch):
    from tests.pg.test_ruang_perusahaan import siapkan,aktifkan,konfigurasi,B
    from hmu_identitas.ruang_data import pasang_pagar
    from hmu_identitas import token
    from app.web import security
    async with await _klien(pg,peran='admin') as c:
        valid=c.cookies.get(security.NAMA_COOKIE)
        room=await siapkan(pg);await aktifkan(pg,room);konfigurasi(monkeypatch,room);pasang_pagar(pg.kw['bind'],wajib=True)
        url=f'/koreksi-catatan/packing/{kasus["id"]}'
        assert (await c.get(url+'/koreksi')).status_code==200
        aid,version=security.baca_token(valid)
        foreign=token.buat_token(security._kunci(),akun_id=aid,versi=version,umur_detik=3600,ekstra={'company_id':room.company_id+1,'ruang_id':B})
        c.cookies.clear();c.cookies.set(security.NAMA_COOKIE,foreign)
        for method,path in [('GET',url+'/koreksi'),('POST',url+'/periksa'),('POST',url+'/simpan')]:
            r=await c.request(method,path,follow_redirects=False)
            assert r.status_code in (302,303,401,403)

@pytest.mark.parametrize('status',['diajukan','dibatalkan','selesai_gudang'])
async def test_reservasi_dan_histori_retur_pool_menahan_koreksi(pg,kasus,pemasok,status):
    # Constraint-valid fixture for a purchased source of the same SKU/pool.
    # Manual production is not misrepresented as a supplier purchase.
    from app.models.retur_supplier import ReturSupplier,ReturSupplierItem
    from app.database import now_local
    from app.services.kepemilikan import raw
    async with pg() as db:
        original=await db.get(FG,kasus['id'])
        incoming=FG(product_sku_id=original.product_sku_id,rice_quality_standard_id=original.rice_quality_standard_id,
            source_type='timbangan',source_id=90101,jumlah_karung=2,berat_total_kg=50,
            warehouse_id=kasus['warehouse'],waktu=now_local(),input_by=kasus['uid'],kemasan_mengurangi_stok=False)
        db.add(incoming);await db.flush()
        ret=ReturSupplier(kode='RSP-PACK-UJI',penerimaan_tiket_id=90101,supplier_id=pemasok.id,status=status,
            alasan='Retur fixture',sumber={},kunci='retur-pack-fixture',sidik='f'*64,input_by=kasus['uid'],waktu=now_local())
        db.add(ret);await db.flush()
        db.add(ReturSupplierItem(retur_supplier_id=ret.id,kunci_sumber=f'beras:{incoming.id}',finished_goods_stock_id=incoming.id,
            warehouse_id=kasus['warehouse'],jumlah=1,satuan='karung',bobot_kg=25,tipe_pool='finished_goods',
            product_sku_id=incoming.product_sku_id,rice_quality_standard_id=incoming.rice_quality_standard_id,snapshot=raw(incoming)))
        await db.commit()
    before=await _sidik(pg)
    with pytest.raises(ValueError,match='retur supplier'):await plan(pg,kasus,'8')
    assert await _sidik(pg)==before

async def test_bukti_konfirmasi_malformed_ditolak_tanpa_mutasi(pg,kasus):
    req,p=await plan(pg,kasus,'8');before=await _sidik(pg)
    async with pg() as db:
        with pytest.raises(ValueError,match='Bukti pemeriksaan'):
            await s.simpan(db,kasus['id'],await db.get(User,kasus['uid']),req,dasar='tidak-sah-雪',kunci='packing-badproof-000000000000')
    assert await _sidik(pg)==before

async def test_rollback_reader_writer_v135_dan_rebuild_tidak_mengubah_fg(pg,kasus):
    import subprocess,types,sys
    base='ac332208a19528a7417a7b7f8a084b6d2fd695d5'
    path='app/penggilingan/inventory/finished_goods.py'
    source=subprocess.check_output(['git','show',base+':'+path],text=True)
    mod=types.ModuleType('fixture_finished_goods_v135');mod.__file__=path;sys.modules[mod.__name__]=mod
    try:
        exec(compile(source,path,'exec'),mod.__dict__)
        req,p=await plan(pg,kasus,'8');await save(pg,kasus,req,p,'packing-before-rollback-00000')
        async with pg() as db:
            row=await db.get(FG,kasus['id'])
            before=await mod.hitung_stok_finished_goods(db,row.product_sku_id,row.rice_quality_standard_id)
            assert before=={'karung':8,'kg':200}
            from app.services import peristiwa
            await peristiwa.bangun_ulang(db)
            assert await mod.hitung_stok_finished_goods(db,row.product_sku_id,row.rice_quality_standard_id)==before
            pr=await db.get(PolishingProcess,kasus['pid'])
            await mod.catat_packing(db,user=await db.get(User,kasus['uid']),kode_pol=pr.kode_proses,
                kategori='beras_putih',grade='medium',brand_nama='polos',material_kode='biasa',ukuran=25,jumlah_karung=1)
            old=await db.scalar(select(FG).order_by(FG.id.desc()).limit(1));ident=old.id
        k=dict(kasus,id=ident)
        with pytest.raises(ValueError,match='Catatan lama'):await plan(pg,k,'2')
    finally:sys.modules.pop(mod.__name__,None)

async def test_kemasan_milik_pelanggan_tidak_memakai_saldo_pabrik(pg,pemakai):
    from tests.pg.test_stok_produk_jasa import sosoh_jasa
    from tests.pg.test_kemas_ulang import awal
    g=await sosoh_jasa.__wrapped__(pg,pemakai)
    req,sku_id,std=await awal(pg,g,jasa=True)
    async with pg() as db:
        u=User(nama='Admin kemasan pelanggan',role='admin',status='aktif');db.add(u);await db.flush();await db.commit()
        row=await db.get(FG,req['sumber_id']);sku=await db.get(ProductSku,sku_id)
        own_before=await hitung_stok_kemasan(db,sku.packaging_material_id,sku.package_size_id,sku.brand_id,pelanggan_id=g['pelanggan_id'],warehouse_id=row.warehouse_id)
        factory_before=await hitung_stok_kemasan(db,sku.packaging_material_id,sku.package_size_id,sku.brand_id,warehouse_id=row.warehouse_id)
        k=dict(id=row.id,uid=u.id)
    body,p=await plan(pg,k,'9');await save(pg,k,body,p,'packing-customer-000000000000')
    async with pg() as db:
        row=await db.get(FG,k['id']);assert row.jasa_id==g['jasa_id'] and row.jumlah_karung==9
        assert await hitung_stok_kemasan(db,sku.packaging_material_id,sku.package_size_id,sku.brand_id,pelanggan_id=g['pelanggan_id'],warehouse_id=row.warehouse_id)==own_before-1
        assert await hitung_stok_kemasan(db,sku.packaging_material_id,sku.package_size_id,sku.brand_id,warehouse_id=row.warehouse_id)==factory_before

@pytest.mark.parametrize('kg,bags,blocked',[(0,0,False),(25,0,True),(0,1,True),(-1,0,True)])
async def test_pengiriman_batal_tetap_menjaga_actual_terpakai(pg,kasus,kg,bags,blocked):
    from tests.pg.kontak import pelanggan_kledo
    from app.services import barang_keluar as bk
    from app.models import OutgoingItem
    async with pg() as db:
        row=await db.get(FG,kasus['id']);pel=pelanggan_kledo(nama_pelanggan='Uji batal actual');db.add(pel);await db.flush()
        made=await bk.buat_perintah(db,user=await db.get(User,kasus['uid']),pelanggan_id=pel.id,
            baris=[bk.BarisPerintah(tipe='finished_goods',sku_id=row.product_sku_id,std_id=row.rice_quality_standard_id,jumlah_karung=1)])
        await bk.batalkan(db,user=await db.get(User,kasus['uid']),rec_id=made.rec.id,sebab='Batal pengajuan fixture')
        # Historical anomaly variants: never treat cancelled status as proof
        # of zero actual quantities. No production rows are changed.
        item=await db.scalar(select(OutgoingItem).where(OutgoingItem.outgoing_record_id==made.rec.id))
        item.berat_kg=kg;item.jumlah_karung=bags;await db.commit()
    before=await _sidik(pg)
    if blocked:
        with pytest.raises(ValueError,match='pengiriman'):await plan(pg,kasus,'8')
    else:await plan(pg,kasus,'8')
    assert await _sidik(pg)==before

@pytest.mark.parametrize('stage',['perintah','dimuat','batal-kosong'])
@pytest.mark.parametrize('bulk',[False,True])
async def test_pengeluaran_beras_curah_tanpa_sku_menjaga_pool(pg,kasus,stage,bulk):
    from app.services import barang_keluar as bk
    from app.models import OutgoingItem
    from tests.pg.kontak import pelanggan_kledo
    k=dict(kasus)
    if bulk:
        async with pg() as db:
            pr=await db.get(PolishingProcess,k['pid'])
            await fg.catat_curah(db,user=await db.get(User,k['uid']),kode_pol=pr.kode_proses,jenis='medium')
            k['id']=await db.scalar(select(FG.id).where(FG.curah_kemas_ulang.is_(True)))
    async with pg() as db:
        u=await db.get(User,k['uid']);pel=pelanggan_kledo(nama_pelanggan='Pembeli curah fixture');db.add(pel);await db.flush()
        made=await bk.buat_perintah(db,user=u,pelanggan_id=pel.id,
            baris=[bk.BarisPerintah(tipe='byproduct_curah',jenis='medium',berat_kg=100)])
        item=await db.scalar(select(OutgoingItem).where(OutgoingItem.outgoing_record_id==made.rec.id))
        assert item.product_sku_id is None and item.rice_quality_standard_id is None and item.jenis_byproduct=='medium'
        if stage=='dimuat':
            pr=await db.get(PolishingProcess,k['pid'])
            await bk.muat_semua(db,user=await db.get(User,pr.created_by),rec_id=made.rec.id)
        elif stage=='batal-kosong':await bk.batalkan(db,user=u,rec_id=made.rec.id,sebab='Batal pengajuan kosong fixture')
    before=await _sidik(pg)
    if stage=='batal-kosong':await plan(pg,k,'8000' if bulk else '11')
    else:
        for aksi,qty in [('ubah','8000' if bulk else '11'),('batal','0')]:
            with pytest.raises(ValueError,match='pengiriman'):await plan(pg,k,qty,aksi)
    assert await _sidik(pg)==before

async def test_audit_stok_lain_id_sama_dengan_proses_tidak_mengunci(pg,kasus):
    from app.models import PolishingOutputLog
    from app.database import now_local
    from app.services.activity_log import log_activity
    async with pg() as db:
        src=await db.get(FG,kasus['id']);u=await db.get(User,kasus['uid'])
        unrelated=FG(product_sku_id=src.product_sku_id,rice_quality_standard_id=src.rice_quality_standard_id,
            source_type='timbangan',source_id=99101,jumlah_karung=1,berat_total_kg=25,warehouse_id=src.warehouse_id,
            waktu=now_local(),input_by=u.id,kemasan_mengurangi_stok=False)
        db.add(unrelated);await db.flush()
        pr=PolishingProcess(kode_proses='POL-ID-COLLISION',status='selesai',waktu_mulai=now_local(),waktu_selesai=now_local(),created_by=u.id)
        db.add(pr);await db.flush();assert pr.id==unrelated.id
        db.add(PolishingOutputLog(polishing_process_id=pr.id,jenis='medium',berat_kg=1000,waktu_update=now_local(),input_by=u.id));await db.commit()
        await fg.catat_packing(db,user=u,kode_pol=pr.kode_proses,kategori='beras_putih',grade='medium',brand_nama='polos',material_kode='biasa',ukuran=25,jumlah_karung=4)
        target=await db.scalar(select(FG).where(FG.source_id==pr.id,FG.source_type=='polishing'))
        assert target.id!=unrelated.id
        await log_activity(db,table_name=FG.__tablename__,record_id=unrelated.id,action='UPDATE',changed_by=u.id,new_value='Perubahan stok lain yang sah')
        await db.commit();k=dict(kasus,id=target.id,pid=pr.id)
    before=await _sidik(pg)
    req,p=await plan(pg,k,'3')
    assert p['stok_id']==target.id
    assert await _sidik(pg)==before
