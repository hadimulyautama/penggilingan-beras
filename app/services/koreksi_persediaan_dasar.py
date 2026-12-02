"""Pagar bersama koreksi persediaan; tidak memiliki saldo atau commit sendiri."""
import hmac
import re
from decimal import Decimal as D

from sqlalchemy import select, or_, func
from app.models import Peristiwa, ActivityLog, FinishedGoodsStock as FG, ProductSku
from app.services import peristiwa as buku
from app.services.kepemilikan import raw
from app.services.koreksi_pengiriman import cap
from app.services.activity_log import log_activity
from app.peran import can_see_financials


def izin(user):
    if not user or user.status != 'aktif' or not can_see_financials(user):
        raise PermissionError('Koreksi persediaan hanya tersedia bagi Admin/Super Admin pada peran efektifnya.')


def isian(req, fields):
    if set(req) != {'aksi', 'alasan', *fields}:
        raise ValueError('Kolom koreksi tidak lengkap atau tidak dikenal.')
    if req['aksi'] not in ('ubah', 'batal'):
        raise ValueError('Pilih Ubah atau Batalkan catatan.')
    reason = str(req['alasan']).strip()
    if not 5 <= len(reason) <= 2000:
        raise ValueError('Isi alasan yang jelas, 5–2.000 karakter.')
    return dict(aksi=req['aksi'], alasan=reason, **{k: str(req[k]).strip() for k in fields})


def jumlah(value, *, bulat=False, nol=True):
    from app.services.koreksi_bahan_berjalan import angka
    try:
        n = D(str(value))
        if not n.is_finite() or abs(n) > D('9999999999.99'):
            raise ValueError('Jumlah melampaui batas penyimpanan.')
        n = angka(value, 'Jumlah', nol=nol, presisi=0 if bulat else 2)
        if bulat and n>2_147_483_647:raise ValueError('Jumlah melampaui batas lembar/karung.')
    except ArithmeticError as exc:
        raise ValueError('Jumlah tidak sah.') from exc
    return n


def kg(value):
    return f'{D(value):,.2f}'.replace(',','_').replace('.',',').replace('_','.')


async def terakhir(db, jenis, ident):
    return await db.scalar(select(Peristiwa).where(Peristiwa.jenis == jenis,
        Peristiwa.muatan['ident'].as_integer() == ident).order_by(Peristiwa.id.desc()).limit(1))


async def replay(db, jenis, ident, user, clean, dasar, kunci):
    # Caller has already authorized the object and acquired native locks.
    if not isinstance(kunci, str) or not re.fullmatch(r'[a-zA-Z0-9-]{16,32}', kunci):
        raise ValueError('Identitas kiriman tidak sah.')
    if not isinstance(dasar, str) or not re.fullmatch(r'[0-9a-f]{64}', dasar):
        raise ValueError('Periksa dampak sebelum menyimpan.')
    key = f'{jenis}:{user.id}:{ident}:{kunci}'
    event = await db.scalar(select(Peristiwa).where(Peristiwa.kunci_kiriman == key))
    if event and (event.muatan['isian'] != clean or event.muatan['dasar'] != dasar):
        raise ValueError('Kunci kiriman telah dipakai dengan isian berbeda.')
    return key, event


def periksa_cap(plan, dasar):
    if not hmac.compare_digest(cap(plan), dasar):
        raise ValueError('Data berubah sejak pemeriksaan. Periksa dampak terbaru; isian belum disimpan.')


async def catat(db, jenis, ident, user, plan, clean, dasar, key, model):
    event = await buku.catat(db, jenis=jenis, pelaku_id=user.id, kunci_kiriman=key,
        muatan={**plan, 'isian':clean, 'dasar':dasar}, terapkan=False)
    await log_activity(db, table_name=model.__tablename__, record_id=ident,
        action='UPDATE', changed_by=user.id, aksi=jenis, alasan=clean['alasan'],
        old_value=str(plan['sebelum']), new_value=str(plan['sesudah']))
    return event


