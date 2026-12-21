"""Koreksi penerimaan retur terikat; tiket dan pengiriman asli tidak ditulis."""
from copy import deepcopy
from dataclasses import asdict
from decimal import Decimal as D
from sqlalchemy import select, or_
from app.models import (CustomerReturn as M, CustomerReturnItem as Item, Peristiwa,
    OutgoingRecord, OutgoingItem, FinishedGoodsStock as FG, ByproductStock as BP,
    PkGudang2Intake as PK, ProyeksiPkMasukG2 as Proyeksi, InternalTransfer,
    MillingProcess, GabahKeringLot, BrokenKeSilo, HasilSampingKeSilo,
    PermintaanTransferBarang)
from app.penggilingan.inventory.models import ReturRincian, ReturPemeriksaanLog
from app.services import peristiwa as buku, koreksi_persediaan_dasar as d
from app.services import retur_pengajuan as native
from app.services.kepemilikan import raw
from app.services.cakupan_fasilitas import boleh_objek, batas
from app.models.cermin import TERMASUK_DIBATALKAN
from app.database import now_local

ASAL = 'retur_pelanggan_asal_terikat'
JENIS = 'koreksi_retur_pelanggan'
STOK = {'barang':FG, 'curah':BP, 'pk':PK}


async def cuplikan(db, receipt, rincian, bindings, *, lock=False):
    result = dict(penerimaan=raw(receipt), pengajuan=raw(rincian), barang=[])
    actual=set((await db.scalars(select(Item.id).where(Item.customer_return_id==receipt.id))).all())
    if actual!={x['item_id'] for x in bindings}:
        raise ValueError('Rincian penerimaan tidak sama dengan identitas asal terikat.')
    for bind in sorted(bindings, key=lambda x:x['item_id']):
        item = await db.get(Item, bind['item_id'], populate_existing=True)
        if item is None or item.customer_return_id != receipt.id:
            raise ValueError('Identitas item penerimaan tidak lengkap.')
        out = await db.get(OutgoingItem, item.outgoing_item_id, populate_existing=True)
        if out is None or out.outgoing_record_id != rincian.outgoing_record_id:
            raise ValueError('Identitas pengiriman asal tidak sesuai.')
        stock = None
        if bind.get('stock_type'):
            model = STOK[bind['stock_type']]
            q = select(model).where(model.id == bind['stock_id']).execution_options(populate_existing=True,
                **({TERMASUK_DIBATALKAN:True} if model is PK else {}))
            stock = await db.scalar(q.with_for_update() if lock else q)
            if stock is None: raise ValueError('Stok penerimaan tidak ditemukan.')
        projection = await db.get(Proyeksi, stock.peristiwa_id, populate_existing=True) if isinstance(stock, PK) else None
        result['barang'].append(dict(**bind, item=raw(item), asal=raw(out),
            stok=raw(stock) if stock is not None else None,
            proyeksi=raw(projection) if projection is not None else None))
    return result


async def catat_asal(db, receipt, rincian, bindings, user):
    await db.flush()
    for row in (receipt,rincian): await db.refresh(row)
    initial = await cuplikan(db, receipt, rincian, bindings)
    return await buku.catat(db, jenis=ASAL, pelaku_id=user.id,
        kunci_kiriman=f'{ASAL}:{receipt.id}', terapkan=False,
        muatan=dict(ident=receipt.id, bindings=bindings, awal=initial))


