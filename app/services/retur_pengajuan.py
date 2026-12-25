"""Pengajuan retur beridentitas asal; seluruh penulis mengunci pengiriman dulu.

Kunci header asal membuat pemeriksaan sisa kumulatif serial, termasuk dua
penerimaan berbeda pada item yang sama. Tiket ikut dikunci sebelum diperiksa;
indeks unik lama tetap menjadi pagar terakhir penerimaan ganda.
"""
from decimal import Decimal
import os

from sqlalchemy import select, text

from app.database import now_local
from app.models import (CustomerReturn, CustomerReturnItem, KemasanTara, OutgoingItem, OutgoingRecord,
                        PackageSize, PackagingMaterial, ProductSku)
from app.penggilingan.inventory.models import ReturPemeriksaanLog, ReturRincian
from app.services.retur import angka
from app.services.retur_pemeriksaan import BarisBobot, periksa_bobot

# Code-only recovery switch. The tested recovery commit turns off v2 stock
# writers while keeping v2 readers and every legacy return path available.
RETUR_AKTUAL_AKTIF = True
PESAN_AKTUAL_NONAKTIF = ('Retur sebagian barang kemasan sementara tidak tersedia. '
                        'Data yang sudah diterima tetap dapat dibaca.')


def bentuk_stok(muatan):
    """Legacy is intact packaging; v2 explicitly separates physical bags.

    Unknown formats fail closed. A physical opened bag is not an intact
    stock bag, and must not exhaust the shipment's intact-bag allowance.
    """
    if 'format_retur' not in muatan and 'bentuk_stok' not in muatan:
        return 'kemasan'
    if (muatan.get('format_retur') != 2 or muatan.get('bentuk_stok') != 'curah'
            or muatan.get('item_type') not in ('finished_goods','fg_curah')):
        raise ValueError('Format penerimaan retur belum didukung. Periksa versi aplikasi.')
    return 'curah'


def karung_stok(muatan):
    return 0 if bentuk_stok(muatan) == 'curah' else muatan['jumlah_karung']


def jumlah_input(muatan):
    return (muatan['jumlah_karung'] if muatan['item_type'] == 'finished_goods'
            and bentuk_stok(muatan) != 'curah' else muatan['berat_kg'])


async def kunci_asal(db, pengiriman_id):
    asal = await db.scalar(select(OutgoingRecord).where(
        OutgoingRecord.id == pengiriman_id).with_for_update().execution_options(populate_existing=True))
    if not asal or asal.status != 'selesai':
        raise ValueError('Retur hanya dapat diajukan dari pengiriman yang sudah keluar.')
    if not asal.pelanggan_id:
        raise ValueError('Pengiriman belum memiliki identitas pelanggan yang sah.')
    from app.models import Jasa
    if await db.scalar(select(OutgoingItem.id).join(Jasa, Jasa.id == OutgoingItem.jasa_id).where(
            OutgoingItem.outgoing_record_id == asal.id,
            Jasa.pelanggan_id != asal.pelanggan_id).limit(1)):
        raise ValueError('Identitas pemilik item pengiriman perlu diperiksa.')
    return asal


