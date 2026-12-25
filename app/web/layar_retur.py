"""Penerimaan barang retur: tiket timbang → rincian → stok Gudang 2."""
from __future__ import annotations

from app.web.portal.scope import is_customer_read

from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select, text

from app.database import SessionLocal, now_local
from app.models import (Brand, CustomerReturn, CustomerReturnItem, FinishedGoodsStock,
                        PackageSize, PackagingMaterial, ProductSku, RiceQualityStandard)
from app.penggilingan.inventory.models import ReturRincian
from app.services import retur as layanan_retur
from app.web.security import butuh_akun
from app.web.tampilan import redirect, render_laci

router = APIRouter(tags=["webapp"])


def _pesan_url(jalur: str, nama: str, isi: str) -> str:
    return f"{jalur}{'&' if '?' in jalur else '?'}{nama}={quote(isi, safe='')}"


def _boleh(akun) -> bool:
    from app.peran import can_see_financials
    return can_see_financials(akun.user)


async def _siapkan(db, sebelum: int | None = None, *, scope=None):
    """Data layar: tiket retur belum dicatat, SKU valid, dan penerimaan terakhir."""
    from app.services import mode_timbang
    standalone=await mode_timbang.mandiri(db)
    tickets = (await db.execute(text("""
        SELECT t.id, t.kode, t.tanggal, t.pelanggan_id,
               COALESCE(p.nama_pelanggan, t.pihak_nama, 'Pelanggan tidak tercatat') AS pelanggan,
               t.nomor_polisi, t.nama_sopir, t.timbang1_kg, t.timbang2_kg,
               t.berat_barang_kg, t.jumlah_karung, t.status_tiket
        FROM timbangan_transaksi t
        LEFT JOIN pelanggan p ON p.id = t.pelanggan_id
        LEFT JOIN customer_returns r ON r.timbangan_transaksi_id = t.id
        WHERE (CAST(:pid AS INTEGER) IS NULL OR t.pelanggan_id=:pid)
          AND t.arah = 'RETUR_MASUK' AND t.status_tiket IN ('TERBUKA', 'SELESAI')
          AND t.status_transaksi = 'AKTIF' AND r.id IS NULL
        ORDER BY t.tanggal DESC, t.id DESC LIMIT 60
    """), {"pid":scope.reader.pelanggan_id if scope else None})).mappings().all() if not standalone else []

    tickets = [dict(t) for t in tickets]
    rincian = (await db.scalars(select(ReturRincian).where(
        ReturRincian.timbangan_transaksi_id.in_([t['id'] for t in tickets])))).all()
    per_tiket = {r.timbangan_transaksi_id: r.muatan for r in rincian}
    for t in tickets:
        t['rincian'] = per_tiket.get(t['id'], [])
    katalog = await layanan_retur.katalog(db)
    mutu = (await db.scalars(select(RiceQualityStandard).where(
        RiceQualityStandard.aktif.is_(True)).order_by(RiceQualityStandard.urutan))).all()
    recent = (await db.execute(text("""
        SELECT r.id, r.kode, r.kode_tiket, r.nama_pelanggan, r.nomor_polisi,
               r.berat_tiket_kg, r.berat_rincian_kg,
               (r.berat_tiket_kg - r.berat_rincian_kg) AS selisih_kg, r.waktu,
               COUNT(i.id) AS jumlah_jenis
        FROM customer_returns r LEFT JOIN customer_return_items i
          ON i.customer_return_id = r.id
        WHERE (CAST(:retids AS INTEGER[]) IS NULL OR r.id=ANY(CAST(:retids AS INTEGER[])))
          AND (CAST(:sebelum AS INTEGER) IS NULL OR r.id < :sebelum)
        GROUP BY r.id ORDER BY r.id DESC LIMIT 51
    """), {"sebelum": sebelum,"retids":list(scope.ids(CustomerReturn)) if scope else None})).mappings().all()
    from app.services.koreksi_retur_pelanggan import JENIS
    from app.models import Peristiwa
    changes=(await db.scalars(select(Peristiwa).where(Peristiwa.jenis==JENIS,
        Peristiwa.muatan['ident'].as_integer().in_([r['id'] for r in recent])).order_by(Peristiwa.id))).all() if recent else []
    latest={e.muatan['ident']:e.muatan['aksi'] for e in changes}
    recent=[dict(r,dibatalkan=latest.get(r['id'])=='batal') for r in recent]
    return tickets, katalog, mutu, recent


