"""Tiga layar "Riwayat Proses" Gudang 1 — Penggilingan, Pengeringan, Transfer.

Sub-menu "Riwayat Proses" (`app/web/nav.py`, kunci `riwayat_sosoh` — ia
sekaligus pintu induk dropdown ini dan pintu "Penyosohan" sendiri, lihat
catatan di sana). Ketiganya di sini satu berkas, pola sama `layar_produk.py`
menampung `/stok-produk` *dan* `/stok-produk-jasa`: tiga layar yang berdiri
sendiri tetapi berbagi gerbang (`_is_g1_operator`) dan bentuk kursor
(`?sebelum=<id>`, pola sama `layar_sosoh.py`).
"""
from __future__ import annotations
from app.web.pdf_dokumen import buat_pdf_terkini
from app.web.qc_warna import NilaiQC, paragraf, warnai_tabel

from app.web.portal.scope import is_customer_read

from datetime import datetime, timedelta
from html import escape
from io import BytesIO
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, RedirectResponse
from sqlalchemy import select, func

from app.database import SessionLocal
from app.web.security import butuh_akun
from app.web.tampilan import render_laci
from app.models import (MillingProcess, MillingQcLog, PkPurchaseBatch,
                        MillingProcessSource, DryingLotBatch,
                        PkPurchaseVerification, PurchaseBatch, PurchaseBatchQc,
                        PurchaseBatchQcSample, Supplier, DryingLot,
                        DryingMoistureLog, Dryer, DryingCoolingLog,
                        SiloStorage, Silo, MillingProgressLog,
                        MillingProcessVerification)
from app.config import settings
from app.services.mutu_pk import rincian_kualitatif, penilaian_dari_log

from app.web.pdf_proses import angka, persen as persen_pdf, teks_angka, laju_kadar_air, jeda_laporan, bagian_jeda, bagian_silo, durasi as durasi_teks

async def _izin_lokasi(user,model,id):
    from app.services.cakupan_fasilitas import boleh_objek
    async with SessionLocal() as db:
        if not await boleh_objek(db,user,model,id):
            raise HTTPException(403,'Catatan tidak tersedia dalam gudang kerja Anda.')

router = APIRouter()

#: Sekali muat — sama `layar_sosoh.SEKALI`, alasan yang sama: cukup besar
#: untuk sebulan pekerjaan, cukup kecil untuk dibuka di gudang lewat 4G.
SEKALI = 30


def _sebelum_id(request: Request) -> int | None:
    """`?sebelum=` → id kursor, atau None. Ngawur diperlakukan "dari awal",
    bukan galat — alamat ini sering diketik/ditempel, dan 422 di sini tak
    memberi jalan keluar kepada yang membacanya. Sama persis `layar_sosoh`.
    """
    sebelum = request.query_params.get("sebelum")
    try:
        return int(sebelum) if sebelum else None
    except ValueError:
        return None


def _query_giling(request: Request, **params) -> str:
    """Kursor baca saja mengikuti detail; bukan alamat kembali dari pengguna."""
    sebelum = _sebelum_id(request)
    if sebelum:
        params['sebelum'] = sebelum
    return '?' + urlencode(params) if params else ''


@router.get("/riwayat-giling")
async def halaman_riwayat_giling(request: Request, akun=Depends(butuh_akun)):
    """Kartu giling selesai, terbaru lebih dulu, berikut PK yang jadi."""
    from app.web.api import _is_jenis_operator

    # ⚠ DIJAGA DI RUTENYA, bukan cuma di daftar pintu — alamatnya tetap bisa
    # diketik, sama alasan yang menjaga `/riwayat-sosoh`.
    if not await _is_jenis_operator(akun.user,"penggilingan"):
        raise HTTPException(
            403, "Riwayat Penggilingan milik Admin ke atas dan operator Gudang 1.")

    from app.web.riwayat_bertahap import memakai, kerangka
    if memakai(request, 'riwayat-giling'):
        return await kerangka(request, akun, 'riwayat-giling')

    from app.penggilingan.gudang1.services.milling import riwayat_giling

    sebelum_id = _sebelum_id(request)
    async with SessionLocal() as db:
        kartu, lagi = await riwayat_giling(db, batas=SEKALI, sebelum=sebelum_id, user=None if is_customer_read(request) else akun.user)
    return await render_laci(
        request, "riwayat_giling.html",
        kartu=kartu, lagi=lagi, SEKALI=SEKALI,
        sesudah=(kartu[-1].id if kartu and lagi else None),
        dari_awal=bool(sebelum_id),
        kursor_asal=sebelum_id,
    )


@router.get("/riwayat-giling/{process_id}")
async def detail_riwayat_giling(process_id: int, request: Request,
                               akun=Depends(butuh_akun)):
    if not is_customer_read(request):
        await _izin_lokasi(akun.user,MillingProcess,process_id)
    from app.web.api import _is_jenis_operator
    if not is_customer_read(request) and not await _is_jenis_operator(akun.user,"penggilingan"):
        raise HTTPException(403, "Riwayat Penggilingan milik Admin ke atas dan operator Gudang 1.")
    from app.penggilingan.gudang1.services.milling import (
        alasan_koreksi_hasil_giling, riwayat_giling,
    )
    async with SessionLocal() as db:
        kartu, _ = await riwayat_giling(db, batas=1, process_id=process_id, user=None if is_customer_read(request) else akun.user)
    if not kartu:
        raise HTTPException(404, "Riwayat penggilingan tidak ditemukan.")
    async with SessionLocal() as db:
        penghalang = (await alasan_koreksi_hasil_giling(db, process_id)
                      if akun.is_admin else None)
    from app.services.riwayat_jeda import riwayat_jeda
    from app.web import riwayat_jeda_rust
    async with SessionLocal() as db:
        if not is_customer_read(request) and riwayat_jeda_rust.aktif():
            jeda_riwayat = await riwayat_jeda_rust.baca(request, akun, process_id)
        else:
            jeda_riwayat = await riwayat_jeda(db, jenis="giling", id_=process_id, params=request.query_params)
        from app.services.qc_gabah_asal import dari_giling
        qc_gabah_asal = await dari_giling(db, await db.get(MillingProcess, process_id))
    from app.services.penghalang_koreksi import daftar
    async with SessionLocal() as db:
        catatan_penghalang = await daftar(db, "giling", process_id) if akun.is_admin and penghalang else []
    response = await render_laci(
        request, "riwayat_giling_detail.html", jenis="giling", k=kartu[0], qc_gabah_asal=qc_gabah_asal,
        catatan_penghalang=catatan_penghalang,
        kembali="/riwayat-giling" + _query_giling(request) + f"#giling-{process_id}",
        aksi_koreksi=f"/riwayat-giling/{process_id}/koreksi" + _query_giling(request),
        breadcrumb_detail=kartu[0].kode,
        layar="riwayat_giling", boleh_koreksi=akun.is_admin,
        hasil_awal=kartu[0].hasil_kg, penghalang_koreksi=penghalang,
        hasil_koreksi=request.query_params.get("koreksi") == "berhasil",
        gagal_koreksi=getattr(request.state, "koreksi_gagal", None) or request.query_params.get("koreksi_gagal"),
        isian_koreksi=getattr(request.state, "koreksi_form", {}),
        jeda_riwayat=jeda_riwayat,
    )

    return riwayat_jeda_rust.tandai(response, request)


@router.post("/riwayat-giling/{process_id}/koreksi")
async def koreksi_riwayat_giling(process_id: int, request: Request,
                                 akun=Depends(butuh_akun)):
    if True:
        await _izin_lokasi(akun.user,MillingProcess,process_id)
    if not akun.is_admin:
        raise HTTPException(403, "Koreksi hasil penggilingan hanya untuk Admin ke atas.")
    from app.penggilingan.gudang1.services.milling import MillingError, koreksi_hasil_giling
    form = await request.form()
    if form.get("wajib_periksa") and form.get("periksa_ulang") != "ya":
        return await _gagal_koreksi(request, akun, detail_riwayat_giling, process_id, form, "Periksa nilai terbaru dan centang pemeriksaan ulang terlebih dahulu.")
    try:
        hasil = float(str(form.get("hasil_pk", "")).strip().replace(",", "."))
        dasar = float(str(form.get("dasar_pk", "")).strip().replace(",", "."))
    except (ValueError, TypeError):
        pesan = "Periksa berat hasil PK yang dimasukkan."
        return await _gagal_koreksi(request, akun, detail_riwayat_giling, process_id, form, pesan)
    alasan = str(form.get("alasan", "")).strip()
    async with SessionLocal() as db:
        try:
            await koreksi_hasil_giling(
                db, user=None if is_customer_read(request) else akun.user, process_id=process_id,
                hasil_kg=hasil, dasar_kg=dasar, alasan=alasan,
            )
        except MillingError as exc:
            await db.rollback()
            pesan = exc.args[0] if exc.args else "Koreksi hasil tidak dapat disimpan."
            return await _gagal_koreksi(request, akun, detail_riwayat_giling, process_id, form, pesan)
    return RedirectResponse(f"/riwayat-giling/{process_id}" + _query_giling(request, koreksi='berhasil'), status_code=303)