async def kunci_tiket(db, tiket_id, pelanggan_id, *, penerimaan_id=None):
    from app.services import klaim_tiket
    await klaim_tiket.ikat(db, tiket_id, 'retur_pelanggan')
    tiket = (await db.execute(text('''
        SELECT t.*, p.nama_pelanggan FROM timbangan_transaksi t
        LEFT JOIN pelanggan p ON p.id=t.pelanggan_id
        WHERE t.id=:id FOR UPDATE OF t
    '''), {'id': tiket_id})).mappings().first()
    if (not tiket or tiket['arah'] != 'RETUR_MASUK'
            or tiket['status_transaksi'] != 'AKTIF'
            or tiket['status_tiket'] not in ('TERBUKA', 'SELESAI')
            or tiket['pelanggan_id'] != pelanggan_id):
        raise ValueError('Pilih tiket RTP aktif milik pelanggan pengiriman ini.')
    pemakai = await db.scalar(select(CustomerReturn.id).where(
            CustomerReturn.timbangan_transaksi_id == tiket_id))
    if pemakai is not None and pemakai != penerimaan_id:
        raise ValueError('Tiket sudah digunakan untuk penerimaan retur.')
    if penerimaan_id is not None and pemakai != penerimaan_id:
        raise ValueError('Tiket bukan milik penerimaan yang dikoreksi.')
    for nama in ('timbang1_kg',):
        if tiket[nama] is None or angka(tiket[nama], 'Bobot timbang pertama', 1_000_000, '.01') <= 0:
            raise ValueError('Data timbang pertama tiket belum sah.')
    if tiket['status_tiket'] == 'SELESAI':
        for nama in ('timbang2_kg', 'berat_barang_kg'):
            if tiket[nama] is None or angka(tiket[nama], 'Bobot tiket', 1_000_000, '.01') <= 0:
                raise ValueError('Data timbang kedua tiket belum sah.')
    koreksi = (await db.execute(text('''
        SELECT id,akun_id,akun_nama,waktu,ringkasan FROM timbangan_audit
        WHERE entitas='transaksi' AND entitas_id=:kode AND aksi='KOREKSI'
        ORDER BY id DESC LIMIT 1
    '''), {'kode': tiket['kode']})).mappings().first()
    return dict(tiket, koreksi_timbang=(dict(id=koreksi['id'], akun_id=koreksi['akun_id'],
        nama=koreksi['akun_nama'], waktu=str(koreksi['waktu']), alasan=koreksi['ringkasan'])
        if koreksi else None))


async def sisa_asal(db, pengiriman_id, *, kecuali=None):
    """Termasuk pengajuan belum diterima: bukan sekadar stok yang sudah masuk."""
    items = (await db.scalars(select(OutgoingItem).where(
        OutgoingItem.outgoing_record_id == pengiriman_id).order_by(OutgoingItem.id)
        .execution_options(populate_existing=True))).all()
    terpakai = {i.id: {'karung': 0, 'kg': Decimal('0'),
                       'diterima_karung': 0, 'diterima_kg': Decimal('0')} for i in items}
    pengajuan = (await db.scalars(select(ReturRincian).where(
        ReturRincian.outgoing_record_id == pengiriman_id))).all()
    for r in pengajuan:
        if r.id == kecuali or r.status_pemeriksaan == 'dibatalkan':
            continue
        for m in r.muatan:
            identitas = m.get('outgoing_item_id')
            if identitas not in terpakai:
                raise ValueError('Hubungan rincian retur perlu diperiksa administrator.')
            terpakai[identitas]['karung'] += karung_stok(m)
            terpakai[identitas]['kg'] += Decimal(m['berat_kg'])
            if r.customer_return_id:
                terpakai[identitas]['diterima_karung'] += karung_stok(m)
                terpakai[identitas]['diterima_kg'] += Decimal(m['berat_kg'])
    # Penerimaan historis yang memiliki tautan item eksplisit tetapi tidak
    # mempunyai pengajuan juga menghabiskan batas. Yang sudah terwakili JSON
    # pengajuan diterima tidak dijumlahkan kedua kalinya; jangan cocokkan SKU.
    terwakili=select(ReturRincian.customer_return_id).where(
        ReturRincian.outgoing_record_id==pengiriman_id,
        ReturRincian.status_pemeriksaan!='dibatalkan',ReturRincian.customer_return_id.is_not(None))
    # Subkueri memakai snapshot pembacaan penerimaan yang sama. Jika pekerja
    # menerima pengajuan di sela pembacaan GET, penerimaan baru tidak dihitung
    # lagi sebagai penerimaan historis yang terpisah dari pengajuan itu.
    q=select(CustomerReturnItem).where(CustomerReturnItem.outgoing_item_id.in_(terpakai),
        CustomerReturnItem.customer_return_id.not_in(terwakili))
    for i in (await db.scalars(q)).all():
        saldo=terpakai[i.outgoing_item_id]
        saldo['karung']+=i.jumlah_karung;saldo['diterima_karung']+=i.jumlah_karung
        saldo['kg']+=Decimal(str(i.berat_total_kg));saldo['diterima_kg']+=Decimal(str(i.berat_total_kg))
    return items, terpakai