@router.get("/retur")
async def halaman_retur(request: Request, akun=Depends(butuh_akun),
                         sebelum: int | None = None, sebelum_pengajuan: int | None = None):
    if not is_customer_read(request) and not _boleh(akun):
        raise HTTPException(403, "Penerimaan retur hanya tersedia untuk Admin.")
    async with SessionLocal() as db:
        scope=request.state.portal_scope if is_customer_read(request) else None
        tickets, katalog, mutu, recent = await _siapkan(db, sebelum, scope=scope)
        pengajuan = (await db.execute(text('''
            SELECT r.id,r.status_pemeriksaan,r.customer_return_id,r.hasil_pemeriksaan,
                   o.kode AS kode_pengiriman,o.id AS pengiriman_id,o.nama_pembeli,t.kode AS kode_tiket
            FROM retur_rincian r JOIN outgoing_records o ON o.id=r.outgoing_record_id
            LEFT JOIN timbangan_transaksi t ON t.id=r.timbangan_transaksi_id
            WHERE (CAST(:outids AS INTEGER[]) IS NULL OR o.id=ANY(CAST(:outids AS INTEGER[])))
              AND r.customer_return_id IS NULL
              AND (CAST(:sebelum AS INTEGER) IS NULL OR r.id<:sebelum)
            ORDER BY r.id DESC LIMIT 51
        '''), {'sebelum': sebelum_pengajuan,'outids':list(scope.resources['outgoing_records']) if scope else None})).mappings().all()
        lama = (await db.execute(text('''SELECT r.id,t.kode AS kode_tiket
            FROM retur_rincian r LEFT JOIN timbangan_transaksi t ON t.id=r.timbangan_transaksi_id
            WHERE (CAST(:pid AS INTEGER) IS NULL OR t.pelanggan_id=:pid)
              AND r.outgoing_record_id IS NULL AND NOT EXISTS
              (SELECT 1 FROM customer_returns c WHERE c.timbangan_transaksi_id=r.timbangan_transaksi_id)
            ORDER BY r.id DESC'''),{'pid':scope.reader.pelanggan_id if scope else None})).mappings().all()
    return await render_laci(request, "retur_daftar.html", layar="barang_keluar",
                              pengajuan=pengajuan[:50], lama=lama,
                              pengajuan_berikut=pengajuan[49]['id'] if len(pengajuan)>50 else None,
                              tickets=tickets, katalog=katalog, mutu=mutu,
                              recent=recent[:50],
                              sebelum_berikut=recent[49]["id"] if len(recent) > 50 else None,
                              pesan=request.query_params.get("pesan"),
                              gagal=request.query_params.get("gagal"),
                              tiket_terpilih=request.query_params.get("tiket", ""))


