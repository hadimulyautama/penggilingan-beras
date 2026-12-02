"""Stock-detail ownership transfer, bounded server-side FIFO and native audit.

The selection identifies product/packaging/owner/location, never source IDs.
Existing output may be bound to its original process; this is not a receipt.
"""
import base64,hmac,json
from decimal import Decimal as D,ROUND_HALF_UP
from sqlalchemy import select
from hmu_identitas import peran as P
from app.models import (Warehouse,ProductSku,PackageSize,PackagingMaterial,Brand,
    ByproductStock,FinishedGoodsStock,PolishingProcess,Peristiwa)
from app.services import kepemilikan as s,kepemilikan_detail as detail,stok_fifo_baca as read
from app.services.peristiwa import bersih

OP='pindah_kepemilikan_stok_fifo'
LIMIT=5000


def token(user,product,owner,*,sku=None,std=None,form='curah',size=None,wid=None,purpose='transfer'):
    data=dict(actor=user.id,product=product,owner=owner,sku=sku,std=std,form=form,size=size,wid=wid,purpose=purpose)
    text=base64.urlsafe_b64encode(json.dumps(data,sort_keys=True,separators=(',',':')).encode()).decode().rstrip('=')
    return text+'.'+s.sign(data)


def unpack(user,value,*,purpose='transfer'):
    try:
        text,sig=value.split('.')
        data=json.loads(base64.urlsafe_b64decode(text+'='*(-len(text)%4)))
        if data['actor']!=user.id or not hmac.compare_digest(sig,s.sign(data)):raise ValueError()
        if data['form'] not in ('kemasan','otomatis','curah') or data.get('purpose')!=purpose:raise ValueError()
    except (ValueError,KeyError,TypeError):raise s.InventoryError('Pilihan stok tidak berlaku; buka lagi dari detail stok.')
    if not user or not (P.operator_saja(user.role) or P.admin_keatas(user.role)):raise PermissionError('Akses stok operasional diperlukan.')
    return data


def query(db,user,sel,owner=None,*,override=False):
    who=owner if override else sel['owner']
    if sel['form']=='kemasan':
        return read.packed(db,user,sel['product'],[who],wid=sel['wid'],sku=sel['sku'],std=sel['std'])
    q=read.bulk(db,user,sel['product'],[who],wid=sel['wid'],include_fg=not bool(sel['size']))
    if sel['sku'] is not None:
        q=q.subquery();return select(q).where(q.c.type=='curah_barang',q.c.sku==sel['sku'],q.c.std.is_not_distinct_from(sel['std']))
    return q


def display_quantity(sel,n):
    if sel['form']=='otomatis':return n//D(sel['size'])
    if sel['form']=='curah' and sel['size']:return n%D(sel['size'])
    return n


async def konteks(db,*,user,selection):
    sel=unpack(user,selection)
    q=query(db,user,sel);tot=await read.summary(db,q)
    head=await read.rows(db,q,limit=25)
    unit='karung' if sel['form']!='curah' else 'kg'
    label=sel['product'].replace('_',' ').title()
    if sel['form']=='kemasan':
        sku=await db.get(ProductSku,sel['sku'])
        if not sku:raise s.InventoryError('Kemasan stok tidak ditemukan.')
        size=await db.get(PackageSize,sku.package_size_id);mat=await db.get(PackagingMaterial,sku.packaging_material_id)
        brand=await db.get(Brand,sku.brand_id) if sku.brand_id else None
        label+=f" · {brand.nama if brand else 'Tanpa merek'} · {mat.nama if mat else ''} · {size.ukuran_kg} kg nominal"
    elif sel['form']=='otomatis':label+=f" · kemasan otomatis {sel['size']} kg"
    else:label+=' · curah'
    wh=await db.get(Warehouse,sel['wid']) if sel['wid'] else None
    allowed=False
    try:
        await s.izin(db,user,[wh.id] if wh else [])
        allowed=not wh or wh.aktif
    except PermissionError:pass
    quantity=display_quantity(sel,tot['quantity'])
    displayed_kg=quantity*D(sel['size']) if sel['form']=='otomatis' else quantity if sel['form']=='curah' else tot['kg']
    part=dict(kind='barang' if sel['form']=='kemasan' else 'curah',id=0,label=label,
        code='FIFO · sumber yang masih tersedia',owner=sel['owner'],pemilik=await s.pihak(db,sel['owner'],'curah'),
        gudang=wh.nama_gudang if wh else 'Semua lokasi sesuai cakupan stok',unit=unit,total=str(quantity),available=str(quantity),
        reserved=None,weight=str(displayed_kg),available_weight=str(displayed_kg),automatic=sel['form']=='otomatis',
        warning='Kemasan otomatis adalah alokasi stok, bukan hasil timbang baru.' if sel['form']=='otomatis' else '')
    return dict(aggregate=True,parts=[part],can_transfer=bool(allowed),bulk_key='',bulk_options=[],
        baseline=s.sign(dict(selection=sel,total=bersih(tot),head=bersih([dict(r) for r in head]))),
        history=[],history_total=0,pages=0,page=1,back='/stok/pindah/'+selection,
        source_count=tot['count'])


