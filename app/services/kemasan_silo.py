"""Karung hasil samping ke silo: sumber SKU utuh, kg nyata, satu transaksi.

Isi kemasan dibukukan sebagai curah bertaut asal, lalu dipindah melalui writer
silo existing. Tanda terima idempoten mempertahankan pemakaian karung kosong;
membongkar isi tidak menerima karung kosong kembali.
"""
from decimal import Decimal
from sqlalchemy import select
from app.models import (FinishedGoodsStock, ProductSku, PackageSize, Brand,
                        PackagingMaterial, ByproductStock, Jasa, Peristiwa)

KINDS = {'broken', 'menir', 'reject'}
D = lambda v: Decimal(str(v))


def urai(jenis, sumber):
    from app.penggilingan.gudang2.service import Gudang2Error
    kind, _, scope = str(jenis).partition('|')
    sku, _, owner = str(sumber).partition('|')
    if kind not in KINDS or scope not in {'pabrik', 'jasa'}:
        raise Gudang2Error('Pilih jenis hasil samping dan pemilik yang sesuai.')
    if sku != 'otomatis' and (not sku.startswith('sku:') or not sku[4:].isdigit()):
        raise Gudang2Error('Pilih sumber kemasan yang tersedia.')
    if (scope == 'pabrik') != (owner == 'pabrik') or (owner != 'pabrik' and not owner.isdigit()):
        raise Gudang2Error('Pemilik kemasan tidak sesuai dengan kartu stok.')
    return kind, None if sku == 'otomatis' else int(sku[4:]), None if owner == 'pabrik' else int(owner)


