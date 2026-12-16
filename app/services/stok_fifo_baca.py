"""Saldo sumber efektif di SQL; hasil/paginasi tidak memuat histori ke ORM.

Pengeluaran dan alokasi dibagi FIFO per pemilik/gudang. Baris habis tetap
menjadi bukti historis di database, tetapi tidak menjadi pilihan operasional.
"""
from sqlalchemy import select,func,case,literal,and_,or_,union_all,cast,Numeric
from app.models import (FinishedGoodsStock as F,ByproductStock as B,ProductSku as S,
    RiceQualityStandard as Q,OutgoingItem as I,OutgoingRecord as R,
    PolishingProcess as P,PolishingOutputLog as L,Jasa,
    BrokenKeSilo as BK,HasilSampingKeSilo as HK,BerasKeSilo as RK)
from app.services.cakupan_fasilitas import batas,lokasi


def plus(n):
    return case((n>0,n),else_=0)


def owner_filter(col,owners):
    return or_(col.is_(None) if None in owners else False,col.in_([x for x in owners if x is not None]))


def wh_filter(user,model,wid):
    return and_(batas(user,model),lokasi(model)==wid if wid else True)


def product_filter(product):
    from app.services.stok import adalah_grade_beras
    if adalah_grade_beras(product) and product!='beras_b':
        return and_(S.kategori=='beras_putih',func.lower(Q.kode)==product)
    return S.kategori==product


def source_time(model):
    # Preserve native placement/receipt FIFO; bound existing output uses its
    # original process time and never becomes a new physical receipt.
    return func.coalesce(model.waktu_penempatan,model.waktu) if hasattr(model,'waktu_penempatan') else model.waktu


def held(model,quantity=False):
    from app.models.retur_supplier import ReturSupplier as T,ReturSupplierItem as V
    fk=V.finished_goods_stock_id if model is F else V.byproduct_stock_id
    q=select(func.coalesce(func.sum(V.jumlah if quantity else V.bobot_kg),0)).join(T,T.id==V.retur_supplier_id)
    q=q.where(T.status=='diajukan',fk==model.id)
    if quantity:q=q.where(V.satuan=='karung')
    return q.correlate_except(V,T).scalar_subquery()


def returned_bulk():
    from app.services.retur_supplier_stok import kueri,efektif
    from app.models.retur_supplier import ReturSupplierItem as V,ReturSupplierAktual as A,ReturSupplierKeluar as K
    return kueri().with_only_columns(func.coalesce(func.sum(efektif('bobot_kg')),0)).where(
        V.byproduct_stock_id==B.id).correlate_except(A,V,K).scalar_subquery()


def movement(model,fk,source_id):
    return select(func.coalesce(func.sum(model.berat_kg),0)).where(
        fk==source_id,model.dibatalkan_pada.is_(None)).correlate_except(model).scalar_subquery()


def _ship(user,wid,owners,*,packed=False,bulk_fg=False,product=None,include_pending=True):
    place=lokasi(I)
    if packed:
        actual=func.coalesce(I.jumlah_karung,0)
        pending=case((R.status=='perintah',plus(func.coalesce(I.jumlah_karung_perintah,0)-actual)),else_=0)
        unknown=case((and_(R.status=='perintah',I.jumlah_karung_perintah.is_(None),
                         func.coalesce(I.berat_perintah_kg,0)>I.berat_kg),1),else_=0)
    else:
        actual=I.berat_kg
        pending=case((R.status=='perintah',plus(func.coalesce(I.berat_perintah_kg,0)-actual)),else_=0)
        unknown=literal(0)
    if not include_pending:pending=literal(0);unknown=literal(0)
    keys=[I.jasa_id.label('owner'),place.label('warehouse')]
    groups=[I.jasa_id,place]
    if packed or bulk_fg:
        keys += [I.product_sku_id.label('sku'),I.rice_quality_standard_id.label('std')]
        groups += [I.product_sku_id,I.rice_quality_standard_id]
    q=select(*keys,func.sum(actual+pending).label('used'),func.sum(unknown).label('invalid')).join(R,R.id==I.outgoing_record_id)
    q=q.where(owner_filter(I.jasa_id,owners),wh_filter(user,I,wid))
    if packed:q=q.where(I.item_type=='finished_goods')
    elif bulk_fg:q=q.where(or_(I.item_type=='fg_curah',and_(I.item_type=='finished_goods',
        func.coalesce(I.jumlah_karung,0)==0,func.coalesce(I.jumlah_karung_perintah,0)==0)))
    else:q=q.where(I.item_type=='byproduct_curah',I.jenis_byproduct==product)
    return q.group_by(*groups).subquery()