async def pelanggan(db,*,user,selection,q='',page=1):
    sel=unpack(user,selection);await s.izin(db,user,[sel['wid']] if sel['wid'] else [])
    return await detail.pelanggan_sumber(db,src=dict(kind='curah',owner=sel['owner']),q=q,page=page)


async def allocation(db,user,sel,amount):
    rows=await read.rows(db,query(db,user,sel),limit=LIMIT+1)
    left=amount;plan=[]
    for row in rows:
        if left<=0:break
        if len(plan)>=LIMIT:raise s.InventoryError('Perpindahan melibatkan terlalu banyak sumber. Bagi jumlahnya; histori tidak dimuat seluruhnya.')
        n=min(left,D(row['available']))
        plan.append(dict(row,quantity=n,weight=(n*D(row['per_unit'])).quantize(D('.01'),rounding=ROUND_HALF_UP)))
        left-=n
    if left>0:raise s.InventoryError('Stok bebas tidak cukup; stok terikat tidak ikut dipindahkan.')
    return plan


async def periksa(db,*,user,selection,req):
    sel=unpack(user,selection);ctx=await konteks(db,user=user,selection=selection)
    await s.izin(db,user,[sel['wid']] if sel['wid'] else [])
    if not ctx['can_transfer']:raise s.InventoryError('Lokasi stok tidak tersedia untuk perpindahan.')
    if req['baseline']!=ctx['baseline']:raise s.InventoryError('Saldo berubah. Isian dipertahankan; periksa ulang data terbaru.')
    body=detail.normalized(req);n=D(body['quantity'])
    if D(body['bulk'])!=0 or body['bulk_key']:raise s.InventoryError('Kemasan dan curah dipindahkan dari baris stoknya masing-masing.')
    if not n.is_finite() or n<=0 or n>D(ctx['parts'][0]['available']):raise s.InventoryError('Jumlah harus positif dan tidak melebihi stok tersedia.')
    if sel['form']!='curah' and n!=n.to_integral_value():raise s.InventoryError('Jumlah kemasan harus bilangan bulat.')
    if sel['form']=='curah' and n!=n.quantize(D('.01')):raise s.InventoryError('Berat curah paling banyak dua desimal kg.')
    amount=n*D(sel['size']) if sel['form']=='otomatis' else n
    from app.services import kepemilikan_tujuan as tujuan_baca
    target_plan=await tujuan_baca.rencana(db,user,dict(kind='curah',owner=sel['owner']),body['destination'])
    dest,label=target_plan['owner'],target_plan['label']
    plan=await allocation(db,user,sel,amount)
    warehouses=sorted({p['warehouse'] for p in plan})
    await s.izin(db,user,warehouses)
    active=(await db.scalars(select(Warehouse.id).where(Warehouse.id.in_(warehouses),Warehouse.aktif.is_(True)))).all()
    if set(active)!=set(warehouses):raise s.InventoryError('Ada lokasi sumber yang tidak aktif. Pilih gudang aktif atau minta Admin merekonsiliasi sumber.')
    target=dict(quantity=D(0),kg=D(0)) if target_plan['new_order'] else await read.summary(db,query(db,user,sel,dest,override=True))
    target_quantity=display_quantity(sel,target['quantity']) if sel['form']=='otomatis' else target['quantity']
    target_kg=target_quantity*D(sel['size']) if sel['form']=='otomatis' else target['kg']
    destination={'karung':str(target_quantity),'kg':str(target_kg)} if sel['form']!='curah' else {'kg':str(target_quantity)}
    part=dict(ctx['parts'][0],quantity=str(n),kg=str(sum((p['weight'] for p in plan),D(0))),
              after=str(D(ctx['parts'][0]['available'])-n),available_after=str(D(ctx['parts'][0]['available'])-n),
              destination_before=destination,destination_pool=sel['form']=='curah' and bool(sel['size']))
    public=dict(parts=[part],from_label=part['pemilik'],to_label=label,to_owner=dest,target=target_plan,note=body['note'],
        request=body,baseline=ctx['baseline'],physical_unchanged=True,source_count=len(plan),aggregate=True)
    return dict(plan=public,review=s.sign(dict(actor=user.id,key=req['key'],selection=sel,plan=public,allocation=bersih(plan))))


