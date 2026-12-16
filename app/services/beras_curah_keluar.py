"""Registered loose-rice availability from the existing tenant/location FIFO.

No receipt or stock row is manufactured. Dispatch stays in OutgoingItem so
undo and corrections restore the same source balance without another ledger.
"""
from decimal import Decimal as D
from sqlalchemy import select
from app.models import FinishedGoodsStock as F,ProductSku,RiceQualityStandard,Warehouse,Brand
from app.services import stok_fifo_baca as fifo

def nama_curah(kategori,mutu,merek=None):
    from app.services.stok import jenis_produk,nama_produk
    return f"{nama_produk(jenis_produk(kategori,mutu))} · {merek or 'Tanpa merek'} · curah"

async def nama(db,sku_id,std_id):
    row=(await db.execute(select(ProductSku.kategori,RiceQualityStandard.kode,Brand.nama).select_from(ProductSku)
        .outerjoin(RiceQualityStandard,RiceQualityStandard.id==std_id)
        .outerjoin(Brand,Brand.id==ProductSku.brand_id).where(ProductSku.id==sku_id))).first()
    return nama_curah(*row) if row else "Beras curah (produk tidak ditemukan)"

async def sumber(db,sku_id,std_id,jasa_id=None,*,user=None,pending=True,supplier=True):
    sku=await db.get(ProductSku,sku_id)
    if not sku or sku.kategori not in ('beras_putih','beras_b'):return []
    std=await db.get(RiceQualityStandard,std_id) if std_id is not None else None
    if std_id is not None and std is None:return []
    from app.services.stok import jenis_produk
    jenis=jenis_produk(sku.kategori,std.kode if std else None)
    q=fifo.bulk(db,user,jenis,[jasa_id],include_pending=pending,include_holds=supplier).subquery()
    statement=select(F,q.c.available,q.c.warehouse).join(q,F.id==q.c.id).where(
        q.c.type=='curah_barang',q.c.sku==sku_id,q.c.std.is_not_distinct_from(std_id),F.jumlah_karung==0)
    statement=statement.order_by(q.c.time,q.c.priority,q.c.id)
    return [(r,D(str(n)),wid) for r,n,wid in (await db.execute(statement)).all()]

async def saldo_baris(db,row,*,pending=True,supplier=True):
    return next((n for r,n,_ in await sumber(db,row.product_sku_id,row.rice_quality_standard_id,
        row.jasa_id,pending=pending,supplier=supplier) if r.id==row.id),D(0))

async def pilihan(db):
    from app.services.cakupan_fasilitas import KonteksGudang,batas
    from app.services.barang_keluar import _kg
    wid=await db.scalar(select(Warehouse.id).where(Warehouse.kode_fungsi=='g2'))
    if wid is None:return []
    scope=KonteksGudang(role='operator',default_warehouse_id=wid,id=0,stock_warehouse_filter=wid)
    keys=(await db.execute(select(F.product_sku_id,F.rice_quality_standard_id).join(ProductSku).where(
        F.curah_kemas_ulang.is_(True),F.jumlah_karung==0,F.berat_total_kg>0,F.jasa_id.is_(None),
        ProductSku.kategori.in_(('beras_putih','beras_b')),batas(scope,F)).distinct().order_by(F.product_sku_id,F.rice_quality_standard_id))).all()
    out=[]
    for sku,std in keys:
        rows=await sumber(db,sku,std,user=scope);n=sum((v for _,v,_ in rows),D(0))
        if n>0:out.append(dict(value=f'bc:{sku}|{std or ""}',label=f'{await nama(db,sku,std)} · {_kg(float(n))} tersedia'))
    return out