@router.get("/retur/{retur_id}")
async def detail_retur(retur_id: int, request: Request, akun=Depends(butuh_akun)):
    if not is_customer_read(request) and not _boleh(akun):
        raise HTTPException(403, "Penerimaan retur hanya tersedia untuk Admin.")
    from app.models import User, Warehouse

    async with SessionLocal() as db:
        retur = await db.get(CustomerReturn, retur_id)
        if retur is None:
            raise HTTPException(404, "Penerimaan retur tidak ditemukan.")
        penerima = await db.get(User, retur.input_by)
        gudang = await db.get(Warehouse, retur.warehouse_id) if retur.warehouse_id else None
        items = (await db.execute(text("""
            SELECT i.*, COALESCE(s.kategori,o.item_type,'Barang lama') AS kategori, m.nama AS kemasan, z.ukuran_kg,
                   b.nama AS merek, q.kode AS mutu, o.item_type AS tipe_asal, w.nama_gudang AS gudang_item,
                   f.curah_kemas_ulang AS curah_tercatat
            FROM customer_return_items i
            LEFT JOIN outgoing_items o ON o.id=i.outgoing_item_id
            LEFT JOIN product_skus s ON s.id=i.product_sku_id
            LEFT JOIN packaging_materials m ON m.id=s.packaging_material_id
            LEFT JOIN package_sizes z ON z.id=s.package_size_id
            LEFT JOIN brands b ON b.id=s.brand_id
            LEFT JOIN rice_quality_standards q ON q.id=i.rice_quality_standard_id
            LEFT JOIN finished_goods_stock f ON f.id=i.finished_goods_stock_id
            LEFT JOIN warehouses w ON w.id=f.warehouse_id
            WHERE i.customer_return_id=:id ORDER BY i.id
        """), {"id": retur.id})).mappings().all()
        tiket = (await db.execute(text("""
            SELECT kode,arah,status_tiket,status_transaksi,nomor_polisi,nama_sopir,
                   timbang1_kg,timbang2_kg,timbang1_waktu,timbang2_waktu,
                   netto_timbangan_kg,berat_barang_kg
            FROM timbangan_transaksi WHERE id=:id
        """), {"id": retur.timbangan_transaksi_id})).mappings().first() if retur.timbangan_transaksi_id is not None else None
        # Nama saat barang diterima tetap dipakai jika master produk berganti.
        rincian = await db.scalar(select(ReturRincian).where(ReturRincian.customer_return_id==retur.id))
        if rincian is None and retur.timbangan_transaksi_id is not None:
            # Historical ticket-only relation remains valid; NULL is never an identity.
            rincian = await db.scalar(select(ReturRincian).where(ReturRincian.customer_return_id.is_(None),
                ReturRincian.timbangan_transaksi_id==retur.timbangan_transaksi_id))
        nama_snapshot = {(m.get("sku_id"), m.get("quality_id")): m.get("nama")
                         for m in ((rincian.muatan or []) if rincian else [])}
        karung_fisik={m.get('outgoing_item_id'):m.get('jumlah_karung') for m in
            ((rincian.muatan or []) if rincian else [])
            if m.get('format_retur')==2 and m.get('bentuk_stok')=='curah'}
        items = [dict(i, nama=nama_snapshot.get((i["product_sku_id"],
                                               i["rice_quality_standard_id"])),
                      karung_fisik=karung_fisik.get(i['outgoing_item_id'])) for i in items]
        from app.services.jasa import nama_pemilik_banyak
        pemilik = await nama_pemilik_banyak(db, {i['jasa_id'] for i in items if i['jasa_id']})
        from app.services.barang_keluar import GUDANG_ITEM
        from app.models import Warehouse
        lokasi=dict((await db.execute(select(Warehouse.kode_fungsi,Warehouse.nama_gudang))).all())
        items = [dict(i, pemilik=pemilik.get(i['jasa_id'], 'Milik pabrik'),
            gudang_item=i['gudang_item'] or lokasi.get(GUDANG_ITEM.get(i['tipe_asal']),gudang.nama_gudang if gudang else 'Gudang tidak tercatat')) for i in items]
        from app.services import koreksi_persediaan_dasar as dasar, koreksi_retur_pelanggan as koreksi
        perubahan=await dasar.terakhir(db,koreksi.JENIS,retur.id)
    return await render_laci(request, "retur_detail.html", layar="barang_keluar",
                             retur=retur, items=items, tiket=tiket,
                             retur_dibatalkan=bool(perubahan and perubahan.muatan['aksi']=='batal'),
                             boleh_koreksi=bool(not is_customer_read(request) and _boleh(akun) and rincian and rincian.outgoing_record_id),
                             pengajuan_id=rincian.id if rincian else None,
                             penerima=penerima.nama if penerima else "—",
                             pengiriman_asal=rincian.outgoing_record_id if rincian else None,
                             gudang=gudang.nama_gudang if gudang else ('Sesuai gudang asal per item' if rincian and rincian.outgoing_record_id else 'Gudang tidak tercatat'))