async def otomatis(db, kind, owner):
    """Pembagian otomatis existing dari sumber non-FG; bukan timbang baru."""
    from app.penggilingan.gudang2 import service as g2
    from app.services.jenis_hasil_samping import ukuran_otomatis
    if kind == 'broken':
        from app.services.rencana_broken_silo import rincian as legacy
        info = await legacy(db,'pemilik|'+('pabrik' if owner is None else str(owner)))
        if info['pembukuan_persiapan']['items']:
            raise g2.Gudang2Error('Ada pembukuan sumber yang perlu diperiksa. Gunakan jalur kg atau minta Admin meninjau sumber.')
        rows = [(r['id'],r['tipe'],D(r['curah'])+D(r['mesin']),r['kode']) for r in info['sumber']]
    else:
        from app.penggilingan.gudang2.rencana_hasil_samping import saldo_sumber
        from app.services.cakupan_fasilitas import KonteksGudang
        wid = await g2._g2_warehouse_id(db)
        scope = KonteksGudang(role='operator',default_warehouse_id=wid,id=0,stock_warehouse_filter=wid)
        data = await saldo_sumber(db,kind,owner,user=scope)
        rows = [(getattr(p,'byproduct_stock_id',None) or p.id,
                 'stok' if getattr(p,'byproduct_stock_id',None) else 'polishing',
                 max(D(0),D(w)-D(r.get('kemasan_pemilik',0))),p.kode_proses)
                for (p,w),r in zip(data['candidates'],data['sumber'])]
    rows = [r for r in rows if r[2]>0]
    size = ukuran_otomatis(kind)
    total = sum((w for _,_,w,_ in rows),D(0))
    return int(size),int(total//D(size)),total,rows


async def sumber(db, kind, sku_id, owner, *, locked=False):
    from app.penggilingan.gudang2 import service as g2
    from app.penggilingan.gudang2.rencana_beras import sumber_karung_beras, berat_karung_nyata
    from app.services.saldo_broken_silo import karung_bebas
    sku = await db.get(ProductSku, sku_id)
    if kind not in KINDS or sku is None or sku.kategori != kind:
        raise g2.Gudang2Error('Jenis dan kemasan sumber tidak cocok.')
    if owner is not None and await db.get(Jasa, owner) is None:
        raise g2.Gudang2Error('Pemilik stok tidak ditemukan.')
    size = await db.get(PackageSize, sku.package_size_id)
    if not size or D(size.ukuran_kg) <= 0:
        raise g2.Gudang2Error('Ukuran kemasan sumber tidak sah.')
    wid = await g2._g2_warehouse_id(db)
    rows, saldo = await sumber_karung_beras(db, sku_id, None, owner,
                                           kunci=locked, warehouse_id=wid)
    free = []
    for row, n, _ in rows:
        n = min(n, await karung_bebas(db, row))
        if n:
            free.append((row, n, berat_karung_nyata(row, n)))
    return sku, size, free, min(saldo, sum((w for _, _, w in free), D(0)))


def alokasi(rows, jumlah):
    from app.penggilingan.gudang2.service import Gudang2Error
    from app.penggilingan.gudang2.rencana_beras import berat_karung_nyata
    if isinstance(jumlah, bool) or not isinstance(jumlah, int) or jumlah <= 0:
        raise Gudang2Error('Isi jumlah karung bulat lebih dari nol.')
    available = sum(n for _, n, _ in rows)
    if jumlah > available:
        raise Gudang2Error(f'Stok kemasan yang dipilih tinggal {available} karung; periksa jumlahnya.')
    remaining = jumlah
    plan = []
    for row, n, _ in rows:
        take = min(n, remaining)
        if take:
            plan.append((row, take, berat_karung_nyata(row, take)))
            remaining -= take
        if not remaining:
            break
    return plan


async def pilihan(db, jenis):
    from app.services.cakupan_fasilitas import lokasi
    from app.penggilingan.gudang2 import service as g2
    from app.services.jasa import nama_pemilik
    kind, _, scope = str(jenis).partition('|')
    if kind not in KINDS or scope not in {'pabrik', 'jasa'}:
        return []
    wid = await g2._g2_warehouse_id(db)
    pairs = (await db.execute(select(FinishedGoodsStock.product_sku_id, FinishedGoodsStock.jasa_id)
        .join(ProductSku).where(ProductSku.kategori == kind, FinishedGoodsStock.jumlah_karung > 0,
             lokasi(FinishedGoodsStock) == wid,
             FinishedGoodsStock.jasa_id.is_(None) if scope == 'pabrik' else FinishedGoodsStock.jasa_id.is_not(None))
        .distinct().order_by(FinishedGoodsStock.product_sku_id, FinishedGoodsStock.jasa_id))).all()
    result = []
    owners = {None} if scope == 'pabrik' else {owner for _,owner in pairs}
    if scope == 'jasa':
        from app.models import PolishingProcess
        owners.update((await db.scalars(select(PolishingProcess.jasa_id).where(
            lokasi(PolishingProcess)==wid,PolishingProcess.jasa_id.is_not(None)))).all())
        owners.update((await db.scalars(select(ByproductStock.jasa_id).where(
            lokasi(ByproductStock)==wid,ByproductStock.jenis_produk==kind,ByproductStock.jasa_id.is_not(None)))).all())
    for owner in sorted(owners,key=lambda x:x or 0):
        try:
            size,n,kg,_ = await otomatis(db,kind,owner)
        except g2.Gudang2Error:
            continue
        if n:
            name = await nama_pemilik(db,owner) if owner else 'Milik pabrik'
            result.append(dict(value='otomatis|'+('pabrik' if owner is None else str(owner)),
                label=f'{name} · Kemasan otomatis {size} kg · {n} karung'))
    for sku_id, owner in pairs:
        sku, size, rows, kg = await sumber(db, kind, sku_id, owner)
        n = sum(n for _, n, _ in rows)
        if not n or kg <= 0:
            continue
        material = await db.get(PackagingMaterial, sku.packaging_material_id)
        brand = await db.get(Brand, sku.brand_id) if sku.brand_id else None
        label = f"{brand.nama if brand else 'Tanpa merek'} · {material.nama} · {size.ukuran_kg:g} kg nominal · {n} karung"
        if owner is not None:
            label += ' · ' + (await nama_pemilik(db, owner) or 'Pemilik jasa')
        result.append(dict(value=f"sku:{sku_id}|{owner if owner is not None else 'pabrik'}", label=label))
    return result


async def rincian(db, jenis, source, jumlah=None, silo=''):
    from app.services.jasa import nama_pemilik
    from app.services.angka import angka_wajar
    from app.penggilingan.gudang2 import service as g2
    kind, sku_id, owner = urai(jenis, source)
    if sku_id is None:
        size,n,saldo,raw = await otomatis(db,kind,owner)
        out=dict(jenis=kind,jenis_label=kind.title(),pemilik=await nama_pemilik(db,owner) if owner else 'Milik pabrik',
            bentuk='kemasan',otomatis=True,merek='Kemasan otomatis',bahan='Dari stok tercatat',ukuran=size,
            saldo_kg=float(saldo),karung=n,fifo=[dict(stok_id=None,kode=code,asal=typ,kg=float(w),karung=None) for _,typ,w,code in raw],
            rencana=None,pesan='',peringatan_tujuan='',proses_penerima=[])
        if jumlah is not None and str(jumlah).strip():
            try:
                number=angka_wajar(jumlah,'Jumlah karung')
                if not number.is_integer() or number>n:raise ValueError(f'Isi jumlah karung bulat, maksimal {n}.')
                kg=D(int(number)*size)
                left=kg;used=[]
                for ident,typ,w,code in raw:
                    take=min(left,w)
                    if take:used.append(dict(stok_id=None,kode=code,asal=typ,kg=float(take),karung=None))
                    left-=take
                    if left<=0:break
                out['rencana']=dict(kg=float(kg),karung=int(number),silo=silo,sisa_kg=float(saldo-kg),sisa_karung=n-int(number),fifo=used)
            except ValueError as exc:out['pesan']=str(exc)
        return out
    sku, size, rows, saldo = await sumber(db, kind, sku_id, owner)
    material = await db.get(PackagingMaterial, sku.packaging_material_id)
    brand = await db.get(Brand, sku.brand_id) if sku.brand_id else None
    def line(row, n, kg):
        return dict(stok_id=row.id, kode=f'Stok #{row.id}', asal=f'{row.source_type} #{row.source_id}',
                    kg=float(kg), karung=n)
    out = dict(jenis=kind, jenis_label=kind.title(), pemilik=await nama_pemilik(db, owner) if owner else 'Milik pabrik',
        bentuk='kemasan', merek=brand.nama if brand else 'Tanpa merek', bahan=material.nama,
        ukuran=float(size.ukuran_kg), saldo_kg=float(saldo), karung=sum(n for _, n, _ in rows),
        fifo=[line(*r) for r in rows], rencana=None, pesan='', peringatan_tujuan='', proses_penerima=[])
    if jumlah is None or str(jumlah).strip() == '':
        return out
    try:
        number = angka_wajar(jumlah, 'Jumlah karung')
        if not number.is_integer():
            raise ValueError('Isi jumlah karung bulat lebih dari nol.')
        plan = alokasi(rows, int(number))
        kg = sum((w for _, _, w in plan), D(0))
        if kg > saldo:
            raise g2.Gudang2Error('Saldo kemasan berubah atau sedang dialokasikan; periksa stok terbaru.')
        out['rencana'] = dict(kg=float(kg), karung=int(number), silo=silo,
            sisa_kg=float(saldo-kg), sisa_karung=out['karung']-int(number), fifo=[line(*r) for r in plan])
    except (ValueError, g2.Gudang2Error) as exc:
        out['pesan'] = str(exc)
    return out


async def pindahkan(db, *, user, jenis, source, jumlah, silo):
    from app.penggilingan.gudang2 import service as g2
    from app.services.cakupan_fasilitas import lokasi
    from app.services.activity_log import log_activity
    from app.database import now_local
    kind, sku_id, owner = urai(jenis, source)
    wid = await g2._g2_warehouse_id(db)
    if not g2.is_operator_gudang2(user, wid):
        raise g2.Gudang2Error('Hanya petugas Gudang 2 yang berwenang dapat memasukkan kemasan ke silo.')
    if sku_id is None:
        size,n,saldo,raw=await otomatis(db,kind,owner)
        if isinstance(jumlah,bool) or not isinstance(jumlah,int) or not 0<jumlah<=n:
            raise g2.Gudang2Error(f'Isi jumlah karung bulat, maksimal {n}.')
        kg=D(size*jumlah);codes=[]
        if kind == 'broken':
            left=kg
            for ident,typ,available,_ in raw:
                take=min(left,available)
                if not take:continue
                if typ=='polishing':
                    from app.models import PolishingProcess
                    proc=await db.get(PolishingProcess,ident)
                    r=await g2.masukkan_broken_ke_silo(db,user=user,kode_pol=proc.kode_proses,
                        jasa_id=owner,nama_silo=silo,berat_kg=float(take),commit=False)
                    codes.extend(r.kodes)
                else:
                    r=await g2.pindah_broken_ke_silo(db,user=user,byproduct_stock_id=ident,
                        nama_silo=silo,berat=float(take),commit=False)
                    codes.append(r.kode_pindah)
                left-=take
                if left<=0:break
            from app.models import BrokenKeSilo
            from sqlalchemy import func
            actual=await db.scalar(select(func.coalesce(func.sum(BrokenKeSilo.berat_kg),0)).where(BrokenKeSilo.kode_pindah.in_(codes)))
            if D(actual)!=kg:
                raise g2.Gudang2Error('Bobot antar sumber perlu diperiksa; seluruh pemindahan dibatalkan.')
        else:
            result=await g2.masukkan_hasil_samping_ke_silo(db,user=user,jenis=kind,jasa_id=owner,
                       nama_silo=silo,berat_kg=float(kg),commit=False,hanya_curah=True)
            codes=result['codes']
        return dict(kg=float(kg),karung=jumlah,silo=silo,codes=codes,kemasan=[],
                    ukuran_nominal=size,otomatis=True)
    # Caller holds the same balance lock as dispatch/other silo writers.
    sku, size, rows, saldo = await sumber(db, kind, sku_id, owner, locked=True)
    plan = alokasi(rows, jumlah)
    kg = sum((w for _, _, w in plan), D(0))
    if kg > saldo:
        raise g2.Gudang2Error('Saldo kemasan berubah atau sedang dialokasikan; periksa stok terbaru.')
    dest = await g2.get_g2_silo(db, silo)
    if dest is None:
        raise g2.Gudang2Error('Pilih silo tujuan yang tersedia.')
    g2._pastikan_komoditas_silo(dest, kind)
    now = now_local()
    bag_use, raw_ids, codes = [], [], []
    customer = (await db.get(Jasa, owner)).pelanggan_id if owner is not None else None
    for row, n, weight in plan:
        raw = ByproductStock(jenis_produk=kind, source_type=row.source_type, source_id=row.source_id,
              berat_kg=weight, tanggal=now.date(), waktu=now, input_by=user.id,
              jasa_id=owner, warehouse_id=wid)
        row.jumlah_karung -= n
        row.berat_total_kg = D(row.berat_total_kg)-weight
        # Retain the original source row/FKs even when it reaches zero.
        db.add(raw)
        await db.flush()
        raw_ids.append(raw.id)
        bag_use.append(dict(stock_id=row.id, byproduct_id=raw.id, sku_id=sku_id,
            material=sku.packaging_material_id, size=sku.package_size_id, brand=sku.brand_id,
            customer=customer, warehouse=row.warehouse_kemasan_id or wid,
            count=n if row.kemasan_mengurangi_stok else 0, sacks=n, kg=str(weight)))
        await log_activity(db, table_name='finished_goods_stock', record_id=row.id,
            action='UPDATE', changed_by=user.id, aksi='hasil_samping_bongkar_karung',
            new_value=f'{kind}: {n} karung / {weight} kg → stok curah #{raw.id} → Silo {silo}')
        if kind == 'broken':
            result = await g2.pindah_broken_ke_silo(db, user=user, byproduct_stock_id=raw.id,
                        nama_silo=silo, berat=float(weight), commit=False)
            codes.append(result.kode_pindah)
            if D(result.berat_kg) != weight:
                raise g2.Gudang2Error('Saldo sumber berubah; pemindahan dibatalkan seluruhnya.')
    if kind != 'broken':
        result = await g2.masukkan_hasil_samping_ke_silo(db, user=user, jenis=kind,
                 jasa_id=owner, nama_silo=silo, berat_kg=float(kg), commit=False,
                 byproduct_stock_ids=raw_ids)
        codes = result['codes']
    return dict(kg=float(kg), karung=jumlah, silo=silo, codes=codes, kemasan=bag_use,
                ukuran_nominal=float(size.ukuran_kg),otomatis=False)


async def karung_terpakai(db, material_id, size_id, brand_id, pelanggan_id, warehouse_id):
    """Consumed packages are frozen by the committed native receipt, once."""
    from app.services.kiriman_samping_silo import JENIS
    rows = await db.scalars(select(Peristiwa.muatan['hasil']['kemasan']).where(
        Peristiwa.jenis == JENIS, Peristiwa.muatan['aksi'].as_string() == 'kemasan-silo'))
    customers = set(pelanggan_id) if isinstance(pelanggan_id, list) else {pelanggan_id}
    return sum(int(p['count']) for parts in rows if parts for p in parts
        if (p['material'],p['size'],p['brand']) == (material_id,size_id,brand_id)
        and p['customer'] in customers and (warehouse_id is None or p['warehouse'] == warehouse_id))