async def ambil(db, ident, user, *, lock=False):
    d.izin(user)
    if lock:
        from app.services.barang_keluar import _kunci_saldo_keluar
        await _kunci_saldo_keluar(db)
    receipt = await db.get(M, ident, populate_existing=True)
    if receipt is None: raise ValueError('Penerimaan retur tidak ditemukan.')
    rincian = await db.scalar(select(ReturRincian).where(ReturRincian.customer_return_id == ident))
    if not rincian or not rincian.outgoing_record_id:
        raise ValueError('Penerimaan lama belum mempunyai hubungan pengiriman asal yang dapat dibuktikan.')
    if not await boleh_objek(db, user, OutgoingRecord, rincian.outgoing_record_id):
        raise ValueError('Retur tidak tersedia dalam cakupan ini.')
    if lock:
        await db.scalar(select(OutgoingRecord).where(OutgoingRecord.id == rincian.outgoing_record_id).with_for_update())
        rincian = await db.scalar(select(ReturRincian).where(ReturRincian.id == rincian.id)
            .with_for_update().execution_options(populate_existing=True))
        receipt = await db.scalar(select(M).where(M.id == ident).with_for_update().execution_options(populate_existing=True))
    origin = await db.scalar(select(Peristiwa).where(Peristiwa.jenis == ASAL,
        Peristiwa.kunci_kiriman == f'{ASAL}:{ident}'))
    last = await d.terakhir(db, JENIS, ident)
    current = await cuplikan(db,receipt,rincian,origin.muatan['bindings'],lock=lock) if origin else None
    if current:
        for row in current['barang']:
            if row['stock_type']:
                model=STOK[row['stock_type']]
                # Native cancelled-mirror visibility only; the exact same
                # warehouse predicate and all tenant fences still apply.
                scoped=await db.scalar(select(model.id).where(model.id==row['stock_id'],batas(user,model))
                    .execution_options(**({TERMASUK_DIBATALKAN:True} if model is PK else {})))
                if not scoped:raise ValueError('Stok retur tidak tersedia dalam cakupan ini.')
            model = MillingProcess if row['asal']['item_type']=='pk_langsung' else GabahKeringLot if row['asal']['item_type']=='gabah_langsung' else None
            source = row['asal'].get('milling_process_id' if model is MillingProcess else 'gabah_kering_lot_id')
            if model and (not source or not await boleh_objek(db,user,model,source)):
                raise ValueError('Bahan retur tidak tersedia dalam cakupan ini.')
    return receipt,rincian,origin,last,current