def _pdf_laporan_giling(data: dict) -> bytes:
    """Jalur lama memakai penyaji laporan; pembacaan/otorisasi tetap sama."""
    from app.web.pdf_giling import buat_pdf
    return buat_pdf(data)


async def _ambil_data_laporan_giling(process_id: int) -> dict:
    """Ambil data sumber dan hasil satu proses untuk PDF riwayat giling."""
    from app.models import (DryingLotBatch, DryingLot, DryingMoistureLog, InternalTransfer,
                            MillingProcessSource, MillingProcessVerification,
                            MillingProgressLog, MillingQcLog, PurchaseBatch,
                            PurchaseBatchQc, PurchaseBatchQcSample, Silo,
                            SiloStorage, Supplier, User, Jasa)
    from app.penggilingan.gudang1.services.milling import (
        hitung_rendemen, pk_breakdown_banyak, pk_jenis_banyak, qc_rata_banyak)
    from app.services.jasa import nama_pemilik_banyak

    async with SessionLocal() as db:
        process = await db.get(MillingProcess, process_id)
        if process is None or process.status != "selesai":
            raise HTTPException(404, "Riwayat penggilingan tidak ditemukan.")

        source_rows = (await db.execute(
            select(MillingProcessSource, Silo.nama_silo, DryingLot.kode_lot,
                   PurchaseBatch.kode_batch, SiloStorage.tipe_masuk)
            .join(SiloStorage, SiloStorage.id == MillingProcessSource.silo_storage_id)
            .join(Silo, Silo.id == SiloStorage.silo_id)
            .outerjoin(DryingLot, DryingLot.id == MillingProcessSource.drying_lot_id)
            .outerjoin(PurchaseBatch, PurchaseBatch.id == MillingProcessSource.purchase_batch_id)
            .where(MillingProcessSource.milling_process_id == process_id)
            .order_by(MillingProcessSource.id)
        )).all()
        sources = []
        batch_ids = set()
        drying_lot_ids = set()
        for source, silo_name, lot_code, batch_code, tipe_masuk in source_rows:
            source_name = (f"{lot_code} · hasil pengeringan" if lot_code else
                           f"{batch_code} · kering langsung" if batch_code and tipe_masuk == "langsung_kering" else
                           batch_code or "Sumber lama")
            sources.append({"silo": silo_name, "source": source_name,
                            "weight": source.berat_kg, "used": source.berat_terpakai_kg,
                            "remaining": source.berat_akhir_kg})
            if source.purchase_batch_id:
                batch_ids.add(source.purchase_batch_id)
            if source.drying_lot_id:
                drying_lot_ids.add(source.drying_lot_id)
                batch_ids.update((await db.execute(
                    select(DryingLotBatch.purchase_batch_id)
                    .where(DryingLotBatch.drying_lot_id == source.drying_lot_id)
                )).scalars().all())

        if not source_rows:
            # Data warisan sebelum milling_process_sources.
            legacy_silo = (await db.execute(select(Silo.nama_silo).where(
                Silo.id == process.silo_id))).scalar_one_or_none()
            source_label = "Sumber lama"
            if process.drying_lot_id:
                drying_lot_ids.add(process.drying_lot_id)
                source_label = (await db.execute(select(DryingLot.kode_lot).where(
                    DryingLot.id == process.drying_lot_id))).scalar_one_or_none() or source_label
                batch_ids.update((await db.execute(select(DryingLotBatch.purchase_batch_id).where(
                    DryingLotBatch.drying_lot_id == process.drying_lot_id))).scalars().all())
            elif process.purchase_batch_id:
                source_label = (await db.execute(select(PurchaseBatch.kode_batch).where(
                    PurchaseBatch.id == process.purchase_batch_id))).scalar_one_or_none() or source_label
                batch_ids.add(process.purchase_batch_id)
            sources.append({"silo": legacy_silo or "Tidak tercatat", "source": source_label,
                            "weight": process.berat_gabah_masuk_kg, "used": None, "remaining": None})

        has_drying = any(row[2] for row in source_rows) if source_rows else bool(process.drying_lot_id)
        has_direct = (any(not row[2] and row[3] and row[4] == "langsung_kering"
                          for row in source_rows) if source_rows
                      else bool(process.purchase_batch_id and not process.drying_lot_id))
        composition = ("Gabah kering langsung + gabah hasil pengeringan" if has_direct and has_drying
                       else "Gabah hasil pengeringan" if has_drying
                       else "Gabah kering langsung" if has_direct
                       else "Sumber bahan lama / tidak lengkap")

        drying_lots = []
        drying_moisture = []
        if drying_lot_ids:
            drying_rows = (await db.execute(select(DryingLot).where(
                DryingLot.id.in_(drying_lot_ids)).order_by(DryingLot.id))).scalars().all()
            lot_batch_rows = (await db.execute(
                select(DryingLotBatch.drying_lot_id, PurchaseBatch.kode_batch)
                .join(PurchaseBatch, PurchaseBatch.id == DryingLotBatch.purchase_batch_id)
                .where(DryingLotBatch.drying_lot_id.in_(drying_lot_ids))
                .order_by(DryingLotBatch.drying_lot_id, PurchaseBatch.id)
            )).all()
            batch_codes_by_lot = {}
            for lot_id, code in lot_batch_rows:
                batch_codes_by_lot.setdefault(lot_id, []).append(code)
            for lot in drying_rows:
                drying_lots.append({
                    "code": lot.kode_lot,
                    "batches": ", ".join(batch_codes_by_lot.get(lot.id, [])) or "Tidak tercatat",
                    "dry_start": lot.waktu_mulai_pengeringan,
                    "dry_end": lot.waktu_selesai_pengeringan,
                    "cool_start": lot.waktu_mulai_pendinginan,
                    "cool_end": lot.waktu_selesai_pendinginan,
                })
            moisture_rows = (await db.execute(
                select(DryingMoistureLog, DryingLot.kode_lot)
                .join(DryingLot, DryingLot.id == DryingMoistureLog.drying_lot_id)
                .where(DryingMoistureLog.drying_lot_id.in_(drying_lot_ids))
                .order_by(DryingMoistureLog.waktu_update, DryingMoistureLog.id)
            )).all()
            for log, lot_code in moisture_rows:
                readings = [getattr(log, f"kadar_air_tes_{i}") for i in range(1, 5)]
                samples = " · ".join(f"{float(v):g}%" for v in readings if v is not None) or "Tidak tercatat"
                drying_moisture.append({
                    "lot": lot_code, "time": log.waktu_update, "samples": samples,
                    "average": f"{float(log.kadar_air_tes_manual):g}%" if log.kadar_air_tes_manual is not None else "—",
                    "machine": f"{float(log.kadar_air_indikator):g}%" if log.kadar_air_indikator is not None else "—",
                })

        batch_rows = []
        if batch_ids:
            batch_rows = (await db.execute(
                select(PurchaseBatch, Supplier.nama_supplier)
                .outerjoin(Supplier, Supplier.id == PurchaseBatch.supplier_id)
                .where(PurchaseBatch.id.in_(batch_ids))
                .order_by(PurchaseBatch.id)
            )).all()
        owner_names = await nama_pemilik_banyak(
            db, {b.jasa_id for b, _ in batch_rows if b.jasa_id} | ({process.jasa_id} if process.jasa_id else set()))
        batches = [{"code": b.kode_batch,
                    "origin": supplier or (owner_names.get(b.jasa_id) if b.jasa_id else "Tidak tercatat"),
                    "plate": b.no_polisi_truk or "Tidak tercatat",
                    "condition": (b.kondisi_gabah or "—").capitalize(),
                    "weight": b.berat_total_kg}
                   for b, supplier in batch_rows]

        # Seluruh sampel dan pencatat dimuat borongan; tanpa batas tampilan.
        qc_headers = {q.purchase_batch_id:q for q in (await db.scalars(
            select(PurchaseBatchQc).where(PurchaseBatchQc.purchase_batch_id.in_(batch_ids)))).all()} if batch_ids else {}
        samples = (await db.execute(select(PurchaseBatchQcSample, User.nama)
            .outerjoin(User,User.id==PurchaseBatchQcSample.input_by)
            .where(PurchaseBatchQcSample.purchase_batch_qc_id.in_([q.id for q in qc_headers.values()]))
            .order_by(PurchaseBatchQcSample.nomor_sampel,PurchaseBatchQcSample.id))).all() if qc_headers else []
        from app.web.pdf_giling import rincian_gabah
        header_names=dict((await db.execute(select(User.id,User.nama).where(User.id.in_({q.input_by for q in qc_headers.values()})))).all()) if qc_headers else {}
        raw_qc, raw_summary = rincian_gabah(batch_rows, qc_headers, samples, header_names)
        qc_named = (await db.execute(select(MillingQcLog,User.nama)
            .outerjoin(User,User.id==MillingQcLog.input_by)
            .where(MillingQcLog.milling_process_id==process_id)
            .order_by(MillingQcLog.waktu,MillingQcLog.id))).all()
        qc_logs = [q for q,_ in qc_named]
        from app.services.mutu_pk import penilaian_dari_log, LABEL_KUALITATIF
        def pct(v):
            return f"{float(v):g}%".replace('.',',') if v is not None else 'Belum dinilai'
        qc = [dict(number=i,time=q.waktu,actor=nama or 'Tidak tercatat',
            moisture=pct(q.kadar_air),broken=pct(q.broken_persen),loss=pct(q.susut_persen),
            yellow=LABEL_KUALITATIF.get(q.butir_kuning,q.butir_kuning) or 'Belum dinilai',
            paddy=LABEL_KUALITATIF.get(q.gabah,q.gabah) or 'Belum dinilai',
            chaff=LABEL_KUALITATIF.get(q.merang,q.merang) or 'Belum dinilai',
            note=q.catatan_lab,condition=(q.kondisi or 'Belum tercatat').upper())
            for i,(q,nama) in enumerate(qc_named,1)]
        from app.services.setelan import fitur_mutu
        qc_rating = penilaian_dari_log(qc_logs)
        show_quality = await fitur_mutu(db)
        # Sopir berasal dari hubungan tiket eksplisit, bukan pencocokan plat.
        from sqlalchemy import text
        tids=list({b.timbangan_transaksi_id for b,_ in batch_rows if b.timbangan_transaksi_id})
        drivers={}
        if tids and await db.scalar(text("SELECT to_regclass('timbangan_transaksi')")):
            drivers=dict((await db.execute(text('SELECT id,nama_sopir FROM timbangan_transaksi WHERE id=ANY(:ids)'),{'ids':tids})).all())
        for item,(batch,_) in zip(batches,batch_rows):
            item['driver']=drivers.get(batch.timbangan_transaksi_id) or 'Tidak tercatat'
        jasa_kode=await db.scalar(select(Jasa.kode).where(Jasa.id==process.jasa_id)) if process.jasa_id else None
        progress_logs = (await db.execute(select(MillingProgressLog)
                                          .where(MillingProgressLog.milling_process_id == process_id)
                                          .order_by(MillingProgressLog.waktu_update, MillingProgressLog.id))).scalars().all()
        actor_ids={r.input_by for r in progress_logs}
        actors=dict((await db.execute(select(User.id,User.nama).where(User.id.in_(actor_ids)))).all()) if actor_ids else {}
        progress = [{"time": row.waktu_update, "weight": row.berat_kumulatif_kg,
                     "actor":actors.get(row.input_by,'Tidak tercatat')} for row in progress_logs]
        transfer_rows = (await db.execute(
            select(InternalTransfer, Silo.nama_silo)
            .outerjoin(Silo, Silo.id == InternalTransfer.silo_id)
            .where(InternalTransfer.milling_process_id == process_id,
                   InternalTransfer.status == "terkirim")
            .order_by(InternalTransfer.waktu, InternalTransfer.id)
        )).all()
        transfers = [{
            "code": row.kode_transfer,
            "time": row.waktu,
            "destination": (f"{silo_name} (silo)" if row.lokasi_tujuan == "silo" and silo_name
                            else "Tumpukan" if row.lokasi_tujuan == "ditumpuk"
                            else row.lokasi_tujuan),
            "weight": row.berat_kg,
        } for row, silo_name in transfer_rows]
        breakdown = (await pk_breakdown_banyak(db, [process_id]))[process_id]
        verification = (await db.execute(select(MillingProcessVerification)
                                         .where(MillingProcessVerification.milling_process_id == process_id))).scalar_one_or_none()
        qc_avg = (await qc_rata_banyak(db, [process_id])).get(process_id)
        condition = (await pk_jenis_banyak(db, [process])).get(process_id)
        yield_rate = hitung_rendemen(breakdown.produced, process.berat_gabah_masuk_kg)

        def persen(nilai):
            return f"{nilai:.1f}%".replace(".", ",") if nilai is not None else "Belum ada catatan"

        from app.services.bahan_silo import sumber_giling_banyak
        pemakaian_silo = (await sumber_giling_banyak(db, [process.id])).get(process.id, [])
        return {
            "pemakaian_silo": pemakaian_silo,
            "status": process.status, "jasa": jasa_kode,
            "label_owner": "Pemilik barang" if process.jasa_id else "Asal / supplier",
            "raw_summary":raw_summary, "qc_rating":qc_rating, "show_quality":show_quality,
            "verification_status":verification.status_verifikasi if verification else None,
            "verification_actor":await db.scalar(select(User.nama).where(User.id==verification.verified_by)) if verification and verification.verified_by else None,
            "kode": process.kode_proses,
            "owner": owner_names.get(process.jasa_id, "Tidak tercatat") if process.jasa_id else " · ".join(dict.fromkeys(b["origin"] or "Tidak tercatat" for b in batches)) or "Tidak tercatat",
            "class": (condition or "Tidak tercatat").upper(),
            "composition": composition,
            "input_kg": process.berat_gabah_masuk_kg,
            "output_kg": breakdown.produced,
            "yield": yield_rate,
            "qc_summary": (
                f"KA {persen(qc_avg.kadar_air)} · Broken {persen(qc_avg.broken)} · Susut {persen(qc_avg.susut)}"
                if qc_avg and qc_avg.ada else "Belum ada catatan QC"
            ),
            "qc_moisture_avg": persen(qc_avg.kadar_air if qc_avg else None),
            "qc_broken_avg": persen(qc_avg.broken if qc_avg else None),
            "qc_loss_avg": persen(qc_avg.susut if qc_avg else None),
            "transferred_kg": breakdown.transferred,
            "available_kg": breakdown.tersedia,
            "sources": sources, "batches": batches, "raw_qc": raw_qc,
            "drying_lots": drying_lots, "drying_moisture": drying_moisture,
            "qc": qc, "progress": progress, "transfers": transfers,
            "start": process.waktu_mulai, "end": process.waktu_selesai,
            "verified_at": verification.waktu_verifikasi if verification else None,
            "verified_weight": verification.berat_output_final_kg if verification else None,
            "jeda": await jeda_laporan(db, jenis='giling', id_=process.id, mulai=process.waktu_mulai, selesai=process.waktu_selesai),
        }


