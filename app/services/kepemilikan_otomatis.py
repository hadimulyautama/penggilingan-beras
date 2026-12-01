"""Bind existing automatic broken output to the native ownership writer.

GET/preview never materialize stock. Source binding, native ownership and audit
commit together. Automatic bag counts remain projections; no packing is made.
"""
from decimal import Decimal as D
import hmac
import math
from sqlalchemy import select, func, case, or_, cast, String, literal
from app.database import now_local
from app.models import (PolishingProcess, PolishingOutputLog, ByproductStock,
                        FinishedGoodsStock, ProductSku, Warehouse, Jasa, Peristiwa)
from app.peran import can_see_financials
from app.services import kepemilikan as s, kepemilikan_detail as detail, stok
from app.services.cakupan_fasilitas import batas, lokasi

KIND = 'broken_otomatis'
OP = detail.OP


def angka(value):
    return D(str(value)).quantize(D('.01'))


async def saldo(db, owner, warehouse_id=None):
    from app.services.cakupan_fasilitas import KonteksGudang
    scope = KonteksGudang(role='operator', default_warehouse_id=warehouse_id, id=0, stock_warehouse_filter=warehouse_id) if warehouse_id else None
    card = next((c for c in await stok.stok_produk(db, jasa_id=owner, user=scope)
                 if c.jenis == 'broken'), None)
    return angka(card.sisa_kg) if card else D('0.00')


async def daftar(db, *, user, owners, page=1):
    """Bounded source list, same owner/location rules as native output reads."""
    from hmu_identitas import peran as P
    if not user or not (P.operator_saja(user.role) or P.admin_keatas(user.role)):
        raise PermissionError('Akses stok operasional diperlukan.')
    logs = select(PolishingOutputLog.polishing_process_id.label('pid'),
                  func.sum(PolishingOutputLog.berat_kg).label('kg')).where(
        PolishingOutputLog.jenis == 'broken').group_by(PolishingOutputLog.polishing_process_id).subquery()
    bulk = select(ByproductStock.source_id.label('pid'), func.sum(ByproductStock.berat_kg).label('kg')).where(
        ByproductStock.source_type == 'polishing', ByproductStock.jenis_produk == 'broken').group_by(ByproductStock.source_id).subquery()
    packs = select(FinishedGoodsStock.source_id.label('pid'), func.sum(FinishedGoodsStock.berat_total_kg).label('kg')).join(
        ProductSku, ProductSku.id == FinishedGoodsStock.product_sku_id).where(
        FinishedGoodsStock.source_type == 'polishing', ProductSku.kategori == 'broken').group_by(FinishedGoodsStock.source_id).subquery()
    held = func.coalesce(Jasa.hasil_ditahan, '').op('~*')(r'(^|,)\s*broken\s*(,|$)')
    owner = case((held, None), else_=PolishingProcess.jasa_id)
    raw = logs.c.kg - func.coalesce(bulk.c.kg, 0) - func.coalesce(packs.c.kg, 0)
    query = select(PolishingProcess.id, PolishingProcess.kode_proses, raw.label('kg')).join(
        logs, logs.c.pid == PolishingProcess.id).outerjoin(bulk, bulk.c.pid == PolishingProcess.id).outerjoin(
        packs, packs.c.pid == PolishingProcess.id).outerjoin(Jasa, Jasa.id == PolishingProcess.jasa_id).where(
        PolishingProcess.status.in_(('proses', 'selesai')), batas(user, PolishingProcess), raw >= D('.01'),
        or_(owner.is_(None) if None in owners else False, owner.in_([o for o in owners if o is not None])))
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await db.execute(query.order_by(PolishingProcess.id.desc()).offset((page-1)*25).limit(25))).all()
    return dict(items=[dict(url=f'/stok/sumber/{KIND}/{r.id}', code=r.kode_proses,
                           quantity=format(r.kg, '.2f')) for r in rows], total=total,
                page=page, pages=math.ceil(total/25))