async def penghalang(db, receipt, rincian, origin, last, current):
    if last and last.muatan['aksi']=='batal': return 'Penerimaan sudah dibatalkan. Tiket dan audit tetap disimpan; stok tidak dipulihkan dua kali.'
    if not origin: return 'Catatan lama belum mengikat semua stok hasil penerimaan. Jumlah dan pembatalan ditahan; catatan penjelasan masih dapat diperbaiki.'
    if not native.RETUR_AKTUAL_AKTIF and any(
            x['stock_type']=='barang' and (x.get('stok') or {}).get('curah_kemas_ulang')
            for x in current['barang']):
        return native.PESAN_AKTUAL_NONAKTIF
    expected = last.muatan.get('dasar_fisik',last.muatan['sesudah']) if last else origin.muatan['awal']
    if current != expected: return 'Penerimaan, stok atau asal telah berubah. Rekonsiliasi pemakaian hilir dahulu.'
    for model,kind in ((FG,'barang'),(BP,'curah')):
        bound={x['stock_id'] for x in current['barang'] if x['stock_type']==kind}
        actual=set((await db.scalars(select(model.id).where(model.source_type=='retur',model.source_id==receipt.id))).all())
        if actual!=bound:return 'Ada pecahan atau stok turunan lain dari penerimaan ini. Rekonsiliasi sumber dahulu.'
    if await d.audit_lain(db, M, receipt.id, origin.waktu, JENIS): return 'Penerimaan mempunyai perubahan lain di luar koreksi ini.'
    for x in current['barang']:
        out=x['asal'];kind=out['item_type'];stock=await db.get(STOK[x['stock_type']],x['stock_id']) if x['stock_type'] else None
        if stock is not None and await d.audit_lain(db, type(stock), stock.id, origin.waktu, JENIS):
            return 'Stok penerimaan mempunyai riwayat perubahan lain.'
        if isinstance(stock, FG):
            reason=await d.pool_fg(db,stock,sejak=origin.waktu,kecuali_keluar=rincian.outgoing_record_id)
            if reason:return reason
        elif isinstance(stock,BP):
            if await db.scalar(select(OutgoingItem.id).join(OutgoingRecord).where(
                OutgoingRecord.id!=rincian.outgoing_record_id,OutgoingItem.jasa_id==stock.jasa_id,
                OutgoingItem.jenis_byproduct==stock.jenis_produk).limit(1)):
                return 'Curah retur mempunyai pengiriman/pengambilan lain.'
            if await db.scalar(select(BrokenKeSilo.id).where(BrokenKeSilo.byproduct_stock_id==stock.id).limit(1)):
                return 'Curah retur mempunyai riwayat masuk silo.'
            if await db.scalar(select(HasilSampingKeSilo.id).where(HasilSampingKeSilo.byproduct_stock_id==stock.id).limit(1)):
                return 'Curah retur mempunyai riwayat masuk silo.'
            if await db.scalar(select(Peristiwa.id).where(Peristiwa.jenis=='pindah_kepemilikan_rinci',
                Peristiwa.waktu>=origin.waktu,Peristiwa.muatan['kind'].as_string()=='curah',
                Peristiwa.muatan['identity']['jenis'].as_string()==stock.jenis_produk).limit(1)):
                return 'Pool curah mempunyai riwayat pindah kepemilikan.'
        elif isinstance(stock,PK):
            if stock.sumber_tipe!='retur' or stock.dibatalkan_pada or stock.tujuan!='ditumpuk' or not x['proyeksi']:
                return 'Pemasukan PK retur tidak lagi utuh di tumpukan asal.'
            from app.services.undo import _tolak_bila_pk_sudah_dipakai, UndoError
            from app.services.pk_persediaan import pastikan_sumber_tidak_diubah
            try:
                await pastikan_sumber_tidak_diubah(db,'tumpukan:'+str(stock.id))
                await _tolak_bila_pk_sudah_dipakai(db,stock,'Tumpukan retur')
            except (ValueError,UndoError) as exc:return str(exc)
            if await db.scalar(select(OutgoingItem.id).join(OutgoingRecord).where(
                OutgoingRecord.id!=rincian.outgoing_record_id,OutgoingItem.item_type=='pk_g2',
                OutgoingItem.jasa_id==stock.jasa_id).limit(1)):
                return 'Pool PK Gudang 2 mempunyai pengiriman lain.'
        elif kind in ('pk_langsung','gabah_langsung'):
            model=MillingProcess if kind=='pk_langsung' else GabahKeringLot
            sid=out['milling_process_id'] if kind=='pk_langsung' else out['gabah_kering_lot_id']
            if await d.audit_lain(db,model,sid,origin.waktu,JENIS): return 'Asal bahan mempunyai perubahan sesudah retur.'
            column=OutgoingItem.milling_process_id if kind=='pk_langsung' else OutgoingItem.gabah_kering_lot_id
            if await db.scalar(select(OutgoingItem.id).join(OutgoingRecord).where(column==sid,
                OutgoingRecord.id!=rincian.outgoing_record_id).limit(1)):
                return 'Bahan yang kembali mempunyai pemakaian/pengiriman berikutnya.'
            if kind=='pk_langsung':
                if await db.scalar(select(InternalTransfer.id).where(InternalTransfer.milling_process_id==sid).limit(1)):
                    return 'PK retur mempunyai transfer berikutnya.'
                from app.services.pk_persediaan import pastikan_sumber_tidak_diubah
                try:await pastikan_sumber_tidak_diubah(db,'giling:'+str(sid))
                except ValueError as exc:return str(exc)
            else:
                from app.models import GabahKeringBongkar
                if await db.scalar(select(GabahKeringBongkar.id).where(GabahKeringBongkar.gabah_kering_lot_id==sid).limit(1)):
                    return 'Gabah retur mempunyai pembongkaran atau pemakaian berikutnya.'
        if stock is not None and await db.scalar(select(PermintaanTransferBarang.id).where(
            PermintaanTransferBarang.sumber_jenis.in_(('barang','curah_barang') if isinstance(stock,FG) else ('curah',) if isinstance(stock,BP) else ('pk_tumpukan',)),
            PermintaanTransferBarang.sumber_id==str(stock.id)).limit(1)):
            return 'Stok penerimaan mempunyai permintaan/riwayat transfer lokasi.'
        from app.models.retur_supplier import ReturSupplierItem
        if isinstance(stock,BP) and await db.scalar(select(ReturSupplierItem.id).where(
            ReturSupplierItem.byproduct_stock_id==stock.id).limit(1)):
            return 'Stok curah mempunyai retur supplier.'
    return None


async def konteks(db,ident,user,*,lock=False):
    values=await ambil(db,ident,user,lock=lock)
    return (*values,await penghalang(db,*values))


