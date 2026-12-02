"""Koreksi packing/curah yang asalnya terikat; FG tetap sumber saldo tunggal.

Tidak menebak identitas dari log lama. Caller memegang transaksi dan commit.
"""
import hmac
import re
from decimal import Decimal as D, InvalidOperation
from sqlalchemy import select, or_, func
from app.models import (FinishedGoodsStock as FG, ProductSku, PackageSize,
    PolishingProcess, Peristiwa, ActivityLog, Jasa, KemasUlang, OutgoingItem,
    OutgoingRecord, BerasKeSilo, PermintaanTransferBarang)
from app.services import peristiwa as buku
from app.services.kepemilikan import raw, fingerprint
from app.services.koreksi_pengiriman import cap
from app.services.koreksi_bahan_berjalan import angka
from app.services.activity_log import log_activity
from app.services.cakupan_fasilitas import boleh_objek
from app.peran import can_see_financials

ASAL = 'packing_asal_terikat'
KOREKSI = 'koreksi_packing_manual'


async def catat_asal(db, row, user):
    """Hanya dipanggil di dua writer native, atomik dengan FG yang baru."""
    await db.flush()
    await db.refresh(row)
    return await buku.catat(db, jenis=ASAL, pelaku_id=user.id,
        kunci_kiriman=f'{ASAL}:{row.id}',
        muatan={'stok_id': row.id, 'awal': raw(row)}, terapkan=False)


async def ambil(db, ident, user, *, lock=False):
    if not user or user.status != 'aktif' or not can_see_financials(user):
        raise PermissionError('Koreksi packing hanya untuk Admin/Super Admin pada peran efektifnya.')
    if lock:
        from app.services.barang_keluar import _kunci_saldo_keluar
        await _kunci_saldo_keluar(db)
    # Read source identity, then lock in the same global -> process -> FG order
    # as packing. The global lock prevents native mutations between these reads.
    row = await db.get(FG, ident, populate_existing=True)
    if row is None or not await boleh_objek(db, user, FG, ident):
        raise ValueError('Catatan packing tidak tersedia dalam cakupan ini.')
    if lock and row.source_type == 'polishing':
        await db.scalar(select(PolishingProcess).where(PolishingProcess.id == row.source_id).with_for_update())
        row = await db.scalar(select(FG).where(FG.id == ident).with_for_update().execution_options(populate_existing=True))
    origin = await db.scalar(select(Peristiwa).where(Peristiwa.kunci_kiriman == f'{ASAL}:{ident}', Peristiwa.jenis == ASAL))
    last = await db.scalar(select(Peristiwa).where(Peristiwa.jenis == KOREKSI,
        Peristiwa.muatan['stok_id'].as_integer() == ident).order_by(Peristiwa.id.desc()).limit(1))
    return row, origin, last


