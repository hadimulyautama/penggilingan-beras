"""Beras, broken, dan hasil samping yang masuk sebagai barang jadi.

Dua pintu, satu penulis stok: tiket TeraFlow (`source_type='timbangan'`) dan
pencatatan manual (`source_type='manual'`, `source_id` = peristiwanya).
Bentuk barisnya sengaja sama, sebab seluruh pembaca stok, pengiriman, dan silo
memperlakukan keduanya sebagai barang yang sama; yang berbeda cuma asalnya.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ActivityLog, FinishedGoodsStock, Peristiwa, User
from app.penggilingan.inventory.models import ByproductStock
from app.services import peristiwa as buku
from app.services.activity_log import log_activity

PRODUK_MANUAL = "produk_masuk_manual"
PRODUK_MANUAL_BATAL = "produk_masuk_manual_dibatalkan"
#: Tag jejaknya. BEDA dari `produk_timbang_masuk`, yang dibaca sebagai bukti
#: bahwa sebuah TIKET sudah diterima.
AKSI_MANUAL = "produk_manual_masuk"


async def tambah_stok(db: AsyncSession, *, user: User, warehouse_id: int, jenis: str,
                      berat_kg: float, waktu, source_type: str, source_id: int,
                      spesifikasi: str | None = None, jasa_id: int | None = None):
    """Satu baris stok. `jenis`: 'beras' atau kode hasil samping. Tidak commit.

    Mengembalikan (baris, nama barang untuk jejak & kalimat)."""
    if jenis == "beras":
        from app.penggilingan.inventory.packaging import find_or_create_sku
        from app.services.spesifikasi_beras import standar_penerimaan

        standar = await standar_penerimaan(db, spesifikasi)
        sku = await find_or_create_sku(db, kategori="beras_putih", material_kode="putih", ukuran=50)
        baris = FinishedGoodsStock(
            product_sku_id=sku.id, rice_quality_standard_id=standar.id,
            source_type=source_type, source_id=source_id,
            jumlah_karung=max(1, int((berat_kg + 49.999) // 50)),
            berat_total_kg=berat_kg, warehouse_id=warehouse_id, waktu=waktu,
            input_by=user.id, jasa_id=jasa_id, kemasan_mengurangi_stok=False)
        nama = f"{standar.nama} · karung putih polos tanpa merek 50 kg"
    else:
        from app.services.jenis_hasil_samping import daftar, pastikan_identitas_penerimaan

        if jenis == "broken":
            await pastikan_identitas_penerimaan(db, "broken", user=user)
            nama = "Broken · karung putih polos tanpa merek 50 kg"
        else:
            nama = next((r["nama"] for r in await daftar(db, termasuk_nonaktif=True)
                         if r["kode"] == jenis), None)
            if nama is None:
                raise ValueError("Jenis barang masuk tidak dikenal.")
        baris = ByproductStock(
            warehouse_id=warehouse_id, jenis_produk=jenis, source_type=source_type,
            source_id=source_id, berat_kg=berat_kg, tanggal=waktu.date(), waktu=waktu,
            input_by=user.id, jasa_id=jasa_id)
    db.add(baris)
    await db.flush()
    return baris, nama


async def _nama_barang(db: AsyncSession, jenis: str, spesifikasi: str | None) -> str:
    if jenis == "beras":
        from app.services.spesifikasi_beras import standar_penerimaan
        return (await standar_penerimaan(db, spesifikasi)).nama
    from app.services.jenis_hasil_samping import daftar
    return next((r["nama"] for r in await daftar(db, termasuk_nonaktif=True)
                 if r["kode"] == jenis), jenis.title())


async def _id_jejak(db: AsyncSession, peristiwa_id: int) -> int:
    return await db.scalar(select(ActivityLog.id).where(
        ActivityLog.aksi == AKSI_MANUAL, ActivityLog.old_value == str(peristiwa_id)))


async def catat_manual(db: AsyncSession, *, user: User, warehouse_id: int, jenis: str,
                       spesifikasi: str | None, berat_kg: float, nama_supplier: str | None,
                       no_polisi: str | None, kunci_kiriman: str,
                       titipan: dict | None = None) -> tuple[dict, str, int]:
    """Terima barang jadi TANPA tiket. Commit di sini.

    Milik pabrik, kecuali `titipan` diisi (lihat `purchase.create_purchase_batch`).

    Tabel stoknya tak punya kolom pemasok maupun plat, jadi keduanya disimpan
    di peristiwa. Kunci yang sama mengembalikan catatan pertama.

    Mengembalikan (muatan peristiwa, nama barang, id jejak untuk Batalkan)."""
    from app.database import input_time
    from app.penggilingan.gudang1.services.purchase import (
        find_or_create_supplier, pesanan_jasa_manual)
    from app.services.armada import armada_dari_nomor_polisi

    await buku.antre_kiriman(db, kunci_kiriman)
    lama = await db.scalar(select(Peristiwa).where(Peristiwa.kunci_kiriman == kunci_kiriman))
    if lama is not None:
        if lama.jenis != PRODUK_MANUAL or await db.scalar(
                select(Peristiwa.id).where(Peristiwa.membatalkan_id == lama.id)):
            raise ValueError("Penerimaan ini sudah pernah dicatat lalu dibatalkan. "
                             "Buka formulir baru untuk mencatat lagi.")
        return lama.muatan, lama.muatan["nama_barang"], await _id_jejak(db, lama.id)

    now = input_time(None)
    armada = await armada_dari_nomor_polisi(db, no_polisi)
    supplier = jasa_ini = pelanggan = None
    jasa_baru = False
    if titipan is None:
        supplier, _ = await find_or_create_supplier(db, nama_supplier)
        sebut = supplier.nama_supplier
    else:
        jasa_ini, jasa_baru, pelanggan = await pesanan_jasa_manual(db, user=user, **titipan)
        sebut = f"JASA {jasa_ini.kode} {pelanggan}"
    muatan = {"warehouse_id": warehouse_id, "jenis": jenis, "spesifikasi": spesifikasi,
              "berat_kg": round(float(berat_kg), 2),
              "supplier_id": supplier.id if supplier else None,
              "nama_supplier": supplier.nama_supplier if supplier else None,
              "jasa_id": jasa_ini.id if jasa_ini else None,
              "jasa_kode": jasa_ini.kode if jasa_ini else None,
              "pelanggan_id": jasa_ini.pelanggan_id if jasa_ini else None,
              "nama_pelanggan": pelanggan,
              "no_polisi": armada.nomor_polisi if armada else no_polisi, "waktu": now}
    # Nama saat dicatat ikut disimpan: master bisa berganti nama kemudian.
    muatan["nama_barang"] = await _nama_barang(db, jenis, spesifikasi)
    e = await buku.catat(db, jenis=PRODUK_MANUAL, pelaku_id=user.id, waktu=now,
                         kunci_kiriman=kunci_kiriman, muatan=muatan)
    baris, nama = await tambah_stok(
        db, user=user, warehouse_id=warehouse_id, jenis=jenis, spesifikasi=spesifikasi,
        berat_kg=muatan["berat_kg"], waktu=now, source_type="manual", source_id=e.id,
        jasa_id=jasa_ini.id if jasa_ini else None)
    if jasa_baru:
        jasa_ini.peristiwa_id = e.id
    await log_activity(
        db, table_name=baris.__tablename__, record_id=baris.id, action="INSERT",
        changed_by=user.id, aksi=AKSI_MANUAL, field_name="peristiwa_id", old_value=str(e.id),
        new_value=f"{sebut} · {muatan['berat_kg']:.2f} kg · {nama}")
    await db.flush()
    log_id = await _id_jejak(db, e.id)
    await db.commit()
    return e.muatan, muatan["nama_barang"], log_id


def syarat_titipan(jasa_ids):
    """Syarat SQL: penerimaan manual barang jadi yang masih berlaku milik
    pesanan `jasa_ids` (daftar atau subkueri)."""
    from sqlalchemy.orm import aliased

    lawan = aliased(Peristiwa)
    return (Peristiwa.jenis == PRODUK_MANUAL,
            Peristiwa.muatan["jasa_id"].as_integer().in_(jasa_ids),
            ~select(lawan.id).where(lawan.membatalkan_id == Peristiwa.id).exists())


async def peristiwa_titipan(db: AsyncSession, jasa_ids) -> list[Peristiwa]:
    return list((await db.scalars(select(Peristiwa).where(
        *syarat_titipan(jasa_ids)).order_by(Peristiwa.id))).all())


async def batalkan_manual(db: AsyncSession, *, tabel: str, baris_id: int,
                          pelaku_id: int | None) -> str:
    """Cabut penerimaan manual selama barangnya masih utuh. Tidak commit.

    Beratnya diketik tangan, jadi salah ketik harus punya jalan kembali. Yang
    ditolak: stok yang sudah tersentuh, dipesan, atau berpindah. Menghapusnya
    akan membuat saldo barang lain ikut kurang."""
    from app.models import Jasa, PermintaanTransferBarang
    from app.services.barang_keluar import _kunci_saldo_keluar
    from app.services.jasa import batalkan_bila_kosong
    from app.services.transfer_barang_sumber import D, bebas

    await _kunci_saldo_keluar(db)
    model, bentuk = ((FinishedGoodsStock, "barang") if tabel == "finished_goods_stock"
                     else (ByproductStock, "curah"))
    baris = await db.get(model, baris_id, with_for_update=True, populate_existing=True)
    e = await db.get(Peristiwa, baris.source_id) if baris and baris.source_type == "manual" else None
    if e is None or e.jenis != PRODUK_MANUAL:
        raise ValueError("Catatan penerimaan manual ini sudah tidak utuh.")
    from app.services.retur_supplier_reservasi import pastikan_boleh_batal_sumber
    await pastikan_boleh_batal_sumber(db, f"{'beras' if bentuk == 'barang' else 'broken'}:{baris.id}")
    berat = D(baris.berat_total_kg if bentuk == "barang" else baris.berat_kg)
    penuh = D(baris.jumlah_karung) if bentuk == "barang" else berat
    pindah = await db.scalar(select(PermintaanTransferBarang.id).where(
        PermintaanTransferBarang.sumber_jenis == bentuk,
        PermintaanTransferBarang.sumber_id == str(baris.id)).limit(1))
    # Pemiliknya dibandingkan lewat PELANGGAN: pesanan sepelanggan bisa
    # bergabung sendiri, dan itu bukan perpindahan barang.
    pemilik = await db.get(Jasa, baris.jasa_id) if baris.jasa_id is not None else None
    if ((pemilik.pelanggan_id if pemilik else None) != e.muatan.get("pelanggan_id") or pindah or berat != D(e.muatan["berat_kg"])
            or await bebas(db, baris, bentuk) < penuh):
        raise ValueError("Stok dari penerimaan ini sudah dipakai, dipesan, atau dipindahkan — "
                         "tidak bisa dibatalkan.")
    await buku.batalkan(db, jenis_lawan=PRODUK_MANUAL_BATAL, peristiwa_id=e.id,
                        pelaku_id=pelaku_id, muatan={"alasan": "Dibatalkan dari jejak input"})
    try:
        async with db.begin_nested():
            await db.delete(baris)
    except IntegrityError:
        # Masih dirujuk catatan lain (mis. kemas ulang yang sudah dikoreksi).
        raise ValueError("Stok dari penerimaan ini dirujuk catatan lain — "
                         "tidak bisa dibatalkan.") from None
    ekor = await batalkan_bila_kosong(db, pemilik.id) if pemilik else ""
    return (f"✓ Dibatalkan: penerimaan manual {float(berat):g} kg "
            f"dari {e.muatan.get('nama_supplier') or e.muatan.get('nama_pelanggan')}.{ekor}")
