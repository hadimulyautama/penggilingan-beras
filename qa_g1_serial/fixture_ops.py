"""Synthetic-only fixture operations, supplied on stdin to an owned image.

No production URL, filesystem or identities are accepted. This file is not
copied into either application image and does not replace its startup code.
"""
import asyncio
import dataclasses
import hashlib
import json
import os
import sys
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from app.config import settings
from app.database import SessionLocal, now_local

url = make_url(settings.database_url)
import re
owner=os.environ['FIXTURE_OWNER']
assert re.fullmatch(r'g1-serial-[a-f0-9]{12}',owner)
assert url.host==owner+'-pg' and url.database=='uji_g1_serial_'+owner.removeprefix('g1-serial-') and not url.query
assert url.drivername == 'postgresql+asyncpg'
assert not settings.teraflow_web_url and not settings.console_website_url


async def seed():
    assert not os.getenv('HMU_COMPANY_ID')
    from app.services.seed import seed_master
    from app.models import User, ProduksiAkun, Supplier, PurchaseBatch, SiloStorage, Silo, Jasa, Pelanggan, SetelanPabrik
    from hmu_core import Perusahaan, LokasiPabrik, PenempatanGudang, Warehouse, ProdukAplikasiPerusahaan, IntegrasiProdukPerusahaan
    from hmu_identitas import sandi
    from hmu_identitas.ruang_data import RuangData
    from app.services import ruang_perusahaan
    await seed_master()
    async with SessionLocal() as db:
        assert not await db.scalar(text('SELECT count(*) FROM timbangan_transaksi'))
        company = Perusahaan(kode='fixture-rebuild', nama='Perusahaan sintetis image')
        db.add(company); await db.flush()
        site = LokasiPabrik(company_id=company.id, kode='fixture', nama='Lokasi sintetis')
        db.add(site); await db.flush()
        warehouses = {w.kode_fungsi:w.id for w in await db.scalars(select(Warehouse))}
        for wid in warehouses.values():
            db.add(PenempatanGudang(warehouse_id=wid, company_id=company.id, lokasi_pabrik_id=site.id))
        db.add(SetelanPabrik(kunci='organisasi_perusahaan_lama', nilai=json.dumps({'company_id':company.id})))
        db.add_all([ProdukAplikasiPerusahaan(company_id=company.id, produk=p, aktif=True, warisan=True)
                    for p in ('padiflow','teraflow')])
        db.add(IntegrasiProdukPerusahaan(company_id=company.id, kode='padiflow_teraflow', aktif=True))
        operators = []
        for kind in ('g1','g2'):
            user = User(nama='Operator fixture '+kind, role='operator', status='aktif', default_warehouse_id=warehouses[kind])
            db.add(user); await db.flush()
            account = ProduksiAkun(user_id=user.id, username='fixture-'+kind, status='aktif',
                password_hash=sandi.hash_sandi('synthetic-local-only-never-a-real-password'), mode_perangkat='pribadi')
            db.add(account); operators.append(user.id)
        supplier = Supplier(nama_supplier='Pemasok sintetis image'); db.add(supplier)
        customer = Pelanggan(nama_pelanggan='Pelanggan sintetis image'); db.add(customer); await db.flush()
        jasa = Jasa(kode='JAS-REBUILD-001', pelanggan_id=customer.id); db.add(jasa); await db.flush()
        now = now_local(); first = None
        for i in range(0):
            tid = await db.scalar(text("""INSERT INTO timbangan_transaksi
                (kode,tanggal,arah,jenis_kode,cara_timbang,pihak_nama,nomor_polisi,
                 timbang1_kg,timbang1_waktu,netto_timbangan_kg,berat_acuan_kg,status_tiket,status_transaksi)
                VALUES (:code,:day,'MASUK','GABAH_KERING','DUA_KALI','Pemasok sintetis image','UJI',
                  12000,:now,9800,0,'SELESAI','AKTIF') RETURNING id"""),
                {'code':f'REBUILD-TICKET-{i:03}', 'day':now.date(), 'now':now})
            first = first or tid
            if i < 40:
                db.add(PurchaseBatch(kode_batch=f'PB-REBUILD-{i:03}', supplier_id=supplier.id,
                    berat_total_kg=9800, kondisi_gabah='kering', tanggal_pembelian=now.date(), waktu_pembelian=now,
                    input_by=operators[0], status_batch='ditumpuk', sumber_berat='timbangan',
                    warehouse_id=warehouses['g1'], timbangan_transaksi_id=tid))
        silos = list(await db.scalars(select(Silo).where(Silo.warehouse_id==warehouses['g1']).order_by(Silo.id)))
        for i, owner in enumerate((None, jasa.id)):
            pb = PurchaseBatch(kode_batch=f'PB-REBUILD-SILO-{i}', supplier_id=supplier.id if owner is None else None,
                jasa_id=owner, berat_total_kg=1000, kondisi_gabah='kering', tanggal_pembelian=now.date(), waktu_pembelian=now,
                input_by=operators[0], status_batch='di_silo', sumber_berat='timbangan', warehouse_id=warehouses['g1'])
            db.add(pb); await db.flush()
            db.add(SiloStorage(silo_id=silos[i].id, purchase_batch_id=pb.id, tipe_masuk='langsung_kering',
                jasa_id=owner, tanggal_masuk=now, input_by=operators[0], status='terisi'))
        await db.commit()
        room = RuangData(company.id, os.environ['FIXTURE_RUANG_ID'])
        plan = await ruang_perusahaan.pratinjau(db, room)
        await ruang_perusahaan.terapkan(db, room, bukti=plan['bukti'], nama_persis=plan['nama'], alasan='Aktivasi fixture sintetis untuk rehearsal rebuild image')
        await db.commit()
        return dict(company_id=company.id, ruang_id=room.ruang_id, first_ticket=first, warehouses=warehouses)


