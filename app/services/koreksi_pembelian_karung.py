"""Koreksi jumlah pembelian asli, sebelum pool kemasannya mempunyai pemakaian."""
from sqlalchemy import select, or_
from app.models import (PackagingPurchase as M, PackagingLoss, ProductSku,
    FinishedGoodsStock as FG, KemasUlang, Peristiwa, ActivityLog)
from app.services import koreksi_persediaan_dasar as d
from app.services.kepemilikan import raw
from app.services.cakupan_fasilitas import boleh_objek, lokasi

JENIS = 'koreksi_pembelian_karung'
FIELDS = ('jumlah',)


async def ambil(db, ident, user, *, lock=False):
    d.izin(user)
    if lock:
        from app.services.barang_keluar import _kunci_saldo_keluar
        await _kunci_saldo_keluar(db)
    q = select(M).where(M.id == ident).execution_options(populate_existing=True)
    row = await db.scalar(q.with_for_update() if lock else q)
    if row is None or not await boleh_objek(db, user, M, ident):
        raise ValueError('Pembelian karung tidak tersedia dalam cakupan ini.')
    return row, await d.terakhir(db, JENIS, ident)


async def penghalang(db, row, last):
    if last and last.muatan['aksi'] == 'batal':
        return 'Pembelian sudah dibatalkan; kode dan bukti asal tetap disimpan.'
    if last and raw(row) != last.muatan['sesudah']:
        return 'Pembelian berubah di luar koreksi ini. Periksa audit sumber.'
    if row.pelanggan_id is not None:
        return 'Ini baris alokasi kepemilikan, bukan pembelian asli. Gunakan rincian Pindah Kepemilikan.'
    origin = await db.scalar(select(ActivityLog).where(ActivityLog.table_name == M.__tablename__,
        ActivityLog.record_id == row.id, ActivityLog.action == 'INSERT').order_by(ActivityLog.id).limit(1))
    if not origin or not (origin.new_value or '').startswith(row.kode + ' |'):
        return 'Bukti pembelian asli belum lengkap; baris alokasi tidak dianggap pembelian baru.'
    if await d.audit_lain(db, M, row.id, origin.waktu_perubahan, JENIS):
        return 'Pembelian mempunyai perubahan lain; periksa riwayatnya sebelum koreksi.'
    sku_ids = select(ProductSku.id).where(ProductSku.packaging_material_id == row.packaging_material_id,
        ProductSku.package_size_id == row.package_size_id, ProductSku.brand_id == row.brand_id)
    # Any ownership/location movement is conservative evidence of downstream
    # allocation. Do not use a positive aggregate balance to guess a free lot.
    from app.models import TransferBarangItem, PermintaanTransferBarang
    if await db.scalar(select(TransferBarangItem.id).where(
        TransferBarangItem.dampak['jenis'].as_string() == 'karung',
        TransferBarangItem.dampak['sumber_id'].as_integer() == row.id).limit(1)) or await db.scalar(
        select(PermintaanTransferBarang.id).where(PermintaanTransferBarang.sumber_jenis == 'karung',
            PermintaanTransferBarang.sumber_id == str(row.id)).limit(1)):
        return 'Pembelian mempunyai transfer lokasi; distribusi asal harus direkonsiliasi dahulu.'
    if await db.scalar(select(Peristiwa.id).where(Peristiwa.jenis == 'pindah_kepemilikan_rinci',
        Peristiwa.muatan['kind'].as_string() == 'karung',
        Peristiwa.muatan['identity']['material'].as_integer() == row.packaging_material_id,
        Peristiwa.muatan['identity']['size'].as_integer() == row.package_size_id,
        Peristiwa.muatan['identity']['brand'].as_integer() == row.brand_id).limit(1)):
        return 'Pool kemasan mempunyai riwayat pindah kepemilikan.'
    if await db.scalar(select(FG.id).where(FG.product_sku_id.in_(sku_ids),
        FG.kemasan_mengurangi_stok.is_(True)).limit(1)) or await db.scalar(select(KemasUlang.id).where(
            or_(KemasUlang.sku_asal_id.in_(sku_ids), KemasUlang.sku_baru_id.in_(sku_ids))).limit(1)):
        return 'Pool kemasan sudah mempunyai packing/kemas ulang. Koreksi pembelian ditahan.'
    if await db.scalar(select(PackagingLoss.id).where(
        PackagingLoss.packaging_material_id == row.packaging_material_id,
        PackagingLoss.package_size_id == row.package_size_id,
        PackagingLoss.brand_id == row.brand_id).limit(1)):
        return 'Pool kemasan mempunyai catatan kehilangan atau kerusakan.'
    from app.services.kemasan_silo import karung_terpakai
    if await karung_terpakai(db, row.packaging_material_id, row.package_size_id, row.brand_id, None, None):
        return 'Kemasan sudah dipakai untuk bahan masuk silo.'
    return None


async def data(db, ident, user):
    row, last = await ambil(db, ident, user)
    return dict(judul=f'Pembelian karung {row.kode}', kembali='/stok-karung',
        alasan_terkunci=await penghalang(db, row, last), values={'jumlah':str(row.jumlah_lembar)},
        fields=[dict(name='jumlah', label='Jumlah lembar yang benar', step='1')],
        riwayat=list((await db.scalars(select(Peristiwa).where(Peristiwa.jenis == JENIS,
            Peristiwa.muatan['ident'].as_integer() == ident).order_by(Peristiwa.id.desc()).limit(20))).all()))


async def rencana(db, ident, user, req, *, lock=False):
    clean = d.isian(req, FIELDS)
    n = d.jumlah(clean['jumlah'], bulat=True)
    if clean['aksi'] == 'batal' and n != 0 or clean['aksi'] == 'ubah' and n == 0:
        raise ValueError('Untuk membatalkan isi jumlah 0; perubahan biasa harus positif.')
    row, last = await ambil(db, ident, user, lock=lock)
    reason = await penghalang(db, row, last)
    if reason: raise ValueError(reason)
    if clean['aksi'] == 'ubah' and n == row.jumlah_lembar:
        raise ValueError('Tidak ada perubahan jumlah.')
    from app.penggilingan.inventory.packaging import hitung_stok_kemasan
    wid = await db.scalar(select(lokasi(M)).where(M.id == ident))
    available = await hitung_stok_kemasan(db, row.packaging_material_id, row.package_size_id,
        row.brand_id, pelanggan_id=None, warehouse_id=wid)
    after_balance = available + int(n) - row.jumlah_lembar
    if after_balance < 0: raise ValueError('Perubahan akan membuat saldo karung negatif.')
    before = raw(row)
    return dict(ident=ident, actor_id=user.id, versi=last.id if last else 0, **clean,
        sebelum=before, sesudah=dict(before, jumlah_lembar=int(n)),
        dampak=[f'Jumlah pembelian: {row.jumlah_lembar} → {int(n)} lembar',
            f'Saldo karung di lokasi asal: {available} → {after_balance} lembar'])


async def simpan(db, ident, user, req, *, dasar, kunci):
    await ambil(db, ident, user, lock=True)
    clean = d.isian(req, FIELDS)
    key, previous = await d.replay(db, JENIS, ident, user, clean, dasar, kunci)
    if previous: return previous
    plan = await rencana(db, ident, user, clean, lock=True)
    d.periksa_cap(plan, dasar)
    row = await db.get(M, ident)
    row.jumlah_lembar = plan['sesudah']['jumlah_lembar']
    await db.flush(); await db.refresh(row)
    plan['sesudah'] = raw(row)
    return await d.catat(db, JENIS, ident, user, plan, clean, dasar, key, M)