async def sumber(db, user, kind, id, *, locked=False):
    from hmu_identitas import peran as P
    from app.services.jasa import pemilik_hasil_proses
    from app.services.saldo_broken_silo import proses
    from app.services.barang_keluar import tersedia, BarisPerintah
    from app.penggilingan.inventory.finished_goods import _broken_dibukukan
    if kind != KIND or not user or not (P.operator_saja(user.role) or P.admin_keatas(user.role)):
        raise PermissionError('Akses stok operasional diperlukan.')
    proc = await db.get(PolishingProcess, id, populate_existing=True, with_for_update=locked)
    if not proc or proc.status not in ('proses', 'selesai'):
        raise s.InventoryError('Sumber hasil otomatis tidak tersedia.')
    wid = await db.scalar(select(lokasi(PolishingProcess)).where(PolishingProcess.id == id))
    if not P.admin_keatas(user.role) and user.default_warehouse_id != wid:
        raise PermissionError('Sumber di luar gudang efektif.')
    if not await db.scalar(select(PolishingProcess.id).where(PolishingProcess.id == id, batas(user, PolishingProcess))):
        raise PermissionError('Sumber di luar gudang efektif.')
    wh = await db.get(Warehouse, wid)
    if not wh:
        raise s.InventoryError('Lokasi sumber belum dapat dibuktikan.')
    owner = await pemilik_hasil_proses(db, proc.jasa_id, 'broken')
    raw = max(D(0), angka((await stok.output_sosoh(db, id)).get('broken', 0)) - angka(await _broken_dibukukan(db, id)))
    free, _ = await tersedia(db, BarisPerintah(tipe='byproduct_curah', jenis='broken', jasa_id=owner), warehouse_id=wid)
    available = await proses(db, proc, owner, wid)
    current = angka((await s.balance(db, 'curah', {'jenis': 'broken'}, owner))['kg'])
    quantity = max(D(0), min(raw, angka(free), angka(available['mesin']))) if current >= 0 else D(0)
    allowed = can_see_financials(user) and wh.aktif
    if allowed:
        try:
            await s.izin(db, user, [wid])
        except PermissionError:
            allowed = False
    return dict(kind=kind, id=id, owner=owner, pemilik=await s.pihak(db, owner, 'curah'),
                warehouse_id=wid, gudang=wh.nama_gudang, label='Broken · kemas otomatis', code=proc.kode_proses,
                unit='kg', total=raw, available=quantity, reserved=raw-quantity, weight=raw,
                available_weight=quantity, can_transfer=bool(allowed), automatic=True,
                warning='Saldo sumber perlu direkonsiliasi sebelum dipindahkan.' if current < 0 else '',
                proc=proc, raw=s.raw(proc), owner_balance=await saldo(db, owner, wid))


async def konteks(db, *, user, kind, id, bulk_key='', page=1, bulk_page=1):
    if bulk_key:
        raise s.InventoryError('Hasil otomatis tidak digabung dengan sumber lain.')
    src = await sumber(db, user, kind, id)
    history = []
    query = select(Peristiwa).join(ByproductStock,
        Peristiwa.muatan['source'].as_string() == literal('curah:') + cast(ByproductStock.id, String)).where(
        Peristiwa.jenis == OP, ByproductStock.source_type == 'polishing',
        ByproductStock.source_id == id, ByproductStock.jenis_produk == 'broken')
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    for wrapper in await db.scalars(query.order_by(Peristiwa.id.desc()).offset((page-1)*25).limit(25)):
        for eid in wrapper.muatan['result']['events']:
            event, state, _ = await s.root_state(db, eid)
            history.append(dict(id=eid, url='/kepemilikan/'+str(eid), time=event.waktu.isoformat(),
                                status=state['status'], quantity=state['quantity'], kg=state['kg'],
                                from_label=state['parties'][str(state['owners'][0])],
                                to_label=state['parties'][str(state.get('customer'))], note=state.get('note', '')))
    visible = {k: (str(v) if isinstance(v, D) else v) for k, v in src.items() if k not in ('proc', 'raw', 'owner_balance')}
    return dict(parts=[visible], baseline=s.sign(dict(raw=src['raw'], total=str(src['total']),
                free=str(src['available']), owner=src['owner'], balance=str(src['owner_balance']), warehouse=src['warehouse_id'])),
                can_transfer=src['can_transfer'], bulk_key='', bulk_options=[], bulk_total=0, bulk_page=1, bulk_pages=0,
                history=history, history_total=total, page=page, pages=math.ceil(total/25), back=f'/stok/sumber/{KIND}/{id}')


async def pelanggan(db, *, user, kind, id, q='', page=1):
    src = await sumber(db, user, kind, id)
    await s.izin(db, user, [src['warehouse_id']])
    return await detail.pelanggan_sumber(db, src=src, q=q, page=page)