async def audit_lain(db, model, ident, sejak, jenis):
    return bool(await db.scalar(select(ActivityLog.id).where(
        ActivityLog.table_name == model.__tablename__, ActivityLog.record_id == ident,
        ActivityLog.action.in_(('UPDATE','DELETE')), ActivityLog.waktu_perubahan >= sejak,
        or_(ActivityLog.aksi.is_(None), ActivityLog.aksi != jenis)).limit(1)))


async def pool_fg(db, row, *, sejak, kecuali_kemas=None, kecuali_keluar=None):
    """Pool withdrawals have no batch FK: fail closed even after an ABA/undo."""
    from app.models import (OutgoingItem, OutgoingRecord, RiceQualityStandard,
        KemasUlang, BerasKeSilo, PermintaanTransferBarang)
    from app.models.retur_supplier import ReturSupplierItem
    from app.services.stok import jenis_produk
    sku = await db.get(ProductSku, row.product_sku_id)
    std = await db.get(RiceQualityStandard, row.rice_quality_standard_id) if row.rice_quality_standard_id else None
    kind = jenis_produk(sku.kategori, std.kode if std else None)
    pool = or_((OutgoingItem.product_sku_id == row.product_sku_id) &
        (OutgoingItem.rice_quality_standard_id == row.rice_quality_standard_id),
        (OutgoingItem.item_type == 'byproduct_curah') & (OutgoingItem.jenis_byproduct == kind))
    # The original outbound parent of a return is not a use of returned
    # stock. Pending orders of any age still reserve the same pool.
    if await db.scalar(select(OutgoingItem.id).join(OutgoingRecord).where(pool,
        OutgoingItem.jasa_id == row.jasa_id,
        OutgoingRecord.id != kecuali_keluar if kecuali_keluar is not None else True,
        or_(OutgoingRecord.status != 'batal', func.coalesce(OutgoingItem.berat_kg,0) != 0,
            func.coalesce(OutgoingItem.jumlah_karung,0) != 0)).limit(1)):
        return 'Ada pengiriman/pengambilan pada pool barang dan pemilik ini setelah pencatatan.'
    if await db.scalar(select(KemasUlang.id).where(KemasUlang.sumber_id == row.id,
        KemasUlang.id != kecuali_kemas if kecuali_kemas is not None else True).limit(1)):
        return 'Batch mempunyai pemakaian Kemas Ulang berikutnya.'
    if row.source_type == 'polishing' and await db.scalar(select(BerasKeSilo.id).where(
        BerasKeSilo.polishing_process_id == row.source_id, BerasKeSilo.waktu >= sejak).limit(1)):
        return 'Barang dari proses ini mempunyai riwayat masuk silo.'
    if await db.scalar(select(PermintaanTransferBarang.id).where(
        PermintaanTransferBarang.sumber_jenis.in_(('barang','curah_barang')),
        PermintaanTransferBarang.sumber_id == str(row.id)).limit(1)):
        return 'Batch mempunyai permintaan atau riwayat transfer lokasi.'
    if await db.scalar(select(ReturSupplierItem.id).where(or_(
        ReturSupplierItem.finished_goods_stock_id == row.id,
        (ReturSupplierItem.product_sku_id == row.product_sku_id) &
        (ReturSupplierItem.rice_quality_standard_id == row.rice_quality_standard_id))).limit(1)):
        return 'Pool barang mempunyai pengajuan atau riwayat retur supplier.'
    if await db.scalar(select(Peristiwa.id).where(Peristiwa.jenis == 'pindah_kepemilikan_rinci',
        Peristiwa.waktu >= sejak, Peristiwa.muatan['kind'].as_string().in_(('barang','curah_barang')),
        Peristiwa.muatan['identity']['sku'].as_integer() == row.product_sku_id,
        Peristiwa.muatan['identity']['std'].as_integer() == row.rice_quality_standard_id).limit(1)):
        return 'Pool barang mempunyai riwayat pindah kepemilikan, termasuk yang dibatalkan.'
    return None