async def penghalang(db, row, origin, last):
    if origin is None:
        return 'Catatan lama belum mempunyai bukti asal terikat. Koreksi otomatis ditahan; identitas tidak ditebak dari log lama.'
    if last and last.muatan['aksi'] == 'batal':
        return 'Catatan sudah dibatalkan. Bukti asal dan riwayatnya tetap disimpan.'
    expected = last.muatan['sesudah'] if last else origin.muatan['awal']
    if raw(row) != expected:
        return 'Stok sumber telah berubah di luar koreksi ini. Periksa pemakaian dan jejak sumber terlebih dahulu.'
    proc = await db.get(PolishingProcess, row.source_id) if row.source_type == 'polishing' else None
    if proc is None or proc.status not in ('proses','selesai'):
        return 'Sumber ini bukan packing manual hasil penyosohan yang didukung.'
    # Pool withdrawals have no FG foreign key; a positive pool balance is not
    # proof that this particular batch has never been used.
    from app.models import RiceQualityStandard
    from app.services.stok import jenis_produk
    sku = await db.get(ProductSku, row.product_sku_id)
    std = await db.get(RiceQualityStandard, row.rice_quality_standard_id) if row.rice_quality_standard_id else None
    kind = jenis_produk(sku.kategori, std.kode if std else None)
    pool = or_((OutgoingItem.product_sku_id == row.product_sku_id) &
        (OutgoingItem.rice_quality_standard_id == row.rice_quality_standard_id),
        (OutgoingItem.item_type == 'byproduct_curah') & (OutgoingItem.jenis_byproduct == kind))
    if await db.scalar(select(OutgoingItem.id).join(OutgoingRecord).where(
        pool, OutgoingItem.jasa_id == row.jasa_id, or_(OutgoingRecord.status != 'batal',
            func.coalesce(OutgoingItem.berat_kg,0) != 0,
            func.coalesce(OutgoingItem.jumlah_karung,0) != 0)).limit(1)):
        return 'Pool produk/pemilik mempunyai pengiriman atau pengambilan. Koreksi sumber ditahan.'
    same_source = select(FG.id).where(FG.source_type == row.source_type, FG.source_id == row.source_id)
    if await db.scalar(select(KemasUlang.id).where(KemasUlang.sumber_id.in_(same_source)).limit(1)):
        return 'Sumber proses mempunyai riwayat kemas ulang. Koreksi packing ditahan.'
    if await db.scalar(select(BerasKeSilo.id).where(BerasKeSilo.polishing_process_id == row.source_id).limit(1)):
        return 'Beras dari proses ini mempunyai riwayat masuk silo. Koreksi packing ditahan.'
    if await db.scalar(select(PermintaanTransferBarang.id).where(
        PermintaanTransferBarang.sumber_jenis.in_(('barang', 'curah_barang')),
        PermintaanTransferBarang.sumber_id == str(row.id)).limit(1)):
        return 'Sumber mempunyai permintaan atau riwayat transfer lokasi.'
    from app.models.retur_supplier import ReturSupplierItem
    if await db.scalar(select(ReturSupplierItem.id).where(or_(
        ReturSupplierItem.finished_goods_stock_id == row.id,
        (ReturSupplierItem.product_sku_id == row.product_sku_id) &
        (ReturSupplierItem.rice_quality_standard_id == row.rice_quality_standard_id))).limit(1)):
        return 'Sumber/pool mempunyai pengajuan atau riwayat retur supplier.'
    if await db.scalar(select(Peristiwa.id).where(Peristiwa.jenis == 'pindah_kepemilikan_rinci',
        Peristiwa.id > origin.id,
        Peristiwa.muatan['kind'].as_string().in_(('barang', 'curah_barang')),
        Peristiwa.muatan['identity']['sku'].as_integer() == row.product_sku_id,
        Peristiwa.muatan['identity']['std'].as_integer() == row.rice_quality_standard_id).limit(1)):
        return 'Pool produk mempunyai riwayat pindah kepemilikan setelah packing, termasuk yang telah dibatalkan.'
    # Includes corrections/undo that restore identical values (ABA). New
    # correction events themselves are checked separately through the chain.
    if await db.scalar(select(ActivityLog.id).where(ActivityLog.table_name == FG.__tablename__,
        ActivityLog.record_id == row.id,
        ActivityLog.action.in_(('UPDATE', 'DELETE')),
        or_(ActivityLog.aksi.is_(None), ActivityLog.aksi != KOREKSI), ActivityLog.waktu_perubahan >= origin.waktu).limit(1)):
        return 'Sumber memiliki perubahan lain yang harus direkonsiliasi sebelum koreksi packing.'
    return None


async def data(db, ident, user):
    row, origin, last = await ambil(db, ident, user)
    reason = await penghalang(db, row, origin, last)
    return dict(stok=row, alasan_terkunci=reason, versi=last.id if last else origin.id if origin else None,
        riwayat=list((await db.scalars(select(Peristiwa).where(Peristiwa.jenis == KOREKSI,
            Peristiwa.muatan['stok_id'].as_integer() == ident).order_by(Peristiwa.id.desc()).limit(20))).all()))


def isian(req):
    if req.get('aksi') not in ('ubah', 'batal'):
        raise ValueError('Pilih Ubah atau Batalkan catatan.')
    reason = str(req.get('alasan', '')).strip()
    if not 5 <= len(reason) <= 2000:
        raise ValueError('Isi alasan yang jelas, 5–2.000 karakter.')
    try:
        bound = D(str(req.get('jumlah')))
        if not bound.is_finite() or abs(bound) > D('9999999999.99'):
            raise ValueError('Jumlah harus finite dan dalam batas penyimpanan.')
        n = angka(req.get('jumlah'), 'Jumlah', nol=req['aksi'] == 'batal', presisi=2)
    except (InvalidOperation, TypeError) as e:
        raise ValueError('Jumlah tidak sah.') from e
    if n > D('9999999999.99') or req['aksi'] == 'batal' and n != 0:
        raise ValueError('Pembatalan harus bernilai nol; jumlah melebihi batas tidak diterima.')
    return dict(aksi=req['aksi'], jumlah=format(n, 'f'), alasan=reason)