async def susun_muatan(db, items, terpakai, jumlah, kemasan_item=None, karung_item=None,
                      *, bentuk_item=None):
    """Identitas/pemilik selalu dari item asal; klien hanya mengirim jumlah.

    Kemasan utuh dihitung ukuran × karung seperti penerimaan lama. Kemasan
    terbuka/sebagian dipilih eksplisit sebagai curah berbobot aktual; wadah
    fisiknya hanya untuk toleransi, bukan jumlah karung stok. PK/gabah tetap
    mencatat kg dan karung fisik seperti sebelumnya.
    """
    if set(jumlah) - {i.id for i in items}:
        raise ValueError('Item bukan bagian dari pengiriman asal.')
    hasil = []
    for item in items:
        bentuk = (bentuk_item or {}).get(item.id, 'curah' if item.item_type=='fg_curah' else 'kemasan')
        if item.item_type=='fg_curah' and bentuk!='curah':raise ValueError('Beras curah dikembalikan dalam kg, bukan karung.')
        if bentuk not in ('kemasan', 'curah') or (bentuk == 'curah' and item.item_type not in ('finished_goods','fg_curah')):
            raise ValueError('Bentuk penerimaan retur tidak sah untuk barang asal.')
        if bentuk == 'curah' and not RETUR_AKTUAL_AKTIF:
            raise ValueError(PESAN_AKTUAL_NONAKTIF)
        nilai = angka(jumlah.get(item.id, '0'), 'Jumlah retur', 1_000_000, '.01')
        if nilai == 0:
            continue
        sku = None
        tara = None
        material_id = ukuran_id = None
        if item.item_type == 'finished_goods':
            sku = await db.get(ProductSku, item.product_sku_id)
            ukuran = await db.get(PackageSize, sku.package_size_id) if sku else None
            if not ukuran or ukuran.ukuran_kg <= 0:
                raise ValueError('Ukuran kemasan barang asal tidak sah.')
            if bentuk == 'curah':
                # Actual returned mass; the container count is only for
                # tolerance. It never creates an intact nominal stock bag.
                n = angka((karung_item or {}).get(item.id), 'Jumlah karung fisik', 100_000, '1')
                if n != int(n):
                    raise ValueError('Jumlah karung fisik harus bulat.')
                if n and (item.jumlah_karung is None or n > item.jumlah_karung):
                    raise ValueError('Jumlah karung fisik melebihi pengiriman asal atau jumlah asal belum tercatat.')
                count, berat = int(n), nilai
            else:
                if nilai != int(nilai):
                    raise ValueError('Jumlah retur barang kemasan harus karung bulat.')
                count = int(nilai)
                berat = Decimal(str(ukuran.ukuran_kg)) * count
            material_id, ukuran_id = sku.packaging_material_id, sku.package_size_id
        elif item.item_type=='fg_curah':
            sku=await db.get(ProductSku,item.product_sku_id)
            if not sku or sku.kategori not in ('beras_putih','beras_b'):raise ValueError('Identitas beras curah asal tidak sah.')
            berat=nilai;count=0
        elif item.item_type in ('pk_langsung', 'pk_g2', 'gabah_langsung', 'byproduct_curah'):
            if ((item.item_type == 'pk_langsung' and item.milling_process_id is None)
                    or (item.item_type == 'gabah_langsung' and item.gabah_kering_lot_id is None)
                    or (item.item_type == 'byproduct_curah' and not item.jenis_byproduct)):
                raise ValueError('Identitas sumber barang pengiriman belum lengkap.')
            berat = nilai
            count = 0
            if item.item_type != 'byproduct_curah':
                n = angka((karung_item or {}).get(item.id), 'Jumlah karung retur', 100_000, '1')
                if n <= 0 or n != int(n):
                    raise ValueError('Isi jumlah karung fisik yang kembali untuk PK/gabah.')
                count = int(n)
            if count:
                ukuran_id = await db.scalar(select(PackageSize.id).where(PackageSize.ukuran_kg == 50, PackageSize.aktif.is_(True)))
                if item.item_type in ('pk_langsung', 'pk_g2'):
                    material_id = await db.scalar(select(PackagingMaterial.id).where(
                        PackagingMaterial.kode == 'karung_pk', PackagingMaterial.aktif.is_(True)))
                else:
                    # Pengiriman gabah lama tidak menyimpan jenis karung.
                    # Jenis karung penerimaan harus dipilih secara eksplisit;
                    # tidak menebak dari daftar tara yang kebetulan tersedia.
                    dipilih = (kemasan_item or {}).get(item.id)
                    if dipilih:
                        material_id = await db.scalar(select(PackagingMaterial.id).where(
                            PackagingMaterial.id == int(dipilih), PackagingMaterial.aktif.is_(True)))
                        if not material_id:
                            raise ValueError('Jenis karung penerimaan tidak tersedia.')
        else:
            raise ValueError('Jenis item pengiriman belum memiliki aturan penerimaan retur.')
        if (item.jumlah_karung is not None
                and (0 if bentuk == 'curah' else count) + terpakai[item.id]['karung'] > item.jumlah_karung):
            raise ValueError('Jumlah retur kumulatif melebihi jumlah karung yang dikirim.')
        if berat + terpakai[item.id]['kg'] > Decimal(str(item.berat_kg)):
            raise ValueError('Jumlah retur kumulatif melebihi berat yang dikirim.')
        if count and material_id and ukuran_id:
            tara = await db.scalar(select(KemasanTara.tara_per_karung_kg).where(
                KemasanTara.packaging_material_id == material_id,
                KemasanTara.package_size_id == ukuran_id))
        hasil.append(dict(outgoing_item_id=item.id, item_type=item.item_type,
            sku_id=item.product_sku_id, quality_id=item.rice_quality_standard_id,
            jasa_id=item.jasa_id, jumlah_karung=count, berat_kg=str(berat),
            packaging_material_id=material_id, package_size_id=ukuran_id,
            tara_per_karung_kg='0',
            # Nilai ini hanya untuk pemeriksaan, tidak dikirim sebagai
            # potongan tara ke Pos Timbang atau ke penerimaan stok.
            tara_toleransi_kg=str(tara) if tara is not None else None))
        if bentuk == 'curah':
            hasil[-1].update(format_retur=2, bentuk_stok='curah')
    if not hasil:
        raise ValueError('Isi jumlah retur lebih dari nol pada minimal satu barang.')
    if sum(m['jumlah_karung'] for m in hasil) > 100_000:
        raise ValueError('Total jumlah karung melampaui batas satu tiket timbang.')
    return hasil