async def periksa(db, *, user, kind, id, req):
    src = await sumber(db, user, kind, id)
    await s.izin(db, user, [src['warehouse_id']])
    if not src['can_transfer']:
        raise PermissionError('Sumber tidak mengizinkan perpindahan.')
    context = await konteks(db, user=user, kind=kind, id=id)
    if req['baseline'] != context['baseline']:
        raise s.InventoryError('Saldo atau identitas sumber berubah. Isian dipertahankan; periksa ulang data terbaru.')
    body = detail.normalized(req)
    amount = D(body['quantity'])
    if not amount.is_finite() or amount <= 0 or amount > src['available'] or amount != angka(amount):
        raise s.InventoryError('Jumlah kg harus positif, paling banyak dua desimal, dan tidak melebihi hasil bebas.')
    if D(body['bulk']) != 0 or body['bulk_key']:
        raise s.InventoryError('Hasil otomatis tidak digabung dengan sumber lain.')
    dest, label = await detail.tujuan(db, user, dict(kind='curah', owner=src['owner']), body['destination'])
    destination = await saldo(db, dest, src['warehouse_id'])
    part = dict(context['parts'][0], quantity=str(amount), kg=str(amount),
                after=str(src['total']-amount), available_after=str(src['available']-amount), destination_before=dict(kg=str(destination)))
    plan = dict(parts=[part], from_label=src['pemilik'], to_label=label, to_owner=dest, note=body['note'],
                baseline=context['baseline'], request=body, physical_unchanged=True)
    return dict(plan=plan, review=s.sign(dict(actor=user.id, key=req['key'], plan=plan)))


async def simpan(db, *, user, kind, id, req):
    from app.services.activity_log import log_activity
    await s.izin(db, user)
    await s.lock(db)
    key = f'kepemilikan-detail:{user.id}:{req["key"]}'
    body = detail.normalized(req)
    old = await db.scalar(select(Peristiwa).where(Peristiwa.jenis == OP, Peristiwa.kunci_kiriman == key))
    if old:
        await sumber(db, user, kind, id)
        source_kind, source_id = old.muatan['source'].split(':')
        bound = await db.get(ByproductStock, int(source_id)) if source_kind == 'curah' else None
        if not bound or bound.source_type != 'polishing' or bound.source_id != id or old.muatan['request'] != body:
            raise s.InventoryError('Kunci permintaan sudah digunakan untuk isian berbeda.')
        return dict(old.muatan['result'], retry=True)
    src = await sumber(db, user, kind, id, locked=True)
    checked = await periksa(db, user=user, kind=kind, id=id, req=req)
    if not req.get('confirm') or not hmac.compare_digest(req.get('review', ''), checked['review']):
        raise s.InventoryError('Periksa ulang dampak terbaru dan konfirmasikan sebelum menyimpan.')
    amount = D(body['quantity'])
    owner, dest = src['owner'], checked['plan']['to_owner']
    before = [await saldo(db, owner, src['warehouse_id']), await saldo(db, dest, src['warehouse_id'])]
    now = now_local()
    row = ByproductStock(jenis_produk='broken', source_type='polishing', source_id=id, berat_kg=amount,
                         jasa_id=owner, warehouse_id=src['warehouse_id'], tanggal=now.date(), waktu=now, input_by=user.id)
    db.add(row)
    await db.flush()
    await log_activity(db, table_name='byproduct_stock', record_id=row.id, action='INSERT', changed_by=user.id,
                       aksi='broken_catat_otomatis', gudang='g2', field_name='sumber_pindah_kepemilikan', alasan=body['note'],
                       new_value=f'{src["code"]}: {amount:.2f} kg hasil existing diikat untuk pindah kepemilikan; bukan hasil/packing/penerimaan baru.')
    if [await saldo(db, owner, src['warehouse_id']), await saldo(db, dest, src['warehouse_id'])] != before:
        raise s.InventoryError('Pengikatan sumber mengubah saldo; seluruh perpindahan dibatalkan.')
    native = dict(body, baseline=(await detail.konteks(db, user=user, kind='curah', id=row.id))['baseline'],
                  key=req['key'])
    proof = await detail.periksa(db, user=user, kind='curah', id=row.id, req=native)
    native.update(review=proof['review'], confirm=True)
    result = await detail.simpan(db, user=user, kind='curah', id=row.id, req=native)
    if [await saldo(db, owner, src['warehouse_id']), await saldo(db, dest, src['warehouse_id'])] != [before[0]-amount, before[1]+amount]:
        raise s.InventoryError('Konservasi saldo gagal; seluruh perpindahan dibatalkan.')
    return result