@router.get("/riwayat-giling/{process_id}/laporan.pdf")
async def unduh_laporan_giling(process_id: int, unduh: int = 0,
                              akun=Depends(butuh_akun)):
    if True:
        await _izin_lokasi(akun.user,MillingProcess,process_id)
    from app.web.api import _is_jenis_operator
    if not await _is_jenis_operator(akun.user,"penggilingan"):
        raise HTTPException(403, "Laporan Penggilingan hanya untuk Admin ke atas dan operator Gudang 1.")
    return await laporan_giling_pdf(process_id, unduh, pembuat=akun.user.nama)


async def laporan_giling_pdf(process_id: int, unduh: int = 0, *, pembuat: str | None = None):
    """Shared PDF response; caller authorizes the process before invoking it."""
    data = await _ambil_data_laporan_giling(process_id)
    data["pembuat"] = pembuat or "PadiFlow"
    pdf = await buat_pdf_terkini(_pdf_laporan_giling,data)
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'{"attachment" if unduh else "inline"}; filename="laporan-penggilingan-{data["kode"]}.pdf"'})


@router.get("/riwayat-giling/{process_id}/laporan")
async def halaman_laporan_giling(request: Request, process_id: int,
                                akun=Depends(butuh_akun)):
    if True:
        await _izin_lokasi(akun.user,MillingProcess,process_id)
    from app.web.api import _is_jenis_operator
    if not await _is_jenis_operator(akun.user,"penggilingan"):
        raise HTTPException(403, "Laporan Penggilingan hanya untuk Admin ke atas dan operator Gudang 1.")
    async with SessionLocal() as db:
        process = await db.get(MillingProcess, process_id)
        if process is None or process.status != "selesai":
            raise HTTPException(404, "Riwayat penggilingan tidak ditemukan.")
        kode = process.kode_proses
    return await render_laci(
        request, "laporan_giling.html", kode=kode,
        pdf_url=f"/riwayat-giling/{process_id}/laporan.pdf",
    )


