"""Bounded SQL identity pages over native Transfer records; no stock writes.

The existing readers hydrate only selected identities. Counts and totals use
exactly the same scoped candidate queries as each page, before LIMIT/OFFSET.
"""
from decimal import Decimal
from sqlalchemy import select,func,literal,case,cast,String,Integer,Numeric,union_all,and_,or_
from sqlalchemy.orm import aliased
from app.models import (PermintaanPk as P,MillingProcess as M,PengirimanPk as J,
    PengirimanPkItem as I,PermintaanTransferBarang as R,TransferBarang as T,
    TransferBarangItem as B,InternalTransfer as L,Warehouse,Silo,Jasa,Pelanggan,User)
from app.services.cakupan_fasilitas import lokasi
from app.peran import can_see_financials
from hmu_core.organisasi import Perusahaan,LokasiPabrik,PenempatanGudang

SIZES=(10,20,50,100)
ACTIVE=('diminta','disetujui','dikirim')
ENDED=('selesai','ditolak','gugur')
D=lambda v:Decimal(str(v or 0))


def locations():
    return select(Warehouse.id,Warehouse.nama_gudang.label('warehouse'),
        Perusahaan.id.label('company'),LokasiPabrik.nama.label('site')).select_from(Warehouse).outerjoin(
        PenempatanGudang,PenempatanGudang.warehouse_id==Warehouse.id).outerjoin(
        Perusahaan,Perusahaan.id==PenempatanGudang.company_id).outerjoin(
        LokasiPabrik,LokasiPabrik.id==PenempatanGudang.lokasi_pabrik_id).subquery()


def text(*values):return func.concat_ws(' ',*(func.coalesce(cast(v,String),'') for v in values))


def columns(kind,container,item,request,when,status,phase,goods,origin,target,silo,search,kg=0,sheets=0):
    return [literal(kind).label('kind') if isinstance(kind,str) else kind.label('kind'),
        container.label('container'),item.label('item'),request.label('request'),when.label('when'),
        status.label('status'),phase.label('phase'),goods.label('goods'),origin.label('origin'),
        target.label('target'),silo.label('silo'),search.label('text'),
        cast(literal(kg) if isinstance(kg,int) else kg,Numeric).label('kg'),
        cast(literal(sheets) if isinstance(sheets,int) else sheets,Numeric).label('sheets')]


def document(prefix,when,identity):
    digits=cast(identity,String)
    return func.concat(prefix,func.to_char(when,'YYYYMMDD'),'-',case((func.length(digits)<4,func.lpad(digits,4,'0')),else_=digits))


def owner_name():return case((Jasa.id.is_(None),literal('Milik pabrik')),else_=text(Jasa.kode,Pelanggan.nama_pelanggan))


def pk_phase(status,approved,remaining,done,travel):
    return case((and_(status.in_(ACTIVE),travel>0,done==0),'menunggu_penyelesaian'),
        (status=='disetujui',case((done>0,'sebagian'),else_='siap')),
        (status=='dikirim','sebagian'),
        (and_(status.in_(('selesai','gugur')),approved>0,remaining>0),'ditutup'),else_=status)