async def bind_output(db,user,sel,plan,note):
    """Bind only original existing output, with provenance and conservation."""
    from app.services.activity_log import log_activity
    for item in plan:
        if item['type']!='proses':continue
        proc=await db.get(PolishingProcess,item['id'],populate_existing=True,with_for_update=True)
        # The whole residual is bound so earlier dispatch cannot consume the
        # selected free portion a second time when it becomes a stored row.
        n=D(item['source_quantity'])
        if n<=0:raise s.InventoryError('Sumber proses berubah; periksa ulang.')
        if sel['product'] in ('broken','menir','reject','bekatul'):
            row=ByproductStock(jenis_produk=sel['product'],source_type='polishing',source_id=proc.id,
                berat_kg=n,jasa_id=sel['owner'],warehouse_id=item['warehouse'],tanggal=proc.waktu_mulai.date(),
                waktu=proc.waktu_mulai,input_by=user.id)
        else:
            from app.penggilingan.inventory.packaging import find_or_create_sku
            from app.penggilingan.inventory.finished_goods import get_standard
            sku=await find_or_create_sku(db,kategori='beras_b' if sel['product']=='beras_b' else 'beras_putih',material_kode='biasa',ukuran=50)
            std=await get_standard(db,sel['product']) if sel['product']!='beras_b' else None
            row=FinishedGoodsStock(product_sku_id=sku.id,rice_quality_standard_id=std.id if std else None,
                source_type='polishing',source_id=proc.id,jasa_id=sel['owner'],warehouse_id=item['warehouse'],
                jumlah_karung=0,berat_total_kg=n,curah_kemas_ulang=True,kemasan_mengurangi_stok=False,
                waktu=proc.waktu_mulai,input_by=user.id)
        db.add(row);await db.flush()
        await log_activity(db,table_name=row.__tablename__,record_id=row.id,action='INSERT',changed_by=user.id,
            aksi='pindah_kepemilikan_produk',field_name='sumber_fifo',alasan=note,
            new_value=f'{proc.kode_proses}: {n:.2f} kg hasil existing ditautkan; bukan penerimaan atau hasil baru.')


async def stock_totals(db,user,sel,owners):
    from app.services import stok
    result=[]
    for owner in owners:
        cards=await stok.stok_produk(db,jasa_id=owner,user=user)
        result.append(D(str(next((c.sisa_kg for c in cards if c.jenis==sel['product']),0))).quantize(D('.01')))
    return result


