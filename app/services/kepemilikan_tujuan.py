"""Tujuan dipilih dari pelanggan; pesanan hanya identitas administrasinya.

Pratinjau tidak membuat pesanan. Pesanan baru, bila diperlukan, lahir dalam
transaksi perpindahan yang sama dan tidak mencatat penerimaan barang baru.
"""
from sqlalchemy import select
from app.models import Jasa, Pelanggan
from app.services import kepemilikan as s


async def rencana(db, user, src, destination):
    from app.services.kepemilikan_detail import tujuan
    prefix, sep, ident = destination.partition(':')
    if prefix != 'pelanggan' or src['kind'] == 'karung':
        owner, label = await tujuan(db, user, src, destination)
        return dict(owner=owner, label=label, customer=None, new_order=False)
    if not sep or not ident.isascii() or not ident.isdigit() or int(ident) <= 0:
        raise s.InventoryError('Pilih pelanggan tujuan yang sah.')
    customer = await db.get(Pelanggan, int(ident), populate_existing=True)
    if not customer or customer.status != 'aktif' or customer.deleted_at is not None:
        raise s.InventoryError('Pelanggan tujuan tidak tersedia.')
    old = await db.get(Jasa, src['owner']) if src['owner'] is not None else None
    if old and old.pelanggan_id == customer.id:
        raise s.InventoryError('Pelanggan tujuan sama dengan pemilik asal.')
    order = await db.scalar(select(Jasa).where(
        Jasa.pelanggan_id == customer.id, Jasa.status == 'berjalan'
    ).order_by(Jasa.id).limit(1))
    peers = list(await db.scalars(select(Pelanggan.id).where(
        Pelanggan.nama_pelanggan == customer.nama_pelanggan,
        Pelanggan.status == 'aktif', Pelanggan.deleted_at.is_(None)).limit(2)))
    label = customer.nama_pelanggan + (f' · pelanggan #{customer.id}' if len(peers)>1 else '')
    return dict(owner=order.id if order else None,
                label=label + (' · ' + order.kode if order else ''),
                customer=customer.id, new_order=order is None)


async def simpan(db, user, target):
    # A legacy destination is already validated/locked by tujuan(). Customer
    # destinations are revalidated under locks after the signed review.
    if target['customer'] is None:
        return target['owner']
    customer = await db.get(Pelanggan, target['customer'],
                            populate_existing=True, with_for_update=True)
    if not customer or customer.status != 'aktif' or customer.deleted_at is not None:
        raise s.InventoryError('Pelanggan tujuan berubah. Periksa ulang sebelum menyimpan.')
    if not target['new_order']:
        order = await db.get(Jasa, target['owner'],
                             populate_existing=True, with_for_update=True)
        if not order or order.status != 'berjalan' or order.pelanggan_id != customer.id:
            raise s.InventoryError('Administrasi pelanggan berubah. Periksa ulang tujuan sebelum menyimpan.')
        return order.id
    if await db.scalar(select(Jasa.id).where(
            Jasa.pelanggan_id == customer.id, Jasa.status == 'berjalan').limit(1)):
        raise s.InventoryError('Administrasi pelanggan berubah. Periksa ulang tujuan sebelum menyimpan.')
    from app.database import now_local
    from app.services.codegen import next_jasa_code
    from app.models.jasa import HASIL_DITAHAN_BAWAAN
    order = Jasa(kode=await next_jasa_code(db, now_local().date()),
                 pelanggan_id=customer.id, status='berjalan',
                 hasil_ditahan=HASIL_DITAHAN_BAWAAN, dibuat_oleh_id=user.id,
                 catatan='Alih kepemilikan stok yang sudah ada; bukan penerimaan barang baru.')
    db.add(order)
    await db.flush()
    return order.id


async def tautkan_peristiwa(db, target, owner, events):
    if target['new_order'] and events:
        order = await db.get(Jasa, owner)
        order.peristiwa_id = events[0]