async def pools(db,user):
    admin=can_see_financials(user);wid=user.default_warehouse_id
    loc=locations();a=aliased(loc);b=aliased(loc)
    default=await db.scalar(select(Warehouse.id).where(Warehouse.kode_fungsi=='g2',Warehouse.aktif.is_(True)))
    origin=lokasi(M);target=func.coalesce(P.tujuan_warehouse_id,Silo.warehouse_id,default)
    allocated=select(func.coalesce(func.sum(I.berat_kg),0)).join(J,J.id==I.pengiriman_id).where(I.permintaan_id==P.id,J.status!='dibatalkan').correlate(P).scalar_subquery()
    done=select(func.coalesce(func.sum(I.berat_kg),0)).join(J,J.id==I.pengiriman_id).where(I.permintaan_id==P.id,J.status=='selesai').correlate(P).scalar_subquery()
    remaining=func.greatest(0,func.coalesce(P.berat_setuju_kg,0)-allocated)
    phase=pk_phase(P.status,P.berat_setuju_kg,remaining,done,allocated-done)
    pk=select(*columns('pk',P.id,literal(0),P.id,P.waktu_minta,P.status,phase,literal('pk_giling'),origin,target,P.silo_id,
        text(M.kode_proses,owner_name(),User.nama,a.c.warehouse,a.c.site,b.c.warehouse,b.c.site,Silo.nama_silo,func.concat(case((P.kunci_transfer.startswith('transfer-perintah:'),'Perintah #'),else_='Permintaan #'),P.id)))).select_from(P).join(M,M.id==P.milling_process_id).outerjoin(Silo,Silo.id==P.silo_id).outerjoin(a,a.c.id==origin).outerjoin(b,b.c.id==target).outerjoin(Jasa,Jasa.id==P.jasa_id).outerjoin(Pelanggan,Pelanggan.id==Jasa.pelanggan_id).outerjoin(User,User.id==P.diminta_oleh).where(or_(P.status.in_(('diminta','disetujui')),P.bertahap.is_(True)))
    if not admin:pk=pk.where(or_(origin==wid,and_(target==wid,or_(P.jasa_id.is_(None),and_(a.c.company.is_not(None),a.c.company==b.c.company)))))
    a=aliased(loc);b=aliased(loc)
    used=select(func.coalesce(func.sum(B.jumlah),0)).join(T,T.id==B.transfer_id).where(B.permintaan_id==R.id,T.status=='selesai').correlate(R).scalar_subquery()
    phase=pk_phase(R.status,R.jumlah_setuju,func.greatest(0,R.jumlah_setuju-used),used,literal(0))
    source=text(func.concat(R.sumber['label'].as_string(),' · ',R.sumber['kode'].as_string()),R.sumber['pemilik'].as_string())
    goods=select(*columns('barang',R.id,literal(0),-R.id,R.waktu_minta,R.status,phase,R.sumber_jenis,R.asal_id,R.tujuan_id,cast(literal(None),Integer),
        text(source,User.nama,a.c.warehouse,a.c.site,b.c.warehouse,b.c.site,case((R.kunci.startswith('transfer-perintah:'),'Perintah'),else_=''),document('PTR-',R.waktu_minta,R.id)))).select_from(R).outerjoin(a,a.c.id==R.asal_id).outerjoin(b,b.c.id==R.tujuan_id).outerjoin(User,User.id==R.diminta_oleh)
    if not admin:goods=goods.where(or_(R.asal_id==wid,R.tujuan_id==wid))
    requests=union_all(pk,goods).subquery()
    a=aliased(loc);b=aliased(loc)
    pk_status=case((and_(J.status=='selesai',I.berat_kg==0),'dibatalkan'),else_=J.status)
    container_kind=case((T.id.is_not(None),'barang'),else_='pk');container_id=func.coalesce(T.id,J.id)
    pk_history=select(*columns(container_kind,container_id,I.id,P.id,func.coalesce(L.waktu,J.waktu),pk_status,pk_status,literal('pk_giling'),J.asal_id,J.tujuan_id,J.silo_id,
        text(M.kode_proses,owner_name(),a.c.warehouse,a.c.site,b.c.warehouse,b.c.site,Silo.nama_silo,J.nomor_polisi,J.nama_sopir,L.kode_transfer,case((T.id.is_not(None),document('TRF-',T.waktu,T.id)),else_=''),'Transfer #',J.id),
        case((J.status=='selesai',I.berat_kg),else_=0))).select_from(I).join(J,J.id==I.pengiriman_id).join(P,P.id==I.permintaan_id).join(M,M.id==P.milling_process_id).outerjoin(L,L.id==I.internal_transfer_id).outerjoin(T,T.pengiriman_pk_id==J.id).outerjoin(Silo,Silo.id==J.silo_id).outerjoin(a,a.c.id==J.asal_id).outerjoin(b,b.c.id==J.tujuan_id).outerjoin(Jasa,Jasa.id==J.jasa_id).outerjoin(Pelanggan,Pelanggan.id==Jasa.pelanggan_id)
    if not admin:pk_history=pk_history.where(or_(J.asal_id==wid,and_(J.tujuan_id==wid,or_(J.jasa_id.is_(None),and_(a.c.company.is_not(None),a.c.company==b.c.company)))))
    a=aliased(loc);b=aliased(loc)
    effective=case((and_(T.status=='selesai',B.jumlah==0),'dibatalkan'),else_=T.status)
    bulk_history=select(*columns('barang',T.id,-B.id,-R.id,T.waktu,effective,effective,R.sumber_jenis,T.asal_id,T.tujuan_id,cast(literal(None),Integer),
        text(source,a.c.warehouse,a.c.site,b.c.warehouse,b.c.site,document('TRF-',T.waktu,T.id)),
        case((T.status=='selesai',func.coalesce(B.berat_kg,0)),else_=0),
        case((and_(T.status=='selesai',R.satuan=='lembar'),B.jumlah),else_=0))).select_from(B).join(T,T.id==B.transfer_id).join(R,R.id==B.permintaan_id).outerjoin(a,a.c.id==T.asal_id).outerjoin(b,b.c.id==T.tujuan_id)
    if not admin:bulk_history=bulk_history.where(or_(T.asal_id==wid,T.tujuan_id==wid))
    a=aliased(loc);b=aliased(loc)
    old_origin=func.coalesce(L.asal_warehouse_id,lokasi(M));old_target=lokasi(L)
    old_status=case((L.status=='terkirim','selesai'),else_='dibatalkan')
    old_history=select(*columns('lama',L.id,literal(0),cast(literal(None),Integer),L.waktu,old_status,old_status,literal('pk_giling'),old_origin,old_target,L.silo_id,
        text(L.kode_transfer,M.kode_proses,owner_name(),a.c.warehouse,a.c.site,b.c.warehouse,b.c.site,Silo.nama_silo),case((L.status=='terkirim',L.berat_kg),else_=0))).select_from(L).join(M,M.id==L.milling_process_id).outerjoin(Silo,Silo.id==L.silo_id).outerjoin(a,a.c.id==old_origin).outerjoin(b,b.c.id==old_target).outerjoin(Jasa,Jasa.id==L.jasa_id).outerjoin(Pelanggan,Pelanggan.id==Jasa.pelanggan_id).where(~select(I.id).where(I.internal_transfer_id==L.id).exists())
    if not admin:old_history=old_history.where(or_(old_origin==wid,and_(old_target==wid,L.jasa_id.is_(None))))
    return requests,union_all(pk_history,bulk_history,old_history).subquery()