@router.post("/retur/terima")
async def terima_retur(request: Request, akun=Depends(butuh_akun)):
    if not _boleh(akun):
        raise HTTPException(403, "Penerimaan retur hanya tersedia untuk Admin.")
    form = await request.form()
    try:
        ticket_id = int(form.get("timbangan_transaksi_id", ""))
        sku_ids = form.getlist("sku_id")  # Halaman lama tetap diterima.
        jenis = form.getlist('jenis_barang')
        kemasan = form.getlist('kemasan')
        brands = form.getlist('brand_id')
        baru = bool(jenis)
        if baru:
            if not len(jenis) == len(kemasan) == len(brands):
                raise ValueError('Pilihan jenis, kemasan, dan merek belum lengkap.')
            sku_ids = list(zip(jenis, kemasan, brands))
        quality_ids = form.getlist("quality_id")
        bag_counts = form.getlist("jumlah_karung")
        notes = form.getlist("catatan_item")
        aksi = form.get("aksi", "terima")
        if aksi not in ("rincian", "terima"):
            raise ValueError("Aksi retur tidak dikenal.")
        if not (len(sku_ids) == len(quality_ids) == len(bag_counts) == len(notes)):
            raise ValueError("Rincian barang tidak lengkap. Muat ulang halaman dan isi kembali.")
        rows = []
        for idx, sku_raw in enumerate(sku_ids):
            if not sku_raw:
                continue
            sku_id = sku_raw if baru else int(sku_raw)
            count = int(bag_counts[idx] or 0)
            weight = Decimal('0')  # Dihitung dari ukuran SKU di server setelah validasi pilihan.
            tara = Decimal('0')  # Retur tidak dipotong tara, termasuk kiriman halaman lama.
            quality_id = int(quality_ids[idx]) if quality_ids[idx] else None
            if count < 1:
                raise ValueError("Setiap baris harus memiliki jumlah karung lebih dari nol.")
            rows.append((sku_id, quality_id, count, weight, (notes[idx] or "").strip() or None, tara))
        if not rows:
            raise ValueError("Tambahkan minimal satu jenis barang retur.")
        reason = (form.get("alasan_selisih") or "").strip() or None
        note = (form.get("catatan") or "").strip() or None
        if note and len(note) > 500:
            raise ValueError("Catatan maksimal 500 karakter.")
    except (ValueError, InvalidOperation) as exc:
        return redirect(_pesan_url("/retur", "gagal", str(exc)))

    from app.services import mode_timbang
    async with SessionLocal() as db:
        try:
            if await mode_timbang.mandiri(db):
                raise ValueError(mode_timbang.PESAN_TAUTAN_RETUR)
            from app.services import klaim_tiket
            await klaim_tiket.ikat(db, ticket_id, 'retur_pelanggan')
            ticket = (await db.execute(text("""
                SELECT t.id, t.kode, t.pelanggan_id,
                       COALESCE(p.nama_pelanggan, t.pihak_nama) AS pelanggan,
                       t.nomor_polisi, t.timbang1_kg, t.timbang2_kg,
                       t.berat_barang_kg, t.status_tiket, t.jumlah_karung, t.total_tara_kg
                FROM timbangan_transaksi t LEFT JOIN pelanggan p ON p.id=t.pelanggan_id
                WHERE t.id=:id AND t.arah='RETUR_MASUK'
                  AND t.status_tiket IN ('TERBUKA', 'SELESAI') AND t.status_transaksi='AKTIF'
                FOR UPDATE OF t
            """), {"id": ticket_id})).mappings().first()
            if not ticket:
                raise ValueError("Tiket retur tidak ditemukan atau belum selesai ditimbang.")
            already = await db.scalar(select(CustomerReturn.id).where(
                CustomerReturn.timbangan_transaksi_id == ticket_id))
            if already:
                raise ValueError("Tiket ini sudah dicatat sebagai barang retur.")

            if baru:
                rows = [(await layanan_retur.pilih_sku(db, *spec), quality, count, weight, note, tara)
                        for spec, quality, count, weight, note, tara in rows]
            muatan = await layanan_retur.siapkan_muatan(db, rows)
            # Nilai kiriman peramban tidak menjadi otoritas berat nominal.
            # Stok, snapshot rincian, dan pembanding memakai hasil yang sama.
            rows = [(m['sku_id'], m['quality_id'], m['jumlah_karung'],
                     Decimal(m['berat_kg']), m['catatan_item'] or None, Decimal('0')) for m in muatan]
            total = sum((row[3] for row in rows), Decimal('0'))
            rincian = await db.scalar(select(ReturRincian).where(
                ReturRincian.timbangan_transaksi_id == ticket_id))
            if rincian and rincian.outgoing_record_id:
                raise ValueError('Rincian ini sudah terhubung dengan pengiriman. Gunakan detail pengajuan retur untuk koreksi.')
            if aksi == 'rincian':
                if ticket['status_tiket'] != 'TERBUKA':
                    raise ValueError('Timbang sudah selesai. Rincian kemasan tidak dapat diubah lagi.')
                if rincian is None:
                    rincian = ReturRincian(timbangan_transaksi_id=ticket_id,
                                           input_by=akun.user.id, muatan=muatan)
                    db.add(rincian)
                else:
                    rincian.muatan = muatan
                    rincian.input_by = akun.user.id
                await db.commit()
                return redirect(_pesan_url(f'/retur?tiket={ticket_id}', 'pesan',
                    'Rincian tersimpan. Lanjutkan timbang truk kosong, lalu verifikasi penerimaan stok.'))
            if ticket['status_tiket'] != 'SELESAI':
                raise ValueError('Selesaikan timbang truk kosong di Pos Timbang terlebih dahulu.')
            raise ValueError('Pengajuan retur baru harus dimulai dari detail riwayat pengiriman agar item asal dan kepemilikannya tervalidasi.')
        except ValueError as exc:
            await db.rollback()
            return redirect(_pesan_url("/retur", "gagal", str(exc)))
        except Exception:
            await db.rollback()
            raise