def field_names(current):
    return ['jumlah_'+str(x['item']['id']) for x in current['barang']]


def barang_kemasan(row):
    return (row['asal']['item_type']=='finished_goods'
            and not (row.get('stok') or {}).get('curah_kemas_ulang',False))


async def data(db,ident,user):
    receipt,rincian,origin,last,current,reason=await konteks(db,ident,user)
    terminal=bool(last and last.muatan['aksi']=='batal')
    fields=[];values={}
    if not reason:
        for x in current['barang']:
            number=x['item']['jumlah_karung'] if barang_kemasan(x) else x['item']['berat_total_kg']
            name='jumlah_'+str(x['item']['id']);values[name]=str(number)
            fields.append(dict(name=name,label=f"Item pengiriman #{x['asal']['id']} · {'karung utuh' if barang_kemasan(x) else 'kg curah' if x['asal']['item_type']=='finished_goods' else 'kg'} yang benar",step='1' if barang_kemasan(x) else '0.01'))
    fields.append(dict(name='catatan',label='Catatan penerimaan',type='text'));values['catatan']=receipt.catatan or ''
    return dict(judul=f'Retur pelanggan {receipt.kode}',kembali=f'/retur/{ident}',
        alasan_terkunci=reason if terminal else None,boleh_batal=not reason,
        petunjuk=reason or 'Jumlah hanya dapat dikoreksi sebelum stok dipakai. Bobot rincian diperiksa kembali terhadap tiket aktif. Tiket timbang dan pengiriman asli tidak diubah.',
        values=values,fields=fields,request_fields=[*(field_names(current) if current else []),'catatan'],riwayat=list((await db.scalars(select(Peristiwa).where(
            Peristiwa.jenis==JENIS,Peristiwa.muatan['ident'].as_integer()==ident).order_by(Peristiwa.id.desc()).limit(20))).all()))