@router.get("/riwayat-pengeringan")
async def halaman_riwayat_pengeringan(request: Request, akun=Depends(butuh_akun)):
    """Kartu lot pengeringan selesai (kering+dingin), terbaru lebih dulu."""
    from app.web.api import _is_jenis_operator

    if not await _is_jenis_operator(akun.user,"pengeringan"):
        raise HTTPException(
            403, "Riwayat Pengeringan milik Admin ke atas dan operator Gudang 1.")

    from app.web.riwayat_bertahap import memakai, kerangka
    if memakai(request, 'riwayat-pengeringan'):
        return await kerangka(request, akun, 'riwayat-pengeringan')

    from app.penggilingan.gudang1.services.drying import riwayat_pengeringan

    sebelum_id = _sebelum_id(request)
    async with SessionLocal() as db:
        kartu, lagi = await riwayat_pengeringan(db, batas=SEKALI, sebelum=sebelum_id, user=None if is_customer_read(request) else akun.user)
    return await render_laci(
        request, "riwayat_pengeringan.html",
        kartu=kartu, lagi=lagi, SEKALI=SEKALI,
        sesudah=(kartu[-1].id if kartu and lagi else None),
        dari_awal=bool(sebelum_id),
    )


@router.get("/riwayat-pengeringan/{lot_id}")
async def detail_riwayat_pengeringan(lot_id: int, request: Request,
                                     akun=Depends(butuh_akun)):
    if not is_customer_read(request):
        await _izin_lokasi(akun.user,DryingLot,lot_id)
    from app.web.api import _is_jenis_operator
    if not is_customer_read(request) and not await _is_jenis_operator(akun.user,"pengeringan"):
        raise HTTPException(403, "Riwayat Pengeringan milik Admin ke atas dan operator Gudang 1.")
    from app.penggilingan.gudang1.services.drying import riwayat_pengeringan
    from app.services import berjalan, proses_aktif
    from app.services.detail_pendinginan import lengkapi as lengkapi_pendinginan
    from app.services.identitas_pekerjaan import lengkapi
    from app.web.layar_berjalan import _alih_proses
    from app.web.layar_pekerjaan import konteks_aman
    async with SessionLocal() as db:
        lot = await db.get(DryingLot, lot_id)
        if lot is None:
            raise HTTPException(404, "Riwayat pengeringan tidak ditemukan.")
        if lot.waktu_selesai_pendinginan is None:
            fase = "pengeringan" if lot.status == "proses" else "pendinginan"
            return await _alih_proses(request, f"/proses-aktif/{fase}/{lot.kode_lot}")
        kartu, _ = await riwayat_pengeringan(db, batas=1, lot_id=lot_id, user=None if is_customer_read(request) else akun.user)
        if not kartu:
            raise HTTPException(404, "Riwayat pengeringan tidak ditemukan.")
        pekerjaan = await berjalan.untuk(db, akun.user)
        proses = next((x for x in pekerjaan.transit if x.kode == lot.kode_lot and x.fase == "dryer"), None)
        if proses is None:
            proses = berjalan.Baris(kode=lot.kode_lot, isi="Riwayat pendinginan", keadaan="selesai",
                                    nilai=lot.kode_lot, fase="dryer", judul="Pendinginan")
        await lengkapi(db, [proses])
        from app.web import riwayat_jeda_rust
        jeda_baca = (await riwayat_jeda_rust.baca(request, akun, lot_id, jenis="pengeringan")
                     if not is_customer_read(request) and riwayat_jeda_rust.aktif("pengeringan") else None)
        detail = await proses_aktif.rincian(db, jenis="pendinginan", model=lot, kartu=proses,
                                          params=request.query_params, jeda_riwayat=jeda_baca)
        await lengkapi_pendinginan(db, lot=lot, detail=detail, riwayat=kartu[0])
    dasar = request.url.remove_query_params(["buka", "nilai"])
    def halaman(parameter, nomor):
        return str(dasar.include_query_params(**{parameter: nomor}))
    response = await render_laci(
        request, "riwayat_pengeringan_detail.html", d=detail, proses=proses, k=kartu[0],
        tab_pengeringan=(request.query_params.get("tab_detail") if request.query_params.get("tab_detail") in
                        {"ringkasan", "bahan", "pengukuran", "riwayat"} else
                        "pengukuran" if request.query_params.get("halaman_ukur") else
                        "riwayat" if request.query_params.get("halaman_dingin") or request.query_params.get("halaman_jeda") else "ringkasan"),
        kembali=konteks_aman(request.query_params.get("kembali_kerja")) or "/riwayat-pengeringan",
        dari_riwayat=True, breadcrumb_detail=lot.kode_lot, layar="riwayat_pengeringan",
        boleh_catat_bobot_pengeringan=not is_customer_read(request) and await _is_jenis_operator(akun.user,"pengeringan"),
        alamat=request.url.path, halaman_proses=halaman, buka=request.query_params.get("buka") or "",
        nilai=request.query_params.get("nilai") or "",
    )

    return riwayat_jeda_rust.tandai(response, request)


def _pdf_pengeringan(data: dict) -> bytes:
    """Ringkasan pengeringan beserta lampiran pemantauan dan QC."""
    from app.web.pdf_pengeringan import buat_pdf
    return buat_pdf(data)


@router.get("/riwayat-pengeringan/{lot_id}/laporan.pdf")
async def unduh_laporan_pengeringan(lot_id: int, unduh: int = 0,
                                    akun=Depends(butuh_akun)):
    if True:
        await _izin_lokasi(akun.user,DryingLot,lot_id)
    """Tampilkan PDF inline, atau unduh sebagai lampiran bila diminta."""
    from app.web.api import _is_jenis_operator
    from app.models import DryingLotBatch

    if not await _is_jenis_operator(akun.user,"pengeringan"):
        raise HTTPException(403, "Laporan Pengeringan hanya untuk Admin ke atas dan operator Gudang 1.")

    return await laporan_pengeringan_pdf(lot_id, unduh)