def cuplikan(rincian):
    return dict(tiket_id=rincian.timbangan_transaksi_id, muatan=rincian.muatan,
                hasil=rincian.hasil_pemeriksaan, wajib_manual=rincian.wajib_manual,
                pengiriman_id=rincian.outgoing_record_id, status=rincian.status_pemeriksaan)


async def batalkan(db, *, identitas, pelaku, alasan):
    """Melepas klaim jumlah draf yang belum menjadi penerimaan; tanpa stok."""
    from app.peran import can_see_financials
    if not can_see_financials(pelaku):
        raise ValueError('Pembatalan pengajuan hanya tersedia bagi pengguna berwenang.')
    awal = await db.get(ReturRincian, identitas)
    if not awal or not awal.outgoing_record_id:
        raise ValueError('Pengajuan retur tidak tersedia.')
    await db.scalar(select(OutgoingRecord).where(
        OutgoingRecord.id == awal.outgoing_record_id).with_for_update())
    rincian = await db.scalar(select(ReturRincian).where(ReturRincian.id == identitas)
        .with_for_update().execution_options(populate_existing=True))
    if rincian.customer_return_id:
        raise ValueError('Penerimaan sudah masuk stok dan tidak dapat dibatalkan sebagai pengajuan.')
    if not alasan or not alasan.strip() or len(alasan) > 500:
        raise ValueError('Isi alasan pembatalan, maksimal 500 karakter.')
    if rincian.status_pemeriksaan == 'dibatalkan':
        return rincian
    sebelum = cuplikan(rincian)
    rincian.status_pemeriksaan = 'dibatalkan'
    db.add(ReturPemeriksaanLog(retur_rincian_id=rincian.id, pelaku_id=pelaku.id,
        waktu=now_local(), aksi='dibatalkan', alasan=alasan.strip(), sebelum=sebelum,
        sesudah=cuplikan(rincian)))
    return rincian


