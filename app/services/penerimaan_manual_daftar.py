"""Daftar penerimaan PEMBELIAN yang dicatat tanpa tiket. Hanya membaca.

Penerimaan bertiket punya halaman sendiri; yang manual tidak. Daftar ini
membuatnya bisa ditemukan lagi, terutama untuk diretur ke pemasoknya.
"""
from sqlalchemy import String, case, cast, func, literal, or_, select, union_all
from sqlalchemy.orm import aliased

from app.models import Peristiwa, PkPurchaseBatch, PurchaseBatch, Supplier
from app.models.retur_supplier import ReturSupplier
from app.services.penerimaan_produk import PRODUK_MANUAL
from app.services.riwayat_retur_supplier import cakupan

UKURAN = 25


def _batch(model, nama, plat):
    return (select(model.peristiwa_id.label('id'), model.kode_batch.label('kode'), nama.label('barang'),
                   Supplier.nama_supplier.label('supplier'), cast(model.berat_total_kg, String).label('berat'),
                   plat.label('plat'), model.waktu_pembelian.label('waktu'))
            .join(Supplier, Supplier.id == model.supplier_id)
            .where(model.peristiwa_id.is_not(None), model.timbangan_transaksi_id.is_(None),
                   model.jasa_id.is_(None), model.dibatalkan_pada.is_(None),
                   model.status_batch != 'ditolak'))


def _produk():
    m = Peristiwa.muatan
    lawan = aliased(Peristiwa)
    return select(Peristiwa.id, literal('MANUAL-') + cast(Peristiwa.id, String), m['nama_barang'].as_string(),
                  m['nama_supplier'].as_string(), m['berat_kg'].as_string(), m['no_polisi'].as_string(),
                  Peristiwa.waktu).where(
        Peristiwa.jenis == PRODUK_MANUAL, m['supplier_id'].as_integer().is_not(None),
        ~select(lawan.id).where(lawan.membatalkan_id == Peristiwa.id).exists())


async def daftar(db, user, *, q='', halaman=1):
    _, gudang = await cakupan(db, user)
    fungsi = {w.kode_fungsi for w in gudang}
    bagian = []
    if 'g1' in fungsi:
        bagian.append(_batch(PurchaseBatch, literal('Gabah ') + PurchaseBatch.kondisi_gabah,
                             PurchaseBatch.no_polisi_truk))
    if 'g2' in fungsi:
        bagian += [_batch(PkPurchaseBatch,
                          case((PkPurchaseBatch.jenis_pk.is_(None), 'PK'),
                               else_=literal('PK ') + func.upper(PkPurchaseBatch.jenis_pk)),
                          PkPurchaseBatch.no_polisi_truk),
                   _produk()]
    if not bagian:
        return dict(rows=[], total=0, halaman=1, pages=1)
    s = union_all(*bagian).subquery()
    pilih = select(s)
    if q.strip():
        pola = '%' + q.strip().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        pilih = pilih.where(or_(*(s.c[k].ilike(pola, escape='\\') for k in ('kode', 'supplier', 'plat', 'barang'))))
    total = await db.scalar(select(func.count()).select_from(pilih.subquery()))
    pages = max(1, (total + UKURAN - 1) // UKURAN)
    halaman = min(max(1, halaman), pages)
    rows = [dict(r, retur=[]) for r in (await db.execute(
        pilih.order_by(s.c.waktu.desc(), s.c.id.desc()).offset((halaman - 1) * UKURAN).limit(UKURAN))).mappings()]
    per_id = {r['id']: r for r in rows}
    for rec in (await db.scalars(select(ReturSupplier).where(
            ReturSupplier.penerimaan_peristiwa_id.in_(per_id)).order_by(ReturSupplier.id))).all():
        per_id[rec.penerimaan_peristiwa_id]['retur'].append(rec)
    return dict(rows=rows, total=total, halaman=halaman, pages=pages)