def _fifo(base,ship,*,sku_group=False):
    keys=['owner','warehouse']+(['sku','std'] if sku_group else [])
    previous=func.coalesce(func.sum(base.c.units).over(
        partition_by=[base.c[k] for k in keys],
        order_by=[base.c.time,base.c.priority,base.c.id,base.c.type],rows=(None,-1)),0)
    ordered=select(base,previous.label('before')).subquery()
    join=and_(*(ordered.c[k].is_not_distinct_from(ship.c[k]) for k in keys))
    free=case((func.coalesce(ship.c.invalid,0)>0,0),
              else_=plus(ordered.c.units-plus(func.coalesce(ship.c.used,0)-ordered.c.before)))
    weighted=func.round(cast(ordered.c.per_unit,Numeric)*cast(free,Numeric),2)
    return select(*(ordered.c[k] for k in ['id','type','time','priority','owner','warehouse','sku','std']),
        free.label('available'),weighted.label('kg'),ordered.c.per_unit,
        ordered.c.units.label('source_quantity')).select_from(ordered.outerjoin(ship,join)).subquery()


def packed(db,user,product,owners,*,wid=None,sku=None,std=None):
    place=lokasi(F)
    net=plus(F.jumlah_karung-F.retur_supplier_keluar_karung)
    units=plus(net-held(F,True))
    weight=plus(F.berat_total_kg-F.retur_supplier_keluar_kg)
    # An old process-level HSS move cannot be silently attributed to a SKU.
    ambiguous=select(HK.id).where(HK.polishing_process_id==F.source_id,HK.jasa_id.is_not_distinct_from(F.jasa_id),
                                  lokasi(HK)==place,HK.dibatalkan_pada.is_(None)).correlate(F).exists()
    units=case((and_(F.source_type=='polishing',ambiguous),0),else_=units)
    q=select(F.id,literal('barang').label('type'),source_time(F).label('time'),literal(1).label('priority'),
        F.jasa_id.label('owner'),place.label('warehouse'),F.product_sku_id.label('sku'),F.rice_quality_standard_id.label('std'),
        units.label('units'),(cast(weight,Numeric)/case((net>0,net),else_=1)).label('per_unit'))
    q=q.join(S,S.id==F.product_sku_id).outerjoin(Q,Q.id==F.rice_quality_standard_id).where(
        F.curah_kemas_ulang.is_(False),F.jumlah_karung>0,owner_filter(F.jasa_id,owners),
        wh_filter(user,F,wid),product_filter(product))
    if sku is not None:q=q.where(F.product_sku_id==sku,F.rice_quality_standard_id==std)
    base=_fifo(q.subquery(),_ship(user,wid,owners,packed=True),sku_group=True)
    return select(base).where(base.c.available>0)