async def simpan(db, *, pengiriman_id, tiket_id, jumlah, pelaku_id,
                 pengajuan_id=None, alasan=None, catatan=None, catatan_item=None,
                 kemasan_item=None, karung_item=None, bentuk_item=None, intent_id=None):
    """Tidak commit: pengajuan dan pemeriksaan disimpan dalam transaksi pemanggil."""
    from app.models import User
    from app.peran import can_see_financials
    pelaku = await db.get(User, pelaku_id)
    if not pelaku or pelaku.status != 'aktif' or not can_see_financials(pelaku):
        raise ValueError('Pengajuan retur hanya dapat disimpan oleh pengguna berwenang.')
    from app.services import mode_timbang, ticket_process_policy as policy, retur_lokal
    local=tiket_id is None
    co=None
    from app.services.cakupan_fasilitas import boleh_objek
    if not await boleh_objek(db,pelaku,OutgoingRecord,pengiriman_id):
        raise ValueError('Pengiriman asal tidak tersedia dalam cakupan ini.')
    # The HTTP caller receives stock in this same transaction. Take the
    # native balance lock before the header, matching the receiving worker.
    from app.services.barang_keluar import _kunci_saldo_keluar
    await _kunci_saldo_keluar(db)
    # Same lock order as Shipping/receiver: balance -> identity -> policy.
    if local or os.environ.get(policy.FLAG)=='1':
        co=await policy.authorize(db,pelaku)
    mandiri=await mode_timbang.mandiri(db)
    if local:
        if pengajuan_id:raise ValueError('Koreksi penerimaan lokal dilakukan melalui catatan penerimaan yang sama.')
        key=retur_lokal.intent_key(intent_id)
        payload=retur_lokal.intent_payload(jumlah=jumlah,catatan=catatan,catatan_item=catatan_item,kemasan_item=kemasan_item,karung_item=karung_item,bentuk_item=bentuk_item)
        previous=await retur_lokal.replay(db,co,key,pelaku_id,pengiriman_id,payload)
        if previous is not None:return previous
        if os.environ.get(policy.FLAG)!='1' and not mandiri:raise ValueError('Pencatatan retur lokal baru belum aktif.')
    asal = await kunci_asal(db, pengiriman_id)
    rincian = None
    sebelum = None
    if pengajuan_id:
        rincian = await db.scalar(select(ReturRincian).where(
            ReturRincian.id == pengajuan_id,
            ReturRincian.outgoing_record_id == asal.id).with_for_update())
        if not rincian or rincian.customer_return_id or rincian.status_pemeriksaan == 'dibatalkan':
            raise ValueError('Pengajuan tidak dapat dikoreksi.')
        if not alasan or not alasan.strip() or len(alasan) > 500:
            raise ValueError('Isi alasan koreksi, maksimal 500 karakter.')
        sebelum = cuplikan(rincian)
    # Tiket yang sudah terpasang sebelum integrasi dimatikan tetap boleh dituntaskan.
    if not local and mandiri and (rincian is None or rincian.timbangan_transaksi_id != tiket_id):
        raise ValueError(mode_timbang.PESAN_TAUTAN_RETUR)
    tiket = await kunci_tiket(db, tiket_id, asal.pelanggan_id) if not local else None
    pemakai = await db.scalar(select(ReturRincian).where(
        ReturRincian.timbangan_transaksi_id == tiket_id)) if not local else None
    if pemakai and (not rincian or pemakai.id != rincian.id):
        if rincian or pemakai.outgoing_record_id is not None:
            raise ValueError('Tiket sudah terhubung dengan rincian penerimaan lain.')
        # Rincian lama boleh dihubungkan hanya melalui pilihan asal dan item
        # yang eksplisit. Tidak ada pencocokan otomatis berdasarkan teks/SKU.
        rincian = pemakai
        sebelum = cuplikan(rincian)
        rincian.outgoing_record_id = asal.id
        pengajuan_id = rincian.id
    if rincian and not RETUR_AKTUAL_AKTIF and any(bentuk_stok(m)=='curah' for m in rincian.muatan):
        raise ValueError(PESAN_AKTUAL_NONAKTIF)
    if rincian and any(bentuk_stok(m)=='curah' and
            m['outgoing_item_id'] not in (bentuk_item or {}) for m in rincian.muatan):
        raise ValueError('Formulir lama belum memuat bobot aktual. Buka ulang pengajuan sebelum mengubah rincian.')
    items, terpakai = await sisa_asal(db, asal.id, kecuali=pengajuan_id)
    muatan = await susun_muatan(db, items, terpakai, jumlah, kemasan_item, karung_item,
                              bentuk_item=bentuk_item)
    for m in muatan:
        note = (catatan_item or {}).get(m['outgoing_item_id'], '')
        if len(note) > 200:
            raise ValueError('Catatan barang maksimal 200 karakter.')
        m['catatan_item'] = note.strip()
    if catatan and len(catatan) > 500:
        raise ValueError('Catatan maksimal 500 karakter.')
    if rincian is None:
        await policy.prepare_creation(db,pelaku,mandiri=local and mandiri)
        rincian = ReturRincian(outgoing_record_id=asal.id,
            timbangan_transaksi_id=tiket_id, muatan=muatan, input_by=pelaku_id,
            wajib_manual=False)
        db.add(rincian)
    rincian.muatan = muatan
    rincian.timbangan_transaksi_id = tiket_id
    rincian.catatan = catatan
    await db.flush()
    if local:await retur_lokal.record_intent(db,co,key,rincian,payload)
    await periksa(db, rincian, tiket=tiket, pelaku_id=pelaku_id,
                  aksi='koreksi' if sebelum else 'pengajuan',
                  sebelum=sebelum, alasan=alasan)
    return rincian