async def rencana(db, ident, user, req, *, lock=False):
    clean = isian(req)
    row, origin, last = await ambil(db, ident, user, lock=lock)
    reason = await penghalang(db, row, origin, last)
    if reason: raise ValueError(reason)
    n = D(clean['jumlah'])
    sku = await db.get(ProductSku, row.product_sku_id)
    size = await db.get(PackageSize, sku.package_size_id)
    if not row.curah_kemas_ulang and n != n.to_integral_value():
        raise ValueError('Jumlah karung harus bilangan bulat.')
    if clean['aksi'] == 'ubah' and n <= 0:
        raise ValueError('Untuk mengosongkan catatan gunakan Batalkan catatan.')
    bags, weight = (0, n) if row.curah_kemas_ulang else (int(n), n * D(str(size.ukuran_kg)))
    if weight > D('9999999999.99'):
        raise ValueError('Bobot melebihi batas penyimpanan.')
    delta = weight - D(row.berat_total_kg)
    if clean['aksi'] == 'ubah' and bags == row.jumlah_karung and delta == 0:
        raise ValueError('Tidak ada perubahan jumlah pada catatan ini.')
    from app.penggilingan.inventory.finished_goods import saldo_packing
    from app.models import RiceQualityStandard
    proc = await db.get(PolishingProcess, row.source_id)
    std = await db.get(RiceQualityStandard, row.rice_quality_standard_id) if row.rice_quality_standard_id else None
    saldo = await saldo_packing(db, proc, sku.kategori, std.kode if std else None, row.rice_quality_standard_id)
    if delta > D(str(saldo['tersedia'])) + D('.000001'):
        raise ValueError('Kenaikan packing melebihi sisa hasil proses yang belum dialokasikan.')
    from app.penggilingan.inventory.packaging import hitung_stok_kemasan
    from app.services.cakupan_fasilitas import lokasi
    wid = row.warehouse_kemasan_id or await db.scalar(select(lokasi(FG)).where(FG.id == row.id))
    owner = await db.get(Jasa, row.jasa_id) if row.jasa_id else None
    available = await hitung_stok_kemasan(db, sku.packaging_material_id, sku.package_size_id,
        sku.brand_id, pelanggan_id=owner.pelanggan_id if owner else None, warehouse_id=wid)
    used_delta = bags - row.jumlah_karung if row.kemasan_mengurangi_stok else 0
    if used_delta > 0 and used_delta > available:
        raise ValueError('Karung kosong milik pemilik ini di lokasi asal tidak mencukupi.')
    before = raw(row)
    after = dict(before, jumlah_karung=bags, berat_total_kg=format(weight.normalize(), 'f'))
    return dict(stok_id=ident, actor_id=user.id, origin_id=origin.id, versi=last.id if last else origin.id,
        **clean, sebelum=before, sesudah=after,
        dampak=dict(bobot_delta=str(delta), karung_kosong_sebelum=available,
            karung_kosong_sesudah=available-used_delta,
            curah_proses_sebelum=str(saldo['tersedia']), curah_proses_sesudah=str(D(str(saldo['tersedia']))-delta)))


async def simpan(db, ident, user, req, *, dasar, kunci):
    if not isinstance(kunci, str) or not re.fullmatch(r'[a-zA-Z0-9-]{16,32}', kunci):
        raise ValueError('Identitas kiriman tidak sah.')
    await ambil(db, ident, user, lock=True)  # auth/scope always precede replay
    clean = isian(req)
    if not isinstance(dasar, str) or not re.fullmatch(r'[0-9a-f]{64}', dasar):
        raise ValueError('Bukti pemeriksaan tidak sah. Periksa dampak kembali.')
    key = f'{KOREKSI}:{user.id}:{ident}:{kunci}'
    previous = await db.scalar(select(Peristiwa).where(Peristiwa.kunci_kiriman == key))
    if previous:
        if previous.muatan['isian'] != clean or previous.muatan['dasar'] != dasar:
            raise ValueError('Kunci kiriman telah dipakai dengan isian berbeda.')
        return previous
    plan = await rencana(db, ident, user, clean, lock=True)
    if not hmac.compare_digest(cap(plan), dasar):
        raise ValueError('Data berubah sejak pemeriksaan. Periksa dampak terbaru; isian belum disimpan.')
    row = await db.get(FG, ident)
    row.jumlah_karung = plan['sesudah']['jumlah_karung']
    row.berat_total_kg = D(plan['sesudah']['berat_total_kg'])
    await db.flush()
    await db.refresh(row)
    plan['sesudah'] = raw(row)
    event = await buku.catat(db, jenis=KOREKSI, pelaku_id=user.id,
        kunci_kiriman=key, muatan={**plan, 'isian':clean, 'dasar':dasar}, terapkan=False)
    await log_activity(db, table_name=FG.__tablename__, record_id=ident, action='UPDATE',
        changed_by=user.id, aksi=KOREKSI, alasan=clean['alasan'],
        old_value=str(plan['sebelum']), new_value=str(plan['sesudah']))
    return event


async def batal_sah(db, rows):
    """Hanya batal terminal berjejak dengan FG nol yang persis cocok."""
    ids = [r.id for r in rows if r.jumlah_karung==0 and D(r.berat_total_kg)==0]
    if not ids: return set()
    events = (await db.scalars(select(Peristiwa).where(Peristiwa.jenis == KOREKSI,
        Peristiwa.muatan['stok_id'].as_integer().in_(ids)).order_by(Peristiwa.id))).all()
    if not events: return set()
    latest = {e.muatan['stok_id']:e for e in events}
    origins = {e.muatan['stok_id']:e.id for e in (await db.scalars(select(Peristiwa).where(Peristiwa.jenis==ASAL, Peristiwa.muatan['stok_id'].as_integer().in_(ids)))).all()}
    return {r.id for r in rows if r.id in latest and latest[r.id].muatan['aksi']=='batal'
        and origins.get(r.id)==latest[r.id].muatan.get('origin_id') and r.id in origins
        and r.jumlah_karung==0 and D(r.berat_total_kg)==0 and raw(r)==latest[r.id].muatan['sesudah']}