async def laporan_pengeringan_pdf(lot_id: int, unduh: int = 0):
    """Shared read composer; caller authorizes the lot before invoking it."""
    from app.models import DryingLotBatch
    async with SessionLocal() as db:
        lot = await db.get(DryingLot, lot_id)
        if lot is None:
            raise HTTPException(404, "Lot pengeringan tidak ditemukan.")
        if lot.waktu_selesai_pendinginan is None:
            raise HTTPException(404, "Laporan tersedia setelah pendinginan selesai.")

        dryer_name = (await db.execute(select(Dryer.nama).where(Dryer.id == lot.dryer_id))).scalar_one_or_none() if lot.dryer_id else None
        batch_rows = (await db.execute(
            select(PurchaseBatch, Supplier.nama_supplier)
            .join(DryingLotBatch, DryingLotBatch.purchase_batch_id == PurchaseBatch.id)
            .outerjoin(Supplier, Supplier.id == PurchaseBatch.supplier_id)
            .where(DryingLotBatch.drying_lot_id == lot.id)
            .order_by(DryingLotBatch.id)
        )).all()
        from app.services.jasa import nama_pemilik_banyak
        owner_names = await nama_pemilik_banyak(db, {b.jasa_id for b, _ in batch_rows if b.jasa_id})
        owner = owner_names.get(lot.jasa_id) if lot.jasa_id else "Pabrik"
        batch_ids = [b.id for b, _ in batch_rows]
        batches = [{"kode": b.kode_batch,
                    "asal": supplier or (owner_names.get(b.jasa_id) if b.jasa_id else "Tidak tercatat"),
                    "plat": b.no_polisi_truk or "Tidak tercatat",
                    "weight": b.berat_total_kg}
                   for b, supplier in batch_rows]

        qc_rows = []
        if batch_ids:
            samples = (await db.execute(
                select(PurchaseBatch.kode_batch, PurchaseBatchQcSample,
                       PurchaseBatchQcSample.created_at)
                .join(PurchaseBatchQc, PurchaseBatchQc.purchase_batch_id == PurchaseBatch.id)
                .join(PurchaseBatchQcSample, PurchaseBatchQcSample.purchase_batch_qc_id == PurchaseBatchQc.id)
                .where(PurchaseBatch.id.in_(batch_ids))
                .order_by(PurchaseBatch.id, PurchaseBatchQcSample.nomor_sampel)
            )).all()
            for kode, sample, created_at in samples:
                is_wet = next((b.kondisi_gabah == "basah" for b, _ in batch_rows if b.kode_batch == kode), False)
                qc_rows.append({
                    "batch": f"{kode} · QC {sample.nomor_sampel}",
                    "time": created_at,
                    "moisture": f"{float(sample.kadar_air_1):g}% / {float(sample.kadar_air_2):g}%",
                    "lamur": (f"{'Ya' if sample.lamur else 'Tidak'} · {sample.jumlah_sak_lamur or 0} sak" if is_wet else "—"),
                    "green": sample.biji_hijau.replace("_", " "),
                    "density": sample.densiti.capitalize(),
                })

        log_rows = (await db.execute(
            select(DryingMoistureLog)
            .where(DryingMoistureLog.drying_lot_id == lot.id)
            .order_by(DryingMoistureLog.waktu_update, DryingMoistureLog.id)
        )).scalars().all()
        moisture = []
        for log in log_rows:
            readings = [getattr(log, f"kadar_air_tes_{n}") for n in range(1, 5)]
            readings = [float(v) for v in readings if v is not None]
            average = (sum(readings) / len(readings) if readings else
                       (float(log.kadar_air_tes_manual) if log.kadar_air_tes_manual is not None else None))
            moisture.append({
                "time": log.waktu_update,
                "samples": " · ".join(f"{v:g}%" for v in readings) if readings else "Tidak tersedia",
                "average": f"{average:.2f}%" if average is not None else "—",
                "machine": f"{float(log.kadar_air_indikator):g}%" if log.kadar_air_indikator is not None else "—",
                "average_value": average,
            })

        first = next((x for x in moisture if x['average_value'] is not None), None)
        for row in moisture:
            row['speed'] = (laju_kadar_air(first['average_value'], row['average_value'], first['time'], row['time'])
                            if first else 'Belum dapat dihitung')

        # Catatan pendinginan disajikan sebagai jejak kejadian tambahan.
        cool_logs = (await db.execute(
            select(DryingCoolingLog)
            .where(DryingCoolingLog.drying_lot_id == lot.id)
            .order_by(DryingCoolingLog.waktu, DryingCoolingLog.id)
        )).scalars().all()
        from app.database import berzona
        cooling_notes = [f"{berzona(row.waktu):%d/%m/%Y %H:%M} WIB: {row.catatan}"
                         for row in cool_logs if row.catatan]
        silo_row = (await db.execute(
            select(Silo.nama_silo)
            .join(SiloStorage, SiloStorage.silo_id == Silo.id)
            .where(SiloStorage.drying_lot_id == lot.id)
            .order_by(SiloStorage.tanggal_masuk.desc()).limit(1)
        )).scalar_one_or_none()

        from app.penggilingan.gudang1.services.bobot import dari_batches
        weight = dari_batches(b for b, _ in batch_rows).angka()
        from app.services.estimasi_pengeringan import untuk_lot_banyak
        bobot_pengeringan=(await untuk_lot_banyak(db,[lot]))[lot.id]
        payload = {
            "bobot_pengeringan":bobot_pengeringan,
            "kode": lot.kode_lot, "owner": owner or "Tidak tercatat",
            "dryer": f"{dryer_name or 'Tidak tercatat'} / {lot.mode_dryer or 'mode tidak tercatat'}",
            "weight": weight,
            "target": float(lot.target_kadar_air) if lot.target_kadar_air is not None else None,
            "silo": silo_row or "Belum tercatat",
            "batches": batches, "qc": qc_rows, "moisture": moisture,
            "cooling_notes": cooling_notes,
            "jeda": await jeda_laporan(db, jenis='pengeringan', id_=lot.id, mulai=lot.waktu_mulai_pengeringan, selesai=lot.waktu_selesai_pengeringan),
            "dry_start": lot.waktu_mulai_pengeringan,
            "dry_end": lot.waktu_selesai_pengeringan,
            "cool_start": lot.waktu_mulai_pendinginan,
            "cool_end": lot.waktu_selesai_pendinginan,
        }
        pdf = await buat_pdf_terkini(_pdf_pengeringan,payload)

    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition": f'{"attachment" if unduh else "inline"}; filename="laporan-pengeringan-{lot.kode_lot}.pdf"'},
    )


@router.get("/riwayat-pengeringan/{lot_id}/laporan")
async def halaman_laporan_pengeringan(request: Request, lot_id: int,
                                     akun=Depends(butuh_akun)):
    if True:
        await _izin_lokasi(akun.user,DryingLot,lot_id)
    """Penampil laporan di dalam aplikasi dengan kontrol kembali dan berbagi."""
    from app.web.api import _is_jenis_operator

    if not await _is_jenis_operator(akun.user,"pengeringan"):
        raise HTTPException(403, "Laporan Pengeringan hanya untuk Admin ke atas dan operator Gudang 1.")
    async with SessionLocal() as db:
        lot = await db.get(DryingLot, lot_id)
        if lot is None or lot.waktu_selesai_pendinginan is None:
            raise HTTPException(404, "Riwayat pengeringan tidak ditemukan.")
        kode = lot.kode_lot
    return await render_laci(
        request, "laporan_pengeringan.html", kode=kode, lot_id=lot_id,
        pdf_url=f"/riwayat-pengeringan/{lot_id}/laporan.pdf",
    )


@router.get("/riwayat-transfer")
async def halaman_riwayat_transfer(request: Request, akun=Depends(butuh_akun)):
    """Kartu transfer PK Gudang 1 → Gudang 2, dibatalkan atau tidak."""
    from app.web.api import _is_g1_operator

    if not await _is_g1_operator(akun.user):
        raise HTTPException(
            403, "Riwayat Transfer milik Admin ke atas dan operator Gudang 1.")

    from fastapi.responses import RedirectResponse
    return RedirectResponse('/transfer-bertahap?tab=riwayat', status_code=303)


@router.get("/riwayat-transfer/{transfer_id}")
async def detail_riwayat_transfer(transfer_id: int, request: Request,
                                  akun=Depends(butuh_akun)):
    from app.web.layar_transfer import tampilkan
    return await tampilkan(request, akun, transfer_id=transfer_id)


@router.post("/riwayat-transfer/{transfer_id}/koreksi")
async def koreksi_riwayat_transfer(transfer_id: int, request: Request,
                                   akun=Depends(butuh_akun)):
    if not akun.is_admin:
        raise HTTPException(403, "Koreksi hasil transfer hanya untuk Admin ke atas.")
    from app.services.transfer import TransferError, koreksi_hasil_transfer
    form = await request.form()
    request.state.kembali_koreksi = form.get('kembali_kerja')
    if form.get("wajib_periksa") and form.get("periksa_ulang") != "ya":
        return await _gagal_koreksi(request, akun, detail_riwayat_transfer, transfer_id, form, "Periksa nilai terbaru dan centang pemeriksaan ulang terlebih dahulu.")
    try:
        berat = float(str(form.get("hasil_transfer", "")).strip().replace(",", "."))
        dasar = float(str(form.get("dasar_transfer", "")).strip().replace(",", "."))
    except (ValueError, TypeError):
        pesan = "Periksa berat transfer yang dimasukkan."
        return await _gagal_koreksi(request, akun, detail_riwayat_transfer, transfer_id, form, pesan)
    alasan = str(form.get("alasan", "")).strip()
    async with SessionLocal() as db:
        try:
            pengganti = await koreksi_hasil_transfer(
                db, user=None if is_customer_read(request) else akun.user, transfer_id=transfer_id,
                berat_kg=berat, dasar_kg=dasar, alasan=alasan,
            )
        except TransferError as exc:
            await db.rollback()
            pesan = exc.args[0] if exc.args else "Koreksi hasil tidak dapat disimpan."
            return await _gagal_koreksi(request, akun, detail_riwayat_transfer, transfer_id, form, pesan)
    params = {"koreksi": "berhasil", "tab_detail": "riwayat"}
    from app.web.layar_transfer import kembali_aman
    konteks = kembali_aman(form.get("kembali_kerja"))
    if konteks:
        params["kembali_kerja"] = konteks
    if pengganti is not None:
        params["pengganti"] = pengganti.kode_transfer
        params["pengganti_id"] = pengganti.id
    return RedirectResponse(
        f"/riwayat-transfer/{transfer_id}?{urlencode(params)}", status_code=303)


QC_PAGES = {
    "gabah-basah": ("Riwayat QC Gabah Basah", "g1"),
    "gabah-kering": ("Riwayat QC Gabah Kering", "g1"),
    "pk-luar": ("Riwayat QC PK Luar", "g2"),
    "pk-hasil-giling": ("Riwayat QC PK Hasil Giling", "g1"),
    "beras-hasil-sosoh": ("Riwayat QC Beras Hasil Sosoh", "g2"),
}


