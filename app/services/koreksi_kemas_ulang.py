"""Koreksi salah input kemas ulang dengan identitas hasil yang terikat."""
from decimal import Decimal as D
from sqlalchemy import select
from app.models import (KemasUlang as M, FinishedGoodsStock as FG, Peristiwa,
    ProductSku, PackageSize, Jasa)
from app.services import peristiwa as buku, koreksi_persediaan_dasar as d
from app.services.kepemilikan import raw
from app.services.cakupan_fasilitas import boleh_objek

ASAL = 'kemas_ulang_asal_terikat'
JENIS = 'koreksi_kemas_ulang'
FIELDS = ('jumlah',)


async def catat_asal(db, cat, sumber, sebelum, hasil, sisa, user):
    await db.flush()
    for row in (cat, sumber, hasil, sisa):
        if row is not None: await db.refresh(row)
    return await buku.catat(db, jenis=ASAL, pelaku_id=user.id,
        kunci_kiriman=f'{ASAL}:{cat.id}', terapkan=False,
        muatan=dict(ident=cat.id, sumber_sebelum=sebelum,
            awal=dict(catatan=raw(cat), sumber=raw(sumber), hasil=raw(hasil),
                sisa=raw(sisa) if sisa is not None else None)))


async def ambil(db, ident, user, *, lock=False):
    d.izin(user)
    if lock:
        from app.services.barang_keluar import _kunci_saldo_keluar
        await _kunci_saldo_keluar(db)
    q = select(M).where(M.id == ident).execution_options(populate_existing=True)
    cat = await db.scalar(q.with_for_update() if lock else q)
    if cat is None or not await boleh_objek(db, user, FG, cat.sumber_id):
        raise ValueError('Kemas Ulang tidak tersedia dalam cakupan ini.')
    origin = await db.scalar(select(Peristiwa).where(Peristiwa.jenis == ASAL,
        Peristiwa.kunci_kiriman == f'{ASAL}:{ident}'))
    last = await d.terakhir(db, JENIS, ident)
    expected = last.muatan['sesudah'] if last else origin.muatan['awal'] if origin else None
    rows = {}
    if expected:
        ids = [expected[k]['id'] for k in ('sumber','hasil','sisa') if expected[k] is not None]
        if len(set(ids)) != len(ids): raise ValueError('Identitas stok Kemas Ulang tidak sah.')
        q = select(FG).where(FG.id.in_(ids)).order_by(FG.id).execution_options(populate_existing=True)
        records = {r.id:r for r in (await db.scalars(q.with_for_update() if lock else q)).all()}
        rows = {k:records.get(expected[k]['id']) if expected[k] else None for k in ('sumber','hasil','sisa')}
        for row in rows.values():
            if row is not None and not await boleh_objek(db, user, FG, row.id):
                raise ValueError('Stok hasil tidak tersedia dalam cakupan ini.')
    return cat, origin, last, expected, rows


def state(cat, rows):
    return dict(catatan=raw(cat), **{k:raw(row) if row is not None else None for k,row in rows.items()})


async def penghalang(db, cat, origin, last, expected, rows):
    if not origin:
        return 'Catatan lama belum mengikat ID stok hasil dan sisa. Koreksi otomatis ditahan; pasangan tidak ditebak dari waktu atau nama.'
    if last and last.muatan['aksi'] == 'batal':
        return 'Kemas Ulang sudah dibatalkan; catatan asal dan audit tetap disimpan.'
    if not rows.get('sumber') or not rows.get('hasil') or state(cat, rows) != expected:
        return 'Stok asal/hasil telah berubah. Pemakaian berikutnya harus direkonsiliasi dahulu.'
    if await d.audit_lain(db, M, cat.id, origin.waktu, JENIS):
        return 'Catatan Kemas Ulang mempunyai perubahan lain.'
    for row in rows.values():
        if row is None: continue
        if await d.audit_lain(db, FG, row.id, origin.waktu, JENIS):
            return 'Stok mempunyai perubahan lain, termasuk yang nilainya telah dipulihkan.'
        reason = await d.pool_fg(db, row, sejak=origin.waktu, kecuali_kemas=cat.id)
        if reason: return reason
    return None


async def data(db, ident, user):
    cat, origin, last, expected, rows = await ambil(db, ident, user)
    return dict(judul=f'Kemas Ulang #{ident}', kembali='/audit',
        alasan_terkunci=await penghalang(db, cat, origin, last, expected, rows),
        values={'jumlah':str(cat.karung_baru)},
        fields=[dict(name='jumlah', label='Jumlah karung hasil yang benar', step='1')],
        petunjuk='Jumlah bahan asal, jenis, kemasan, pemilik dan lokasi tetap. Sisa curah dihitung dari bahan asal dikurangi berat hasil. Untuk pembongkaran fisik berikutnya gunakan Kemas Ulang baru.',
        riwayat=list((await db.scalars(select(Peristiwa).where(Peristiwa.jenis == JENIS,
            Peristiwa.muatan['ident'].as_integer() == ident).order_by(Peristiwa.id.desc()).limit(20))).all()))