def filtered(pool,*,q='',status='',origin='',target='',goods='',history=False):
    cond=[]
    if q:
        escaped=q.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')
        cond.append(pool.c.text.ilike('%'+escaped+'%',escape='\\'))
    if status=='aktif' and not history:cond.append(pool.c.status.in_(ACTIVE))
    elif status=='selesai_ditutup' and not history:cond.append(pool.c.status.in_(ENDED))
    elif status=='perlu_transfer' and not history:cond.append(pool.c.status.in_(('disetujui','dikirim')))
    elif status:cond.append((pool.c.status if history else pool.c.phase)==status)
    if origin:cond.append(pool.c.origin==int(origin))
    if target:
        if target=='ditumpuk':cond.append(pool.c.silo.is_(None))
        elif target.startswith('silo:'):cond.append(pool.c.silo==int(target[5:]))
        elif target.startswith('gudang:'):cond.extend([pool.c.target==int(target[7:]),pool.c.silo.is_(None)])
        else:raise ValueError('Pilih tujuan dari filter Transfer.')
    if goods:cond.append(pool.c.goods==goods)
    return select(pool).where(*cond)


async def page(db,pool,filters,*,number=1,size=20,history=False):
    if size not in SIZES:raise ValueError('Pilih10,20,50atau100 catatan per halaman.')
    if not 1<=number<=100000:raise ValueError('Halaman Transfer tidak sah.')
    f=filtered(pool,**filters,history=history).subquery()
    total=await db.scalar(select(func.count()).select_from(f))
    pages=max(1,(total+size-1)//size);number=min(number,pages)
    order=(f.c.when.desc(),f.c.kind,f.c.container.desc(),f.c.item) if history else (f.c.when,f.c.kind,f.c.container)
    rows=[dict(r) for r in (await db.execute(select(f).order_by(*order).limit(size).offset((number-1)*size))).mappings()]
    meta=dict(total=total,page=number,size=size,pages=pages,from_item=(number-1)*size+1 if total else 0,to_item=min(number*size,total))
    if history:
        totals=(await db.execute(select(func.coalesce(func.sum(f.c.kg),0),func.coalesce(func.sum(f.c.sheets),0),func.count().filter(f.c.status=='dibatalkan')))).one()
        meta['totals']=dict(kg=str(totals[0]),sheets=str(totals[1]),cancelled=totals[2])
    return rows,meta


async def plan(db,*,user,params):
    requests,history=await pools(db,user)
    tab=params.get('tab','permintaan');tab=tab if tab in ('permintaan','riwayat') else 'permintaan'
    filters=dict(q=params.get('cari','').strip()[:200],status=params.get('status','aktif' if tab=='permintaan' else ''),origin=params.get('asal',''),target=params.get('tujuan',''),goods=params.get('jenis',''))
    number=int(params.get('halaman','1'));size=int(params.get('per_halaman','20'))
    active=await db.scalar(select(func.count()).select_from(requests).where(requests.c.status.in_(ACTIVE)))
    ended=await db.scalar(select(func.count()).select_from(requests).where(requests.c.status.in_(ENDED)))
    all_requests=await db.scalar(select(func.count()).select_from(requests));all_history=await db.scalar(select(func.count()).select_from(history))
    rows,meta=await page(db,history if tab=='riwayat' else requests,filters,number=number,size=size,history=tab=='riwayat')
    meta.update(tab=tab,group_counts=dict(active=active,ended=ended,requests=all_requests,history=all_history))
    req_pk=set();req_barang=set();journeys=dict(pk=set(),barang=set(),lama=set())
    history_keys=[];request_ids=[]
    for row in rows:
        rid=row['request']
        if rid is not None:(req_pk if rid>0 else req_barang).add(abs(rid))
        if tab=='permintaan':request_ids.append(rid)
        else:
            journeys[row['kind']].add(row['container']);history_keys.append((row['kind'],row['container'],row['item']))
    # Deep links load only the requested record in addition to the visible page.
    selected=params.get('seleksi','').split(',') if params.get('seleksi') else []
    if len(selected)>50:raise ValueError('Pilih maksimal50 permintaan.')
    for raw in selected:
        rid=int(raw)
        if not rid or abs(rid)>2147483647:raise ValueError('Pilihan permintaan tidak sah.')
        (req_pk if rid>0 else req_barang).add(abs(rid))
    if params.get('permintaan'):
        rid=int(params['permintaan']);(req_pk if rid>0 else req_barang).add(abs(rid))
    if params.get('pengiriman'):
        jid=int(params['pengiriman']);journeys['pk' if jid>0 else 'barang'].add(abs(jid))
    # Hydrate references for a selected journey/detail, never all requests.
    linked=set((await db.scalars(select(T.pengiriman_pk_id).where(T.id.in_(journeys['barang']),T.pengiriman_pk_id.is_not(None)))).all())
    req_pk.update((await db.scalars(select(I.permintaan_id).where(I.pengiriman_id.in_(journeys['pk']|linked)))).all())
    req_barang.update((await db.scalars(select(B.permintaan_id).where(B.transfer_id.in_(journeys['barang'])))).all())
    return dict(meta=meta,request_pk=req_pk,request_barang=req_barang,journeys=journeys,request_ids=request_ids,history_keys=history_keys)


def present(selection,data):
    """Page presentation references; the SQL-selected identity controls membership."""
    records={}
    for j in data['pengiriman']:
        kind='lama' if j.get('lama') else 'barang' if j['id']<0 else 'pk'
        container=int(j['id'].split(':')[1]) if kind=='lama' else abs(j['id'])
        for item in j['items']:
            key=(kind,container,item.get('id',0))
            status='dibatalkan' if j['status']=='selesai' and D(item.get('jumlah',item.get('berat_kg')))==0 else j['status']
            records[key]={**j,'status':status,'items':[item],'item':item,'nomor':item.get('nomor') or j.get('nomor') or f"Transfer #{j['id']}",
                          'waktu':item.get('waktu') or j['waktu'],'baris_kunci':':'.join(map(str,key))}
    return {**selection['meta'],'request_ids':selection['request_ids'],
            'history_rows':[records[key] for key in selection['history_keys'] if key in records]}