@router.get("/riwayat-qc/{jenis}")
@router.get("/riwayat-qc/{jenis}/{referensi}")
async def halaman_riwayat_qc(request: Request, jenis: str,
                             akun=Depends(butuh_akun), referensi: str | None = None):
    """Ringkasan QC dan detail satu batch/proses dengan gerbang yang sama.

    Daftar internal dipaginasi per batch/proses; reader legacy dibatasi 200
    batch/proses, bukan putaran pembentuk rata-rata.
    Detail disaring di basis data dan tetap dapat membuka batch/proses lama.
    """
    from app.models import User
    if jenis not in QC_PAGES:
        raise HTTPException(404, "Kategori riwayat QC tidak ditemukan.")
    judul, gudang = QC_PAGES[jenis]
    from app.web.qc_bertahap import boleh as boleh_qc, memakai as memakai_qc, kerangka as kerangka_qc
    from app.services.cakupan_fasilitas import batas as batas_qc
    baca_user=None if is_customer_read(request) else akun.user
    boleh = await boleh_qc(akun.user,jenis)
    if not is_customer_read(request) and not boleh:
        raise HTTPException(403, "Riwayat QC ini tidak tersedia untuk peran Anda.")

    if referensi is None and memakai_qc(request,'qc-'+jenis):
        return await kerangka_qc(request,akun,'qc-'+jenis)

    from app.web.qc_detail_bertahap import memakai as memakai_detail_qc, kerangka as detail_qc_kerangka
    if referensi is not None and memakai_detail_qc(request,jenis):
        return await detail_qc_kerangka(request,akun,jenis,referensi)

    if jenis == "beras-hasil-sosoh":
        from app.web.qc_beras_bertahap import memakai as memakai_beras, kerangka as kerangka_beras
        if referensi is not None and memakai_beras(request, akun, jenis):
            return await kerangka_beras(request, akun, referensi)
        from app.web.riwayat_qc_sosoh import halaman
        return await halaman(request, referensi)

    from app.web import qc_rust
    qc_data = await qc_rust.baca(request,jenis) if referensi is None and not is_customer_read(request) else None
    if jenis == 'gabah-kering' and referensi is not None and not is_customer_read(request):
        from app.web import qc_gabah_kering_detail_rust as dry_detail
        dry_data = await dry_detail.baca(request, referensi)
        if dry_data is not None:
            return await dry_detail.render(request, dry_data)
    grouped: dict[str, dict] = {}
    qc_detail = {}
    paged=jenis in ('gabah-basah','gabah-kering','pk-hasil-giling','pk-luar') and referensi is None and not is_customer_read(request)
    page_data={};item_meta={}
    if paged:
        from app.web.paginasi_daftar import ukuran,nomor,metadata
        size=ukuran(request.query_params.get('batas'));page=nomor(request.query_params.get('halaman'))
        cari=request.query_params.get('cari','').strip()[:120]


    async def pilih_entitas(db,stmt,model,kode,waktu,event_id):
        # Pagination memilih induk berizin saja. Rumus QC dan seluruh relasi
        # anak tetap dibaca oleh cabang native, bukan dihitung ulang di sini.
        nonlocal page_data,item_meta
        if qc_data is not None:
            total=qc_data.total;pages=max(1,(total+size-1)//size);current=qc_data.page
            identities=qc_data.identities
        else:
            if cari:
                pola='%'+cari.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
                stmt=stmt.where(kode.ilike(pola,escape='\\'))
            total=await db.scalar(select(func.count()).select_from(stmt.subquery()))
            pages=max(1,(total+size-1)//size);current=min(page,pages)
            query=stmt.add_columns(kode.label('ref'),func.max(waktu).label('stamp'),func.max(event_id).label('event_id'))
            if jenis in ('pk-hasil-giling','pk-luar'):
                from sqlalchemy.orm import aliased
                from app.models import PkPurchaseQcLog
                log_model,foreign=(MillingQcLog,'milling_process_id') if jenis=='pk-hasil-giling' else (PkPurchaseQcLog,'pk_purchase_batch_id')
                log=aliased(log_model)
                first_event=(select(log.id).where(getattr(log,foreign)==model.id)
                    .order_by(log.waktu,log.id).limit(1).correlate(model).scalar_subquery())
                # Native menyusun putaran PK dari yang tertua, lalu stable-sort
                # proses menurut waktu terakhir. Pertahankan tie tampilan itu.
                query=query.add_columns(func.min(waktu).label('first_stamp'),first_event.label('first_event')).order_by(
                    func.max(waktu).desc(),func.min(waktu),first_event,model.id)
            else:
                query=query.order_by(func.max(waktu).desc(),func.max(event_id).desc(),model.id.desc())
            identities=(await db.execute(query.limit(size).offset((current-1)*size))).all()
        def order_key(row):
            if jenis not in ('pk-hasil-giling','pk-luar'):
                return row.stamp.isoformat()+'|'+str(row.event_id).zfill(20)+'|'+str(row.id).zfill(20)
            def micros(value):
                return (value.astimezone(ZoneInfo('UTC'))-datetime(1,1,1,tzinfo=ZoneInfo('UTC')))//timedelta(microseconds=1)
            # Semua segmen turun sebagai string, termasuk segmen SQL naik.
            return '|'.join(str(n).zfill(20) for n in (micros(row.stamp),10**20-1-micros(row.first_stamp),10**20-1-row.first_event,10**20-1-row.id))
        item_meta={row.ref:dict(id=row.id,urutan=order_key(row),rank=i) for i,row in enumerate(identities)}
        def page_href(**changes):
            q={k:v for k,v in request.query_params.items() if k not in ('buka','nilai','posisi_qc')}
            q.update(batas=size,cari=cari);q.update(changes)
            return '/riwayat-qc/'+jenis+'?'+urlencode(q)
        def detail_href(ref,id):
            return '/riwayat-qc/'+jenis+'/'+ref+'?'+urlencode(dict(kembali_qc=page_href(halaman=current,posisi_qc=id)))
        page_data=dict(DL=metadata(request),dl_label='proses' if jenis=='pk-hasil-giling' else 'lot' if jenis=='pk-luar' else 'batch',dl_size=size,dl_page=current,dl_total=total,dl_pages=pages,dl_cari=cari,dl_href=page_href,qc_detail_href=detail_href)
        return select(model.id).where(model.id.in_([row.id for row in identities]))


    def tambah(ref: str, waktu, nomor: int | None, detail: list[tuple[str, str]],
               *, asal: str | None = None, plat: str | None = None, qc_pk=None,
               bacaan_gabah=None):
        kartu = grouped.setdefault(ref, {"ref": ref, "rounds": [],
                                        "asal_set": set(), "plat_set": set(), "log_pk": []})
        if qc_pk is not None:
            kartu["log_pk"].append(qc_pk)
        if asal:
            kartu["asal_set"].add(asal)
        if plat:
            kartu["plat_set"].add(plat)
        kartu["rounds"].append({"waktu": waktu, "nomor": nomor,
                                "detail": detail, "bacaan_gabah": bacaan_gabah,
                                "penilaian": penilaian_dari_log([qc_pk]) if referensi and qc_pk is not None else None})

    catatan_kosong = None
    async with SessionLocal() as db:
        if paged and qc_data is None:
            await db.connection(execution_options={"isolation_level":"REPEATABLE READ"})
        if jenis in ("gabah-basah", "gabah-kering"):
            kondisi = "basah" if jenis == "gabah-basah" else "kering"
            # Batas daftar berlaku pada batch, bukan baris pengukuran. Semua
            # putaran batch terpilih harus tetap ikut ringkasan dan detail.
            batch_terbaru = (select(PurchaseBatch.id)
                .join(PurchaseBatchQc, PurchaseBatchQc.purchase_batch_id == PurchaseBatch.id)
                .join(PurchaseBatchQcSample, PurchaseBatchQcSample.purchase_batch_qc_id == PurchaseBatchQc.id)
                .where(batas_qc(baca_user,PurchaseBatch),PurchaseBatch.kondisi_gabah == kondisi,
                       PurchaseBatch.dibatalkan_pada.is_(None),
                       PurchaseBatch.id.in_(request.state.portal_scope.ids(PurchaseBatch)) if is_customer_read(request) else True)
                .group_by(PurchaseBatch.id))
            if paged:
                batch_terbaru=await pilih_entitas(db,batch_terbaru,PurchaseBatch,PurchaseBatch.kode_batch,
                    PurchaseBatchQcSample.created_at,PurchaseBatchQcSample.id)
            else:
                batch_terbaru=batch_terbaru.order_by(func.max(PurchaseBatchQcSample.created_at).desc(),PurchaseBatch.id.desc()).limit(200)
            hasil = qc_data.hasil if qc_data is not None else (await db.execute(
                select(PurchaseBatch, PurchaseBatchQc, PurchaseBatchQcSample,
                       Supplier.nama_supplier, User.nama)
                .join(PurchaseBatchQc, PurchaseBatchQc.purchase_batch_id == PurchaseBatch.id)
                .join(PurchaseBatchQcSample, PurchaseBatchQcSample.purchase_batch_qc_id == PurchaseBatchQc.id)
                .outerjoin(Supplier, Supplier.id == PurchaseBatch.supplier_id)
                .outerjoin(User, User.id == PurchaseBatchQcSample.input_by)
                .where(batas_qc(baca_user,PurchaseBatch),PurchaseBatch.kondisi_gabah == kondisi,
                       PurchaseBatch.dibatalkan_pada.is_(None),
                       PurchaseBatch.id.in_(request.state.portal_scope.ids(PurchaseBatch)) if is_customer_read(request) else True,
                       PurchaseBatch.kode_batch == referensi if referensi is not None else
                       PurchaseBatch.id.in_(batch_terbaru))
                .order_by(PurchaseBatchQcSample.created_at.desc(),
                          PurchaseBatchQcSample.id.desc())
            )).all()
            from app.services.jasa import nama_pemilik_banyak
            pemilik = qc_data.pemilik if qc_data is not None else await nama_pemilik_banyak(db, {b.jasa_id for b, _, _, _, _ in hasil})
            if referensi and hasil:
                batch, header, *_ = hasil[0]
                # Nilai parent diperbarui layanan catat_qc_gabah dari seluruh
                # bacaan/sak, bukan menghitung ulang angka berformat di layar.
                qc_detail = dict(gudang=await _nama_gudang_qc(db,PurchaseBatch,batch.id), titipan=bool(batch.jasa_id),
                    sumber=f"/barang-masuk/{batch.timbangan_transaksi_id}" if batch.timbangan_transaksi_id else None,
                    air=batch.kadar_air_awal_persen, lamur=header.jumlah_sak_lamur,
                    ditutup=header.ditutup_pada, penutup=None, alasan=None)
                if header.ditutup_pada:
                    from app.models import ActivityLog
                    qc_detail['penutup'] = await db.scalar(select(User.nama).where(User.id == header.ditutup_by))
                    qc_detail['alasan'] = await db.scalar(select(ActivityLog.alasan_perubahan).where(
                        ActivityLog.table_name == 'purchase_batch_qc', ActivityLog.record_id == header.id,
                        ActivityLog.field_name == 'ditutup_pada').order_by(ActivityLog.id.desc()).limit(1))
            for batch, _qc, sample, nama_supplier, pencatat in hasil:
                fields = [("Kadar air", f"{sample.kadar_air_1}% dan {sample.kadar_air_2}%"),
                          ("Biji hijau", sample.biji_hijau.replace("_", " ")),
                          ("Densiti", sample.densiti)]
                if kondisi == "basah":
                    fields.insert(1, ("Lamur", f"{'Ya' if sample.lamur else 'Tidak'} · {sample.jumlah_sak_lamur or 0} sak"))
                fields.append(("Pencatat", pencatat or "Tidak tercatat"))
                tambah(batch.kode_batch, sample.created_at,
                       sample.nomor_sampel, fields,
                       asal=(f"Pemilik jasa: {pemilik[batch.jasa_id]}"
                             if batch.jasa_id in pemilik else
                             f"Supplier: {nama_supplier}" if nama_supplier else None),
                       plat=batch.no_polisi_truk,
                       bacaan_gabah=(sample.kadar_air_1, sample.kadar_air_2))
                # Parent adalah hasil layanan catat_qc_gabah dari KEDUA bacaan
                # seluruh putaran; dipakai juga detail/Stok. Lamur tetap total,
                # sedangkan kondisi kategori tetap tersedia sebagai hasil asli.
                grouped[batch.kode_batch]["rata_gabah"] = dict(
                    air=batch.kadar_air_awal_persen,
                    lamur=_qc.jumlah_sak_lamur if kondisi == "basah" else None)

        elif jenis == "pk-luar":
            from app.models import PkPurchaseQcLog, User
            batch_terbaru = (select(PkPurchaseBatch.id)
                .join(PkPurchaseQcLog,PkPurchaseQcLog.pk_purchase_batch_id==PkPurchaseBatch.id)
                .where(batas_qc(baca_user,PkPurchaseBatch),PkPurchaseBatch.id.in_(request.state.portal_scope.ids(PkPurchaseBatch)) if is_customer_read(request) else True)
                .group_by(PkPurchaseBatch.id))
            if paged:
                batch_terbaru=await pilih_entitas(db,batch_terbaru,PkPurchaseBatch,PkPurchaseBatch.kode_batch,
                    PkPurchaseQcLog.waktu,PkPurchaseQcLog.id)
            else:
                batch_terbaru=batch_terbaru.order_by(func.max(PkPurchaseQcLog.waktu).desc()).limit(200)
            hasil = qc_data.hasil if qc_data is not None else (await db.execute(
                select(PkPurchaseBatch, PkPurchaseQcLog, Supplier.nama_supplier, User.nama)
                .join(PkPurchaseQcLog, PkPurchaseQcLog.pk_purchase_batch_id == PkPurchaseBatch.id)
                .outerjoin(Supplier, Supplier.id == PkPurchaseBatch.supplier_id)
                .outerjoin(User, User.id == PkPurchaseQcLog.input_by)
                .where(batas_qc(baca_user,PkPurchaseBatch),PkPurchaseBatch.id.in_(request.state.portal_scope.ids(PkPurchaseBatch)) if is_customer_read(request) else True,
                       PkPurchaseBatch.kode_batch == referensi if referensi is not None else
                       PkPurchaseQcLog.pk_purchase_batch_id.in_(batch_terbaru))
                .order_by(PkPurchaseQcLog.waktu.desc(), PkPurchaseQcLog.id.desc())
            )).all()
            if referensi:
                if hasil:
                    batch = hasil[0][0]
                    qc_detail = dict(gudang=await _nama_gudang_qc(db,PkPurchaseBatch,batch.id), titipan=bool(batch.jasa_id),
                        sumber=f"/barang-masuk/{batch.timbangan_transaksi_id}" if batch.timbangan_transaksi_id else None)
            from app.services.jasa import nama_pemilik_banyak
            pemilik = qc_data.pemilik if qc_data is not None else await nama_pemilik_banyak(db, {b.jasa_id for b, _, _, _ in hasil})
            putaran_per_batch = {}
            for batch, qc, nama_supplier, pencatat in sorted(hasil, key=lambda x:(x[1].waktu,x[1].id)):
                putaran_per_batch[batch.id] = putaran_per_batch.get(batch.id,0)+1
                values = [("Kadar air",qc.kadar_air,"%"), ("Broken",qc.broken_persen,"%"),
                          ("Penyusutan",qc.susut_persen,"%"), ("Catatan lab",qc.catatan_lab,"")]
                fields = [(label,f"{value}{unit}") for label,value,unit in values if value is not None and value != ""]
                fields.extend(rincian_kualitatif(qc, termasuk_kosong=True))
                fields.append(("Pencatat",pencatat or "Tidak tercatat"))
                if qc.asal_lama:
                    fields.append(("Asal catatan","Hasil QC lama yang masih tersimpan"))
                tambah(batch.kode_batch,qc.waktu,putaran_per_batch[batch.id],fields,
                       asal=(f"Pemilik jasa: {pemilik[batch.jasa_id]}" if batch.jasa_id in pemilik else
                             f"Supplier: {nama_supplier}" if nama_supplier else None),
                       plat=batch.no_polisi_truk, qc_pk=qc)
        elif jenis == "pk-hasil-giling":
            proses_terbaru = (select(MillingProcess.id)
                .join(MillingQcLog,MillingQcLog.milling_process_id==MillingProcess.id)
                .where(batas_qc(baca_user,MillingProcess),MillingProcess.id.in_(request.state.portal_scope.ids(MillingProcess)) if is_customer_read(request) else True)
                .group_by(MillingProcess.id))
            if paged:
                proses_terbaru=await pilih_entitas(db,proses_terbaru,MillingProcess,MillingProcess.kode_proses,
                    MillingQcLog.waktu,MillingQcLog.id)
            else:
                proses_terbaru=proses_terbaru.order_by(func.max(MillingQcLog.waktu).desc()).limit(200)
            hasil = qc_data.hasil if qc_data is not None else (await db.execute(
                select(MillingProcess, MillingQcLog, User.nama)
                .join(MillingQcLog, MillingQcLog.milling_process_id == MillingProcess.id)
                .outerjoin(User, User.id == MillingQcLog.input_by)
                .where(batas_qc(baca_user,MillingProcess),MillingProcess.id.in_(request.state.portal_scope.ids(MillingProcess)) if is_customer_read(request) else True,
                       MillingProcess.kode_proses == referensi if referensi is not None else
                       MillingQcLog.milling_process_id.in_(proses_terbaru))
                .order_by(MillingQcLog.waktu.desc(), MillingQcLog.id.desc())
            )).all()
            if referensi:
                if hasil:
                    process = hasil[0][0]
                    qc_detail = dict(gudang=await _nama_gudang_qc(db,MillingProcess,process.id), titipan=bool(process.jasa_id),
                        sumber=f"/proses-aktif/giling/{process.kode_proses}" if process.status != 'selesai' else f"/riwayat-giling/{process.id}")
            from app.services.jasa import nama_pemilik_banyak
            pemilik = qc_data.pemilik if qc_data is not None else await nama_pemilik_banyak(db, {p.jasa_id for p, _, _ in hasil})
            proses_ids = {p.id for p, _, _ in hasil}
            asal_proses: dict[int, set[str]] = {}
            plat_proses: dict[int, set[str]] = {}
            sumber_langsung = qc_data.sumber_langsung if qc_data is not None else (await db.execute(
                select(MillingProcessSource.milling_process_id,
                       Supplier.nama_supplier, PurchaseBatch.no_polisi_truk)
                .join(PurchaseBatch,
                      PurchaseBatch.id == MillingProcessSource.purchase_batch_id)
                .outerjoin(Supplier, Supplier.id == PurchaseBatch.supplier_id)
                .where(MillingProcessSource.milling_process_id.in_(proses_ids))
            )).all()
            sumber_lot = qc_data.sumber_lot if qc_data is not None else (await db.execute(
                select(MillingProcessSource.milling_process_id,
                       Supplier.nama_supplier, PurchaseBatch.no_polisi_truk)
                .join(DryingLotBatch,
                      DryingLotBatch.drying_lot_id == MillingProcessSource.drying_lot_id)
                .join(PurchaseBatch, PurchaseBatch.id == DryingLotBatch.purchase_batch_id)
                .outerjoin(Supplier, Supplier.id == PurchaseBatch.supplier_id)
                .where(MillingProcessSource.milling_process_id.in_(proses_ids))
            )).all()
            for proc_id, nama_supplier, no_polisi in (*sumber_langsung, *sumber_lot):
                if nama_supplier:
                    asal_proses.setdefault(proc_id, set()).add(f"Supplier: {nama_supplier}")
                if no_polisi:
                    plat_proses.setdefault(proc_id, set()).add(no_polisi)
            putaran_per_proses: dict[int, int] = {}
            for process, qc, pencatat in sorted(hasil, key=lambda pair: (pair[1].waktu, pair[1].id)):
                putaran_per_proses[process.id] = putaran_per_proses.get(process.id, 0) + 1
                fields = [(label, f"{value}{unit}") for label, value, unit in (
                    ("Kadar air", qc.kadar_air, "%"),
                    ("Broken", qc.broken_persen, "%"),
                    ("Susut", qc.susut_persen, "%"),
                    ("Kondisi", qc.kondisi, "")) if value is not None]
                fields.extend(rincian_kualitatif(qc, termasuk_kosong=True))
                if qc.catatan_lab:
                    fields.append(("Catatan lab", qc.catatan_lab))
                fields.append(("Pencatat", pencatat or "Tidak tercatat"))
                asal = ({f"Pemilik jasa: {pemilik[process.jasa_id]}"}
                        if process.jasa_id in pemilik else
                        asal_proses.get(process.id, set()))
                plats = plat_proses.get(process.id, set())
                tambah(process.kode_proses, qc.waktu,
                       putaran_per_proses[process.id], fields,
                       asal=" · ".join(sorted(asal)) or None,
                       plat=" · ".join(sorted(plats)) or None, qc_pk=qc)
        else:
            # Belum ada model/log QC beras hasil sosoh. Jangan menampilkan
            # catatan output sebagai QC karena itu bukan pengukuran mutu.
            catatan_kosong = ("Pencatatan QC beras hasil sosoh belum tersedia. "
                              "Log hasil sosoh yang ada adalah catatan produksi, bukan hasil pengukuran QC.")

    rows = list(grouped.values())
    for kartu in rows:
        log_pk = kartu.pop("log_pk")
        kartu["penilaian"] = penilaian_dari_log(log_pk) if log_pk else None
        if "rata_gabah" in kartu:
            kartu["rata_gabah"]["n_air"] = sum(
                v is not None for r in kartu["rounds"] for v in r["bacaan_gabah"])
        kartu["terakhir"] = max((r["waktu"] for r in kartu["rounds"] if r["waktu"]), default=None)
        kartu["asal"] = " · ".join(sorted(kartu.pop("asal_set"))) or None
        kartu["plat"] = " · ".join(sorted(kartu.pop("plat_set"))) or None
        kartu["rounds"].sort(key=lambda putaran: (
            putaran["nomor"] is None,
            putaran["nomor"] if putaran["nomor"] is not None else 0,
            putaran["waktu"]
        ))
    rows.sort(key=lambda kartu: max(
        (putaran["waktu"] for putaran in kartu["rounds"] if putaran["waktu"]),
        default=None
    ) or 0, reverse=True)

    if referensi is not None:
        if not rows:
            raise HTTPException(404, "Catatan QC untuk batch atau proses ini tidak ditemukan.")
        from app.web.detail_qc import konteks
        return await render_laci(request, "riwayat_qc_detail.html", judul=judul,
                                 k=rows[0], jenis=jenis, penilaian=rows[0]["penilaian"],
                                 qc_detail=qc_detail, **konteks(request, jenis, rows[0]))

    if paged:
        for row in rows:row.update(item_meta[row['ref']])
        rows.sort(key=lambda row:row['rank'])
    return qc_rust.tandai(await render_laci(request, "riwayat_qc.html", judul=judul,
                             rows=rows, catatan_kosong=catatan_kosong,
                             jenis=jenis,**page_data),qc_data,enabled=paged)


async def _gagal_koreksi(request, akun, detail, id_, form, pesan):
    """Render ulang dari POST, tanpa menaruh angka/alasan di URL atau cookie bersama."""
    request.state.koreksi_form = {k: str(v) for k, v in form.multi_items()
                                   if k.startswith("hasil_") or k == "alasan"}
    if "berubah sejak halaman dibuka" in str(pesan):
        pesan = "Catatan berubah sejak formulir dibuka. Bandingkan nilai terbaru, lalu periksa ulang sebelum menyimpan."
    request.state.koreksi_gagal = pesan
    balasan = await detail(id_, request, akun)
    balasan.status_code = 422
    return balasan


@router.get("/koreksi-catatan/{tipe}/{id_}")
async def detail_catatan_penghalang(tipe: str, id_: int, request: Request, akun=Depends(butuh_akun)):
    if not akun.is_admin:
        raise HTTPException(403, "Rincian koreksi hanya untuk Admin ke atas.")
    from app.services.penghalang_koreksi import MODEL, rincian
    from app.models import User, OutgoingItem, OutgoingRecord
    model = MODEL.get(tipe)
    if model is None:
        raise HTTPException(404, "Jenis catatan tidak ditemukan.")
    async with SessionLocal() as db:
        row = await db.get(model, id_)
        if row is None:
            raise HTTPException(404, "Catatan tidak ditemukan.")
        orang = await db.get(User, row.input_by)
        keluar = []
        koreksi_url=None
        if tipe in ('pk-silo','beras-silo','samping-silo','broken-silo') and row.dibatalkan_pada is None:
            from app.services.koreksi_bahan_berjalan import siklus_g2
            usage=await siklus_g2(db,row)
            if usage:
                from app.models import PolishingProcess
                pr=await db.get(PolishingProcess,usage.polishing_process_id)
                if pr.status=='proses':koreksi_url=f'/koreksi-bahan/sosoh/{pr.kode_proses}'
            else:
                prefix={'pk-silo':'','beras-silo':'beras-','samping-silo':'samping-','broken-silo':'broken-'}[tipe]
                koreksi_url=f'/koreksi-bahan/sosoh/catatan-{prefix}{row.id}'
        packing_koreksi = None
        if tipe == "packing":
            from app.services.koreksi_packing import data
            packing_koreksi = await data(db, id_, akun.user)
        return await render_laci(request, "koreksi_catatan.html", packing_koreksi=packing_koreksi, koreksi_url=koreksi_url, catatan=rincian(row, tipe),
            sumber=f"{getattr(row, 'source_type', tipe)} #{getattr(row, 'source_id', None) or getattr(row, 'polishing_process_id', None) or getattr(row, 'pk_gudang2_intake_id', '?')}",
            waktu=row.waktu, pencatat=orang.nama if orang else "Tidak diketahui", keluar=keluar, kembali="/audit")


@router.get('/riwayat-pengeringan/{lot_id}/bobot')
async def formulir_bobot_pengeringan(lot_id: int,request: Request,akun=Depends(butuh_akun)):
    if not is_customer_read(request):
        await _izin_lokasi(akun.user,DryingLot,lot_id)
    from app.services.bobot_pengeringan import konteks
    from app.web.api import _is_jenis_operator
    if is_customer_read(request) or not await _is_jenis_operator(akun.user,"pengeringan"):
        raise HTTPException(403,'Pencatatan bobot pengeringan hanya untuk petugas Gudang 1 yang berhak.')
    async with SessionLocal() as db:
        try:data=(await konteks(db,lot_id=lot_id,user=None if is_customer_read(request) else akun.user))[0]
        except ValueError as e:raise HTTPException(400,str(e))
    from fastapi.encoders import jsonable_encoder
    return await render_laci(request,'bobot_pengeringan.html',d=jsonable_encoder(data))

async def _nama_gudang_qc(db,model,id):
    from app.services.cakupan_fasilitas import lokasi_banyak
    rows=await lokasi_banyak(db,model,[id])
    return rows.get(id,{}).get('gudang_nama','Lokasi belum tercatat')
