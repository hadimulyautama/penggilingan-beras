"""Existing non-threshold fixtures now provide a real valid ticket >=1ton.
No product bypass/monkeypatch. Below-threshold behavior remains unchanged.
"""
from uuid import uuid4
from sqlalchemy import select,func
async def grant_fixture(db,user):
    # Historic fixture users require real company grants in scoped runners.
    # This helper is tests-only; it never changes production authorization.
    import json
    from hmu_core import IntegrasiProdukPerusahaan,Perusahaan,ProdukAplikasiPerusahaan,KeanggotaanPerusahaan,AksesProdukAnggota,LokasiPabrik,PenempatanGudang
    from app.models import SetelanPabrik,Warehouse
    from app.peran import can_see_financials
    from hmu_identitas.ruang_data import RuangData,KUNCI
    scope=RuangData.lingkungan()
    if scope is None:return
    co=scope.company_id;uid=user.id;role='admin' if can_see_financials(user) else 'operator'
    if not await db.get(Perusahaan,co):
        db.add(Perusahaan(id=co,kode='UJI-REGRESI-'+str(co),nama='Perusahaan sintetis',aktif=True));await db.flush()
        db.add(ProdukAplikasiPerusahaan(company_id=co,produk='padiflow',aktif=True,warisan=False))
        db.add(ProdukAplikasiPerusahaan(company_id=co,produk='teraflow',aktif=True,warisan=False))
        db.add(IntegrasiProdukPerusahaan(company_id=co,kode='padiflow_teraflow',aktif=True))
    if not await db.get(SetelanPabrik,KUNCI):
        site=LokasiPabrik(company_id=co,kode='uji-regresi',nama='Lokasi sintetis');db.add(site);await db.flush()
        for wid in await db.scalars(select(Warehouse.id)):db.add(PenempatanGudang(warehouse_id=wid,company_id=co,lokasi_pabrik_id=site.id))
        await db.flush();db.add(SetelanPabrik(kunci=KUNCI,nilai=json.dumps(scope.klaim())))
    if not await db.scalar(select(KeanggotaanPerusahaan.id).where(KeanggotaanPerusahaan.company_id==co,KeanggotaanPerusahaan.user_id==uid)):
        db.add(KeanggotaanPerusahaan(company_id=co,user_id=uid,peran=role,aktif=True));await db.flush()
        db.add(AksesProdukAnggota(company_id=co,user_id=uid,produk='padiflow',peran=role,aktif=True))
    await db.flush()

async def verifikasi_fixture(pg,db,**kw):
    from app.models import OutgoingRecord,OutgoingItem
    from app.penggilingan.inventory.models import KirimanKeluar
    from app.services import barang_keluar as bk
    from tests.pg.test_barang_keluar import _tiket
    await grant_fixture(db,kw['user'])
    rec=await db.get(OutgoingRecord,kw['rec_id'])
    if rec is not None:
        members=[r for r in await bk.anggota_kiriman(db,rec) if r.status!='batal']
        total=await db.scalar(select(func.coalesce(func.sum(OutgoingItem.berat_kg),0)).where(OutgoingItem.outgoing_record_id.in_([r.id for r in members])))
        linked=rec.timbangan_transaksi_id
        if not linked and rec.kiriman_id:
            parent=await db.get(KirimanKeluar,rec.kiriman_id)
            linked=parent.timbangan_transaksi_id if parent else None
        if not linked and bk.wajib_tiket_verifikasi(total):
            kw['timbangan_transaksi_id']=await _tiket(pg,'KLR-FIXTURE-'+uuid4().hex[:16],barang=float(total),pembeli=rec.nama_pembeli)
    return await bk.verifikasi(db,**kw)