def canonical(value):
    return json.dumps(value, sort_keys=True, default=lambda x:dataclasses.asdict(x) if dataclasses.is_dataclass(x) else str(x))


async def fingerprint():
    # Monitoring is intentionally allowed; business/account/stock tables remain protected.
    skip = {'hmu_usage_events','hmu_monitoring_sources'}
    async with SessionLocal() as db:
        await db.execute(text('SET TRANSACTION READ ONLY'))
        tables = list(await db.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")))
        result = {}
        for name in tables:
            if name in skip: continue
            assert name.replace('_','').isalnum()
            rows = list(await db.scalars(text('SELECT row_to_json(x)::text FROM "'+name+'" x ORDER BY row_to_json(x)::text')))
            result[name] = hashlib.sha256(canonical(rows).encode()).hexdigest()
        return result


async def probe():
    import httpx
    from app.models import ProduksiAkun
    from app.web import security, csrf
    from hmu_identitas import token as claims
    from app import performa
    from app.services import barang_masuk_daftar, berjalan
    from hmu_identitas.ruang_data import RuangData
    room = RuangData.lingkungan(wajib=True)
    before = await fingerprint()
    async with SessionLocal() as db:
        account = await db.scalar(select(ProduksiAkun).where(ProduksiAkun.username=='fixture-g1'))
        other = await db.scalar(select(ProduksiAkun).where(ProduksiAkun.username=='fixture-g2'))
        first = await db.scalar(text("SELECT min(id) FROM timbangan_transaksi WHERE kode LIKE 'REBUILD-TICKET-%'"))
        own, wrong_role = security.buat_token(account), security.buat_token(other)
        foreign = claims.buat_token(security._kunci(), akun_id=account.id, versi=account.token_version,
            umur_detik=3600, ekstra={'company_id':room.company_id+1,'ruang_id':'a1d1241a-a329-464a-919e-4f2a65601bc8'})
        marker = performa._konteks.set(dict(memo={},sql=0,boleh_memo=True))
        try:
            received = await barang_masuk_daftar.daftar(db, g1=True,g2=False,admin=False,status='diterima',user=account.user)
            pending = await berjalan._tiket_belum_ditaut(db)
        finally: performa._konteks.reset(marker)
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8000',trust_env=False,timeout=20,follow_redirects=False) as client:
        health = await client.get('/health'); data = health.json()
        assert health.status_code==200 and data['status']=='ok' and data['company_id']==room.company_id
        assert data['build']['commit']==os.environ['RAILWAY_GIT_COMMIT_SHA']
        assert data['skema']['revisi'].startswith('0135') and data['skema']['selaras']
        assert 'no-store' in health.headers['cache-control']
        assert (await client.get('/barang-masuk')).status_code in (302,303)
        client.cookies.set(security.NAMA_COOKIE,own); client.cookies.set(csrf.NAMA_COOKIE,csrf.terbitkan_baru())
        for path in ('/barang-masuk','/barang-masuk?status=diterima','/barang-masuk?status=diterima&halaman=2'):
            response = await client.get(path,headers={'X-Barang-Masuk-Cari':'1'})
            assert response.status_code==200, (path,response.status_code)
        client.cookies.set(security.NAMA_COOKIE,wrong_role)
        assert (await client.get('/barang-masuk/'+str(first))).status_code==403
        client.cookies.set(security.NAMA_COOKIE,foreign)
        denied = await client.get('/barang-masuk')
        assert denied.status_code in (302,303,401,403) and 'REBUILD-TICKET-' not in denied.text
    after = await fingerprint()
    assert before==after, [name for name in before if before[name]!=after.get(name)]
    return dict(status='PASS',commit=data['build']['commit'],schema=data['skema']['revisi'],company=room.company_id,
        received_hash=hashlib.sha256(canonical(received).encode()).hexdigest(), pending_hash=hashlib.sha256(canonical(pending).encode()).hexdigest(),
        business_fingerprint=after, authenticated_GETs=3, denied_warehouse=True, denied_foreign_company=True,
        business_POSTs=0, actual_http_server=True, native_startup_required=True)


async def main():
    mode=os.environ['FIXTURE_OP']; assert mode in ('seed','probe','fingerprint')
    value=await {'seed':seed,'probe':probe,'fingerprint':fingerprint}[mode]()
    print('FIXTURE_RESULT='+json.dumps(value,sort_keys=True))


asyncio.run(main())