async def simpan(db,*,user,selection,req):
    sel=unpack(user,selection);await s.izin(db,user)
    async with db.begin_nested():
        await s.lock(db)
        key=f'kepemilikan-fifo:{user.id}:{req["key"]}';body=detail.normalized(req)
        old=await db.scalar(select(Peristiwa).where(Peristiwa.jenis==OP,Peristiwa.kunci_kiriman==key))
        if old:
            if old.muatan['selection']!=sel or old.muatan['request']!=body:raise s.InventoryError('Kunci permintaan sudah digunakan untuk isian lain.')
            return dict(recorded=True,retry=True,**old.muatan['result'])
        # Lock original processes first; their output may be edited by its
        # normal correction flow independently of the stock balance lock.
        n=D(body['quantity']);amount=n*D(sel['size']) if sel['form']=='otomatis' else n
        candidates=await allocation(db,user,sel,amount)
        ids=sorted({p['id'] for p in candidates if p['type']=='proses'})
        if ids:await db.scalars(select(PolishingProcess).where(PolishingProcess.id.in_(ids)).order_by(PolishingProcess.id).with_for_update())
        checked=await periksa(db,user=user,selection=selection,req=req)
        if not req.get('confirm') or not hmac.compare_digest(req.get('review',''),checked['review']):raise s.InventoryError('Periksa dampak terbaru dan konfirmasikan sebelum menyimpan.')
        candidates=await allocation(db,user,sel,amount)
        from app.services import kepemilikan_tujuan as tujuan_baca
        dest=await tujuan_baca.simpan(db,user,checked['plan']['target']);owners=[sel['owner'],dest]
        before=await stock_totals(db,user,sel,owners)
        # Binding must not change any stock card, including existing orders.
        await bind_output(db,user,sel,candidates,body['note'])
        if await stock_totals(db,user,sel,owners)!=before:raise s.InventoryError('Pengikatan sumber perlu rekonsiliasi. Seluruh perpindahan dibatalkan; minta Admin memeriksa alokasi asal.')
        candidates=await allocation(db,user,sel,amount)
        if any(p['type']=='proses' for p in candidates):raise s.InventoryError('Sumber hasil belum dapat ditautkan tanpa mengubah alokasi; periksa sumber bersama Admin.')
        groups={}
        for p in candidates:
            ident=dict(sku=p['sku'],std=p['std']) if p['type'] in ('barang','curah_barang') else dict(jenis=sel['product'])
            k=(p['type'],json.dumps(ident,sort_keys=True))
            groups.setdefault(k,[]).append(p)
        events=[];kg=D(0)
        for (kind,ident),items in groups.items():
            event=await s.initial(db,user=user,kind=kind,identity=json.loads(ident),owners=[sel['owner']],
                amount=sum((p['quantity'] for p in items),D(0)),customer=dest,commit=False,
                key=key+':'+str(len(events)),source_ids=[p['id'] for p in items],from_detail=True,note=body['note'],
                return_event=True,fifo_candidates=[(p['id'],p['quantity']) for p in items])
            events.append(event.id);kg+=D(event.muatan['kg'])
        if kg!=D(checked['plan']['parts'][0]['kg']):raise s.InventoryError('Berat sumber berubah. Seluruh perpindahan dibatalkan; periksa ulang.')
        after=await stock_totals(db,user,sel,owners)
        if after!=[before[0]-kg,before[1]+kg]:raise s.InventoryError('Saldo stok belum cocok dengan perpindahan. Seluruh perubahan dibatalkan; minta Admin merekonsiliasi sumber.')
        await tujuan_baca.tautkan_peristiwa(db,checked['plan']['target'],dest,events)
        result=dict(events=events,back='/stok/pindah/'+selection,message='Kepemilikan dipindahkan secara FIFO; stok fisik dan lokasi tetap.')
        db.add(Peristiwa(jenis=OP,pelaku_id=user.id,kunci_kiriman=key,muatan=dict(selection=sel,request=body,result=result)))
        await db.flush()
        return dict(recorded=True,retry=False,**result)