def bulk(db,user,product,owners,*,wid=None,include_process=True,include_fg=True,include_pending=True,include_holds=True):
    # Recorded loose FG first receives its own SKU dispatch deduction.
    f=select(F.id,literal('curah_barang').label('type'),source_time(F).label('time'),literal(1).label('priority'),
        F.jasa_id.label('owner'),lokasi(F).label('warehouse'),F.product_sku_id.label('sku'),F.rice_quality_standard_id.label('std'),
        plus(F.berat_total_kg-F.retur_supplier_keluar_kg-(held(F) if include_holds else 0)).label('units'),literal(1).label('per_unit'))
    f=f.join(S,S.id==F.product_sku_id).outerjoin(Q,Q.id==F.rice_quality_standard_id).where(
        F.curah_kemas_ulang.is_(True),F.berat_total_kg>0,owner_filter(F.jasa_id,owners),wh_filter(user,F,wid),product_filter(product))
    fg=_fifo(f.subquery(),_ship(user,wid,owners,bulk_fg=True,include_pending=include_pending),sku_group=True)
    fg=select(*(fg.c[k] for k in ['id','type','time','priority','owner','warehouse','sku','std']),
              fg.c.available.label('units'),literal(1).label('per_unit'))
    used=movement(BK,BK.byproduct_stock_id,B.id)+movement(HK,HK.byproduct_stock_id,B.id)
    b=select(B.id,literal('curah').label('type'),source_time(B).label('time'),literal(1).label('priority'),
        B.jasa_id.label('owner'),lokasi(B).label('warehouse'),literal(None).label('sku'),literal(None).label('std'),
        plus(B.berat_kg-used-returned_bulk()-(held(B) if include_holds else 0)).label('units'),literal(1).label('per_unit')).where(
        B.jenis_produk==product,B.berat_kg>0,owner_filter(B.jasa_id,owners),wh_filter(user,B,wid))
    parts=[fg,b] if include_fg else [b]
    if include_process:
        output=select(L.polishing_process_id.label('pid'),func.sum(L.berat_kg).label('kg')).where(
            L.jenis==product).group_by(L.polishing_process_id).subquery()
        booked_f=select(F.source_id.label('pid'),func.sum(F.berat_total_kg).label('kg')).join(S).outerjoin(Q,Q.id==F.rice_quality_standard_id).where(
            F.source_type=='polishing',product_filter(product)).group_by(F.source_id).subquery()
        booked_b=select(B.source_id.label('pid'),func.sum(B.berat_kg).label('kg')).where(
            B.source_type=='polishing',B.jenis_produk==product).group_by(B.source_id).subquery()
        own=case((func.coalesce(Jasa.hasil_ditahan,'').op('~*')(r'(^|,)\s*'+product+r'\s*(,|$)'),None),else_=P.jasa_id)
        if product=='bekatul':own=P.jasa_id
        h=select(func.coalesce(func.sum(HK.berat_kg),0)).where(HK.polishing_process_id==P.id,HK.jenis==product,
             HK.dibatalkan_pada.is_(None)).correlate(P).scalar_subquery()
        r=select(func.coalesce(func.sum(RK.berat_kg),0)).where(RK.polishing_process_id==P.id,RK.jenis==product,
             RK.dibatalkan_pada.is_(None)).correlate(P).scalar_subquery()
        free=plus(output.c.kg-func.coalesce(booked_f.c.kg,0)-func.coalesce(booked_b.c.kg,0)-h-r)
        p=select(P.id,literal('proses').label('type'),P.waktu_mulai.label('time'),literal(0).label('priority'),
            own.label('owner'),lokasi(P).label('warehouse'),literal(None).label('sku'),literal(None).label('std'),
            free.label('units'),literal(1).label('per_unit')).join(output,output.c.pid==P.id).outerjoin(
            booked_f,booked_f.c.pid==P.id).outerjoin(booked_b,booked_b.c.pid==P.id).outerjoin(Jasa,Jasa.id==P.jasa_id).where(
                P.status.in_(('proses','selesai')),owner_filter(own,owners),wh_filter(user,P,wid))
        parts.append(p)
    pool=union_all(*parts).subquery()
    result=_fifo(pool,_ship(user,wid,owners,product=product,include_pending=include_pending))
    return select(result).where(result.c.available>0)


async def summary(db,query):
    q=query.subquery()
    n,kg,count=(await db.execute(select(func.coalesce(func.sum(q.c.available),0),
        func.coalesce(func.sum(q.c.kg),0),func.count()).select_from(q))).one()
    return dict(quantity=n,kg=kg,count=count)


async def rows(db,query,*,page=1,limit=25):
    q=query.subquery()
    return (await db.execute(select(q).order_by(q.c.time,q.c.priority,q.c.id,q.c.type)
        .offset((page-1)*limit).limit(limit))).mappings().all()