async def rencana(db,ident,user,req,*,lock=False):
    receipt,rincian,origin,last,current,reason=await konteks(db,ident,user,lock=lock)
    if last and last.muatan['aksi']=='batal':raise ValueError(reason)
    names=field_names(current) if not reason else []
    clean=d.isian(req,[*names,'catatan'])
    if len(clean['catatan'])>500:raise ValueError('Catatan penerimaan maksimal 500 karakter.')
    if clean['aksi']=='batal' and reason:raise ValueError(reason)
    before=current if current is not None else dict(penerimaan=raw(receipt),pengajuan=raw(rincian),barang=[])
    after=deepcopy(before)
    changed=False;quantity={}
    for x in before['barang'] if not reason else []:
        name='jumlah_'+str(x['item']['id']);value=d.jumlah(clean[name],bulat=barang_kemasan(x))
        if clean['aksi']=='batal' and value:raise ValueError('Untuk membatalkan isi semua jumlah 0.')
        old=D(x['item']['jumlah_karung'] if barang_kemasan(x) else x['item']['berat_total_kg'])
        changed=changed or value!=old
        quantity[x['asal']['id']]=format(value,'f')
    muatan=None;tiket_stamp=None
    if receipt.dasar_bobot_lokal and (changed or clean['aksi']=='batal'):
        from app.services import ticket_process_policy as policy
        import os
        if os.environ.get(policy.FLAG)!='1':raise ValueError('Perubahan stok retur lokal sementara dihentikan; catatan dan status tetap dapat dibaca.')
    if clean['aksi']=='batal':
        muatan=[]
    elif changed:
        # Native header/rincian/ticket lock order is unchanged. Only this
        # already authorized receipt may reuse its own unique ticket.
        parent=await native.kunci_asal(db,rincian.outgoing_record_id)
        tiket=(await native.kunci_tiket(db,rincian.timbangan_transaksi_id,parent.pelanggan_id,penerimaan_id=ident) if rincian.timbangan_transaksi_id is not None else None)
        if tiket is not None and tiket['status_tiket']!='SELESAI':raise ValueError('Koreksi jumlah memerlukan tiket timbang selesai dan aktif.')
        items,used=await native.sisa_asal(db,parent.id,kecuali=rincian.id)
        # An edit cannot introduce a new source/owner not in the receipt.
        old_payload={m['outgoing_item_id']:m for m in origin.muatan['awal']['pengajuan']['muatan']}
        old_payload.update({m['outgoing_item_id']:m for m in rincian.muatan})
        muatan=await native.susun_muatan(db,items,used,quantity,
            {i:m.get('packaging_material_id') for i,m in old_payload.items()},
            {i:m.get('jumlah_karung',0) for i,m in old_payload.items()},
            bentuk_item={i:native.bentuk_stok(m) for i,m in old_payload.items()})
        for m in muatan:m['catatan_item']=old_payload.get(m['outgoing_item_id'],{}).get('catatan_item','')
        if tiket is None:
            from app.services import retur_lokal
            result,proof=await retur_lokal.result(db,rincian,muatan,actor=user)
            if receipt.dasar_bobot_lokal!=proof:raise ValueError('Dasar bobot lokal tidak cocok dengan snapshot penerimaan.')
            after['penerimaan'].update(berat_rincian_kg=format(result.berat_rincian_kg.normalize(),'f'),berat_tiket_kg=None,timbang1_kg=None,timbang2_kg=None,selisih_kg=None)
        else:
            from app.services.retur_pemeriksaan import periksa_bobot,BarisBobot
            result=periksa_bobot([BarisBobot(D(m['berat_kg']),m['jumlah_karung'],
                D(m['tara_toleransi_kg']) if m.get('tara_toleransi_kg') is not None else None) for m in muatan],
                tiket_selesai=True,berat_tiket_kg=D(str(tiket['berat_barang_kg'])),pernah_selisih_besar=rincian.wajib_manual)
            if result.status not in ('sesuai','calon_manual'):
                raise ValueError('Rincian belum cocok dengan tiket: '+result.alasan+' Koreksi tiket melalui Pos Timbang bila diperlukan.')
            if result.wajib_manual and rincian.status_pemeriksaan!='diterima_manual':
                raise ValueError('Penerimaan memerlukan verifikasi manual yang sah sebelum koreksi jumlah.')
            tiket_stamp={key:str(tiket.get(key)) for key in ('id','kode','pelanggan_id','status_tiket','status_transaksi','timbang1_kg','timbang2_kg','berat_barang_kg','koreksi_timbang')}
            after['penerimaan'].update(berat_rincian_kg=format(result.berat_rincian_kg.normalize(),'f'),
                berat_tiket_kg=format(D(str(tiket['berat_barang_kg'])).normalize(),'f'),
                timbang1_kg=format(D(str(tiket['timbang1_kg'])).normalize(),'f'),
                timbang2_kg=format(D(str(tiket['timbang2_kg'])).normalize(),'f'),
                selisih_kg=format(result.selisih_kg.normalize(),'f'))
        after['pengajuan'].update(muatan=muatan,hasil_pemeriksaan=buku.bersih(dict(asdict(result),**({'dasar_bobot_lokal':proof} if tiket is None else {}))),status_pemeriksaan='diterima_manual')
    if muatan is not None:
        by_id={m['outgoing_item_id']:m for m in muatan}
        reductions={};capacity_delta={}
        for x in after['barang']:
            new=by_id.get(x['asal']['id']);kg=D(new['berat_kg']) if new else D(0);count=native.karung_stok(new) if new else 0
            x['item'].update(jumlah_karung=count,berat_total_kg=format(kg.normalize(),'f'))
            original=next(a for a in before['barang'] if a['item_id']==x['item_id'])
            removed=D(original['item']['berat_total_kg'])-kg
            if removed>0:
                source=x['asal']
                if x['stock_type']=='barang' and x['stok'].get('curah_kemas_ulang'):
                    # The origin snapshot and downstream-use guard above
                    # prove this exact loose batch is still untouched.
                    key=('curah_barang',x['stock_id'])
                    free=D(x['stok']['berat_total_kg'])
                elif x['stock_type']=='barang':
                    key=('barang',source['product_sku_id'],source['rice_quality_standard_id'],source['jasa_id'])
                    from app.penggilingan.inventory.finished_goods import hitung_stok_finished_goods
                    free=(await hitung_stok_finished_goods(db,source['product_sku_id'],source['rice_quality_standard_id'],jasa_id=source['jasa_id']))['kg']
                elif x['stock_type']=='curah':
                    key=('curah',source['jenis_byproduct'],source['jasa_id'])
                    from app.penggilingan.inventory.finished_goods import hitung_stok_byproduct_curah
                    free=await hitung_stok_byproduct_curah(db,source['jenis_byproduct'],jasa_id=source['jasa_id'])
                elif x['stock_type']=='pk':
                    key=('pk',x['stok']['warehouse_id'],source['jasa_id'])
                    from app.penggilingan.gudang2.service import hitung_stok_tumpukan
                    free=await hitung_stok_tumpukan(db,jasa_id=source['jasa_id'],warehouse_id=x['stok']['warehouse_id'])
                elif source['item_type']=='pk_langsung':
                    key=('pk-g1',source['milling_process_id'],source['jasa_id'])
                    from app.services.transfer import saldo_pk
                    free=await saldo_pk(db,source['milling_process_id'])
                else:
                    key=('gabah',source['gabah_kering_lot_id'],source['jasa_id'])
                    from app.penggilingan.gudang1.services.gabah_kering import saldo_gabah_kering
                    free=await saldo_gabah_kering(db,source['gabah_kering_lot_id'])
                # No epsilon, owner aggregation or clamping can create stock.
                reductions[key]=reductions.get(key,D(0))+removed
                if D(str(free))<reductions[key]:
                    raise ValueError('Saldo bebas sumber tidak mencukupi untuk mengurangi penerimaan; periksa pemakaian hilir.')
            if x['stock_type']=='barang':x['stok'].update(jumlah_karung=count,berat_total_kg=format(kg.normalize(),'f'))
            elif x['stock_type']=='curah':x['stok']['berat_kg']=format(kg.normalize(),'f')
            elif x['stock_type']=='pk':
                wid=x['stok']['warehouse_id']
                capacity_delta[wid]=capacity_delta.get(wid,D(0))+kg-D(x['stok']['berat_kg'])
                if clean['aksi']=='batal':
                    # Native positive-weight constraints also apply to
                    # cancelled rows. The counter-event removes availability;
                    # the recorded weight remains evidence, as in native undo.
                    x['stok']['dibatalkan_pada']='pada_simpan';x['proyeksi']['status']='dibatalkan'
                else:
                    if not kg:raise ValueError('Baris PK harus tetap positif saat Ubah. Untuk melepas penerimaan gunakan Batalkan catatan.')
                    x['stok']['berat_kg']=format(kg.normalize(),'f')
                    x['proyeksi']['berat_kg']=format(kg.normalize(),'f')
        for wid,delta in capacity_delta.items():
            if delta>0:
                from app.penggilingan.gudang2.service import _guard_kapasitas_tumpukan
                await _guard_kapasitas_tumpukan(db,float(delta),warehouse_id=wid)
        if clean['aksi']=='batal':
            after['penerimaan'].update(berat_rincian_kg='0',selisih_kg=after['penerimaan']['berat_tiket_kg'])
            after['pengajuan']['status_pemeriksaan']='dibatalkan'
    after['penerimaan']['catatan']=clean['catatan'] or None
    after['pengajuan']['catatan']=clean['catatan'] or None
    if after==before:raise ValueError('Tidak ada perubahan pada penerimaan.')
    physical=None
    if origin and not changed and clean['aksi']=='ubah':
        # A note correction must never silently rebind altered stock. Keep
        # the last verified physical state, changing only the two note fields.
        physical=deepcopy(last.muatan.get('dasar_fisik',last.muatan['sesudah']) if last else origin.muatan['awal'])
        physical['penerimaan']['catatan']=clean['catatan'] or None
        physical['pengajuan']['catatan']=clean['catatan'] or None
    impact=[f"Bobot rincian: {d.kg(before['penerimaan']['berat_rincian_kg'])} → {d.kg(after['penerimaan']['berat_rincian_kg'])} kg",
        'Catatan penerimaan diperbarui; tiket timbang dan pengiriman tidak ditulis.']
    if clean['aksi']=='batal':impact.append('Seluruh stok hasil penerimaan dilepas dalam satu transaksi. Tiket tetap terikat pada bukti ini dan tidak diterima ulang.')
    return dict(ident=ident,actor_id=user.id,origin_id=origin.id if origin else None,versi=last.id if last else origin.id if origin else 0,
        **clean,sebelum=before,sesudah=after,dasar_fisik=physical,tiket=tiket_stamp,dampak=impact)