async def rencana(db, ident, user, req, *, lock=False):
    clean = d.isian(req, FIELDS)
    n = d.jumlah(clean['jumlah'], bulat=True)
    if clean['aksi'] == 'batal' and n != 0 or clean['aksi'] == 'ubah' and n == 0:
        raise ValueError('Untuk membatalkan isi jumlah 0; perubahan biasa harus positif.')
    cat, origin, last, expected, rows = await ambil(db, ident, user, lock=lock)
    reason = await penghalang(db, cat, origin, last, expected, rows)
    if reason: raise ValueError(reason)
    if clean['aksi'] == 'ubah' and n == cat.karung_baru:
        raise ValueError('Tidak ada perubahan jumlah.')
    sku = await db.get(ProductSku, cat.sku_baru_id)
    size = await db.get(PackageSize, sku.package_size_id)
    kg = n * D(str(size.ukuran_kg))
    if kg > D(cat.berat_asal_kg): raise ValueError('Berat hasil melebihi bahan asal Kemas Ulang.')
    owner = await db.get(Jasa, cat.jasa_id) if cat.jasa_id else None
    from app.penggilingan.inventory.packaging import hitung_stok_kemasan
    free = await hitung_stok_kemasan(db, sku.packaging_material_id, sku.package_size_id,
        sku.brand_id, pelanggan_id=owner.pelanggan_id if owner else None, warehouse_id=cat.warehouse_id)
    delta = int(n) - cat.karung_baru
    # Cancelling restores the source's original packaging consumption; when
    # source and result share a packaging pool the source delta offsets this.
    returned_old = 0
    if clean['aksi'] == 'batal' and cat.sku_asal_id == cat.sku_baru_id and (cat.warehouse_kemasan_asal_id or cat.warehouse_id) == cat.warehouse_id:
        returned_old = cat.karung_dibuka if rows['sumber'].kemasan_mengurangi_stok else 0
        returned_old -= cat.karung_lama_dihitung
    if free - delta - returned_old < 0:
        raise ValueError('Kemasan kosong milik pemilik di lokasi asal tidak mencukupi.')
    before = state(cat, rows)
    after = {k:dict(v) if v is not None else None for k,v in before.items()}
    remainder = D(cat.berat_asal_kg) - kg if clean['aksi'] == 'ubah' else D(0)
    def dec(x): return format(D(x).normalize(), 'f')
    after['hasil'].update(jumlah_karung=int(n), berat_total_kg=dec(kg))
    if after['sisa'] is not None: after['sisa']['berat_total_kg'] = dec(remainder)
    elif remainder:
        after['sisa'] = dict(id=None, berat_total_kg=dec(remainder))
    after['catatan'].update(karung_baru=int(n), berat_baru_kg=dec(kg), sisa_kg=dec(remainder))
    if clean['aksi'] == 'batal':
        after['sumber']['jumlah_karung'] += cat.karung_dibuka
        after['sumber']['berat_total_kg'] = dec(D(after['sumber']['berat_total_kg']) + D(cat.berat_asal_kg))
        after['catatan'].update(karung_dibuka=0, karung_lama_dihitung=0, berat_asal_kg='0')
    return dict(ident=ident, actor_id=user.id, origin_id=origin.id, versi=last.id if last else origin.id,
        **clean, sebelum=before, sesudah=after, dampak=[
            f'Karung hasil: {cat.karung_baru} → {int(n)}',
            f'Berat hasil: {d.kg(cat.berat_baru_kg)} → {d.kg(kg)} kg',
            f'Sisa curah: {d.kg(cat.sisa_kg)} → {d.kg(remainder)} kg',
            'Bahan asal dipulihkan; karung hasil dilepas dari saldo.' if clean['aksi']=='batal' else 'Jumlah bahan asal tetap; jumlah bahan = hasil + sisa curah.'])


async def simpan(db, ident, user, req, *, dasar, kunci):
    await ambil(db, ident, user, lock=True)
    clean = d.isian(req, FIELDS)
    key, previous = await d.replay(db, JENIS, ident, user, clean, dasar, kunci)
    if previous: return previous
    plan = await rencana(db, ident, user, clean, lock=True)
    d.periksa_cap(plan, dasar)
    cat, origin, last, expected, rows = await ambil(db, ident, user, lock=True)
    after = plan['sesudah']
    if after['sisa'] is not None and rows['sisa'] is None:
        from app.database import now_local
        source = rows['hasil']
        attrs = {c.name:getattr(source,c.name) for c in FG.__table__.columns
            if c.name not in ('id','created_at','updated_at')}
        attrs.update(product_sku_id=cat.sku_asal_id, jumlah_karung=0,
            berat_total_kg=D(after['sisa']['berat_total_kg']), curah_kemas_ulang=True,
            kemasan_mengurangi_stok=False, waktu=now_local(), input_by=user.id)
        rows['sisa'] = FG(**attrs); db.add(rows['sisa'])
    for name in ('sumber','hasil','sisa'):
        if rows[name] is None: continue
        rows[name].jumlah_karung = after[name].get('jumlah_karung',0)
        rows[name].berat_total_kg = D(after[name]['berat_total_kg'])
    for name in ('karung_baru','berat_baru_kg','sisa_kg','karung_dibuka','karung_lama_dihitung','berat_asal_kg'):
        setattr(cat, name, D(after['catatan'][name]) if name.endswith('_kg') else after['catatan'][name])
    await db.flush()
    for row in (cat,*[x for x in rows.values() if x is not None]): await db.refresh(row)
    plan['sesudah'] = state(cat,rows)
    # Companion FG audit is part of the same transaction and not a second
    # stock writer; subsequent corrections recognize this exact operation.
    from app.services.activity_log import log_activity
    for row in rows.values():
        if row is not None:
            await log_activity(db, table_name=FG.__tablename__, record_id=row.id,
                action='UPDATE', changed_by=user.id, aksi=JENIS,
                alasan=clean['alasan'], new_value=str(raw(row)))
    return await d.catat(db, JENIS, ident, user, plan, clean, dasar, key, M)