async def periksa(db, rincian, *, tiket, pelaku_id=None, aksi='pemeriksaan',
                   sebelum=None, alasan=None):
    """Menyimpan hasil pemeriksaan; penerimaan stok dilakukan tahap berikutnya."""
    sebelum = sebelum or cuplikan(rincian)
    if tiket is None:
        from app.models import User
        from app.services import retur_lokal
        hasil,proof=await retur_lokal.result(db,rincian,rincian.muatan,actor=await db.get(User,pelaku_id or rincian.input_by))
        rincian.status_pemeriksaan=hasil.status
        rincian.hasil_pemeriksaan=dict(status=hasil.status,alasan=hasil.alasan,berat_rincian_kg=str(hasil.berat_rincian_kg),selisih_kg=None,toleransi_kg=None,timbang1_kg=None,timbang2_kg=None,berat_tiket_kg=None,dasar_bobot_lokal=proof)
        if sebelum!=cuplikan(rincian):db.add(ReturPemeriksaanLog(retur_rincian_id=rincian.id,pelaku_id=pelaku_id,waktu=now_local(),aksi=aksi,alasan=alasan,sebelum=sebelum,sesudah=cuplikan(rincian)))
        return hasil
    # Baca ulang master pada setiap pemeriksaan, bukan percaya tara kiriman
    # peramban ataupun salinan pengajuan sebelum master dikoreksi.
    muatan = []
    for m in rincian.muatan:
        tara = None
        if m['jumlah_karung']:
            tara = await db.scalar(select(KemasanTara.tara_per_karung_kg).where(
                KemasanTara.packaging_material_id == m['packaging_material_id'],
                KemasanTara.package_size_id == m['package_size_id']))
        muatan.append(dict(m, tara_toleransi_kg=str(tara) if tara is not None else None))
    rincian.muatan = muatan
    hasil = periksa_bobot([BarisBobot(Decimal(m['berat_kg']), m['jumlah_karung'],
        Decimal(m['tara_toleransi_kg']) if m['tara_toleransi_kg'] is not None else None)
        for m in muatan], tiket_selesai=tiket['status_tiket'] == 'SELESAI',
        berat_tiket_kg=tiket['berat_barang_kg'],
        pernah_selisih_besar=rincian.wajib_manual)
    rincian.wajib_manual = hasil.wajib_manual
    rincian.status_pemeriksaan = hasil.status
    rincian.hasil_pemeriksaan = dict(status=hasil.status, alasan=hasil.alasan,
        berat_rincian_kg=str(hasil.berat_rincian_kg),
        selisih_kg=str(hasil.selisih_kg) if hasil.selisih_kg is not None else None,
        toleransi_kg=str(hasil.toleransi_kg) if hasil.toleransi_kg is not None else None,
        timbang1_kg=str(tiket['timbang1_kg']), timbang2_kg=str(tiket['timbang2_kg']),
        berat_tiket_kg=str(tiket['berat_barang_kg']), koreksi_timbang=tiket.get('koreksi_timbang'))
    sesudah = cuplikan(rincian)
    if sebelum != sesudah:
        db.add(ReturPemeriksaanLog(retur_rincian_id=rincian.id,
            pelaku_id=pelaku_id, waktu=now_local(), aksi=aksi, alasan=alasan,
            sebelum=sebelum, sesudah=sesudah))
    return hasil