async def simpan(db,ident,user,req,*,dasar,kunci):
    receipt,rincian,origin,last,current=await ambil(db,ident,user,lock=True)
    # Replay validates the original field set even if stock is now used or
    # the receipt was cancelled. Auth and object scope always precede it.
    if not isinstance(req,dict):raise ValueError('Isian tidak sah.')
    clean=d.isian(req,[x for x in req if x not in ('aksi','alasan')])
    key,previous=await d.replay(db,JENIS,ident,user,clean,dasar,kunci)
    if previous:return previous
    plan=await rencana(db,ident,user,clean,lock=True)
    d.periksa_cap(plan,dasar)
    after=plan['sesudah'];before=plan['sebelum']
    for name in ('catatan','berat_rincian_kg','berat_tiket_kg','timbang1_kg','timbang2_kg','selisih_kg'):
        value=after['penerimaan'][name]
        setattr(receipt,name,D(value) if value is not None and name.endswith('_kg') else value)
    rincian.catatan=after['pengajuan']['catatan']
    rincian.muatan=after['pengajuan']['muatan']
    rincian.hasil_pemeriksaan=after['pengajuan']['hasil_pemeriksaan']
    rincian.status_pemeriksaan=after['pengajuan']['status_pemeriksaan']
    from app.services.activity_log import log_activity
    for old,new in zip(before['barang'],after['barang']):
        if old==new:continue
        item=await db.get(Item,new['item_id'])
        item.jumlah_karung=new['item']['jumlah_karung'];item.berat_total_kg=D(new['item']['berat_total_kg'])
        if not new['stock_type']:continue
        stock=await db.get(STOK[new['stock_type']],new['stock_id'])
        if new['stock_type']=='barang':stock.jumlah_karung=new['stok']['jumlah_karung'];stock.berat_total_kg=D(new['stok']['berat_total_kg'])
        elif new['stock_type']=='curah':stock.berat_kg=D(new['stok']['berat_kg'])
        else:
            from app.models.peristiwa import PK_MASUK_G2_KOREKSI_BOBOT,PK_MASUK_G2_DIBATALKAN
            stock.berat_kg=D(new['stok']['berat_kg'])
            if plan['aksi']=='batal':
                stock.dibatalkan_pada=now_local()
                await buku.batalkan(db,jenis_lawan=PK_MASUK_G2_DIBATALKAN,peristiwa_id=stock.peristiwa_id,pelaku_id=user.id,
                    muatan=dict(intake_id=stock.id,alasan=clean['alasan'],penerimaan_id=ident))
            elif old['stok']['berat_kg']!=new['stok']['berat_kg']:
                await buku.catat(db,jenis=PK_MASUK_G2_KOREKSI_BOBOT,pelaku_id=user.id,
                    kunci_kiriman=key+f':pk:{stock.id}',muatan=dict(peristiwa_asal_id=stock.peristiwa_id,
                        intake_id=stock.id,berat_baru_kg=str(stock.berat_kg),alasan=clean['alasan'],penerimaan_id=ident))
        if old['stok']!=new['stok']:
            await log_activity(db,table_name=type(stock).__tablename__,record_id=stock.id,action='UPDATE',
                changed_by=user.id,aksi=JENIS,alasan=clean['alasan'],old_value=str(old['stok']),new_value=str(new['stok']))
    db.add(ReturPemeriksaanLog(retur_rincian_id=rincian.id,pelaku_id=user.id,waktu=now_local(),
        aksi='koreksi_penerimaan' if plan['aksi']=='ubah' else 'batal_penerimaan',alasan=clean['alasan'][:500],
        sebelum=before['pengajuan'],sesudah=after['pengajuan']))
    await db.flush()
    for row in (receipt,rincian):await db.refresh(row)
    plan['sesudah']=await cuplikan(db,receipt,rincian,origin.muatan['bindings']) if origin else dict(penerimaan=raw(receipt),pengajuan=raw(rincian),barang=[])
    if plan['dasar_fisik'] is None:plan['dasar_fisik']=plan['sesudah']
    return await d.catat(db,JENIS,ident,user,plan,clean,dasar,key,M)
