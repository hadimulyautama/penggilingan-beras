"""Laporan/ringkasan pembelian gabah untuk pertanyaan pengguna."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import now_local

_HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
_BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt",
          "Nov", "Des"]


def _fmt_tgl(d: date) -> str:
    """Label tanggal: 'Senin, 03 Jul 2026'."""
    return f"{_HARI[d.weekday()]}, {d.day:02d} {_BULAN[d.month - 1]} {d.year}"
from app.models import (
    MillingProcess, MillingProcessVerification, MillingProgressLog, MillingQcLog, OutgoingItem,
    OutgoingRecord, PkPurchaseBatch, PolishingProcess, PurchaseBatch, Supplier,
)

_LABELS = {
    "hari_ini": "hari ini",
    "kemarin": "kemarin",
    "minggu_ini": "minggu ini",
    "bulan_ini": "bulan ini",
    "semua": "keseluruhan",
    "30_hari": "30 hari terakhir",
    "3_bulan": "3 bulan terakhir",
    "tahun_ini": "tahun ini",
    "tahun_lalu": "tahun lalu",
}


def _range(periode: str) -> tuple[date | None, date | None]:
    """Kembalikan (start, end) inklusif. (None, None) berarti semua data."""
    today = now_local().date()
    if periode == "hari_ini":
        return today, today
    if periode == "kemarin":
        y = today - timedelta(days=1)
        return y, y
    if periode == "minggu_ini":
        return today - timedelta(days=today.weekday()), today  # Senin s.d. hari ini
    if periode == "bulan_ini":
        return today.replace(day=1), today
    if periode == "3_bulan":
        bulan = today.year * 12 + today.month - 3
        return date(bulan // 12, bulan % 12 + 1, 1), today
    if periode == "tahun_ini":
        return date(today.year, 1, 1), today
    if periode == "tahun_lalu":
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    if periode == "30_hari":
        return today - timedelta(days=29), today
    return None, None  # semua


def _fmt_kg(kg: float) -> str:
    return f"{kg:,.0f} kg".replace(",", ".")


async def laporan_pembelian_gabah(
    db: AsyncSession, periode: str | None, tanggal: date | None = None,
    sampai: date | None = None
) -> str:
    """Teks laporan pembelian gabah untuk periode/tanggal (default hari_ini)."""
    if tanggal is not None:
        start, end = tanggal, sampai or tanggal
        label = _fmt_tgl(tanggal) if start == end else f"{_fmt_tgl(start)} s/d {_fmt_tgl(end)}"
    else:
        periode = periode if periode in _LABELS else "hari_ini"
        start, end = _range(periode)
        label = _LABELS[periode]

    # ⚠ `jasa_id IS NULL` — BARANG JASA BUKAN PEMBELIAN.
    #
    # INNER JOIN ke `suppliers` sudah membuangnya dengan sendirinya (batch jasa
    # tak punya pemasok), tetapi syaratnya ditulis TERANG-TERANGAN: saringan yang
    # bekerja sebagai efek samping bentuk join adalah saringan yang hilang pada
    # hari seseorang menggantinya jadi `isouter=True` demi memperbaiki hal lain —
    # dan hilangnya tak terlihat, sebab yang berubah cuma angka totalnya.
    #
    # Syarat yang sama dipasang di SELURUH kueri pembelian di berkas ini.
    stmt = select(PurchaseBatch, Supplier.nama_supplier).join(
        Supplier, PurchaseBatch.supplier_id == Supplier.id
    ).where(PurchaseBatch.jasa_id.is_(None))
    if start is not None:
        stmt = stmt.where(
            PurchaseBatch.tanggal_pembelian >= start,
            PurchaseBatch.tanggal_pembelian <= end,
        )
    stmt = stmt.order_by(PurchaseBatch.id)
    rows = (await db.execute(stmt)).all()

    if not rows:
        return f"📊 Tidak ada pembelian gabah {label}."

    total_kg = 0.0
    basah_kg = 0.0
    kering_kg = 0.0
    per_supplier: dict[str, list[float]] = {}  # nama -> [kg, count]
    for batch, nama in rows:
        kg = float(batch.berat_total_kg or 0)
        total_kg += kg
        if batch.kondisi_gabah == "kering":
            kering_kg += kg
        else:
            basah_kg += kg
        agg = per_supplier.setdefault(nama, [0.0, 0])
        agg[0] += kg
        agg[1] += 1

    lines = [
        f"📊 Pembelian gabah {label}:",
        f"• Total: {_fmt_kg(total_kg)} dari {len(rows)} batch",
        f"• Basah: {_fmt_kg(basah_kg)} | Kering: {_fmt_kg(kering_kg)}",
    ]
    lines.append("• Per supplier:")
    for nama, (kg, cnt) in sorted(per_supplier.items(), key=lambda x: -x[1][0]):
        lines.append(f"   - {nama}: {_fmt_kg(kg)} ({cnt} batch)")
    # "belum diverifikasi HARGANYA" ikut dicabut 29 September 2026: verifikasi
    # harga bukan lagi pekerjaan Pos Produksi, jadi menagihnya di layar produksi
    # menagih pekerjaan yang tak punya tombol di sini.
    return "\n".join(lines)


# ─────────────────── Histori produksi (READ-ONLY, tanpa uang) ───────────────
# Jenis output penyosohan yang BUKAN beras (hasil samping) — sisanya = beras.
from app.services.jenis_hasil_samping import adalah_samping


async def laporan_produksi_histori(
    db: AsyncSession, tgl_dari: date, tgl_sampai: date
) -> str:
    """Ringkasan histori produksi atas rentang tanggal (inklusif).

    Merangkum untuk operator (READ-ONLY, TANPA harga/HPP): gabah masuk,
    PK masuk (beli luar), output giling (PK), output penyosohan (beras +
    hasil samping), dan barang keluar. Cocok untuk 'produksi 3 hari lalu',
    'hasil sebulan terakhir', dst.
    """
    if tgl_dari > tgl_sampai:
        tgl_dari, tgl_sampai = tgl_sampai, tgl_dari
    if tgl_dari == tgl_sampai:
        label = _fmt_tgl(tgl_dari)
    else:
        label = f"{_fmt_tgl(tgl_dari)} s/d {_fmt_tgl(tgl_sampai)}"
    lines = [f"📈 Histori produksi {label}:"]

    # 1) Gabah masuk (Gudang 1) — dari pembelian gabah.
    gabah = (
        await db.execute(
            select(PurchaseBatch.berat_total_kg, Supplier.nama_supplier)
            .join(Supplier, PurchaseBatch.supplier_id == Supplier.id)
            .where(
                # Barang jasa bukan pembelian — lihat `laporan_pembelian_gabah`.
                PurchaseBatch.jasa_id.is_(None),
                PurchaseBatch.tanggal_pembelian >= tgl_dari,
                PurchaseBatch.tanggal_pembelian <= tgl_sampai,
            )
        )
    ).all()
    if gabah:
        total = sum(float(kg) for kg, _ in gabah)
        per_sup: dict[str, float] = {}
        for kg, nama in gabah:
            per_sup[nama] = per_sup.get(nama, 0.0) + float(kg)
        top_nama, top_kg = max(per_sup.items(), key=lambda x: x[1])
        lines.append(
            f"🌾 Gabah masuk: {_fmt_kg(total)} · {len(gabah)} batch · "
            f"{len(per_sup)} supplier (teratas {top_nama} {_fmt_kg(top_kg)})"
        )
    else:
        lines.append("🌾 Gabah masuk: tidak ada")

    # 2) PK masuk Gudang 2 — pembelian PK dari luar.
    pk = (
        await db.execute(
            select(PkPurchaseBatch.berat_total_kg, Supplier.nama_supplier)
            .join(Supplier, PkPurchaseBatch.supplier_id == Supplier.id)
            .where(
                PkPurchaseBatch.tanggal_pembelian >= tgl_dari,
                PkPurchaseBatch.tanggal_pembelian <= tgl_sampai,
                # Ditolak = kembali ke truknya, bukan pembelian — lihat
                # catatan yang sama di `beranda._stok_pk`/`layar.py`.
                PkPurchaseBatch.status_batch != "ditolak",
            )
        )
    ).all()
    if pk:
        total = sum(float(kg) for kg, _ in pk)
        per_sup = {}
        for kg, nama in pk:
            per_sup[nama] = per_sup.get(nama, 0.0) + float(kg)
        top_nama, top_kg = max(per_sup.items(), key=lambda x: x[1])
        lines.append(
            f"📦 PK masuk (beli luar): {_fmt_kg(total)} · {len(pk)} batch "
            f"(teratas {top_nama} {_fmt_kg(top_kg)})"
        )
    else:
        lines.append("📦 PK masuk (beli luar): tidak ada")

    # 3) Output giling (Gudang 1) — PK dihasilkan; kumulatif terakhir per proses,
    #    dikaitkan ke tanggal MULAI proses giling.
    proc_mil = (
        await db.execute(
            select(MillingProcess.id).where(
                func.date(MillingProcess.waktu_mulai) >= tgl_dari,
                func.date(MillingProcess.waktu_mulai) <= tgl_sampai,
            )
        )
    ).scalars().all()
    giling_kg = 0.0
    for pid in proc_mil:
        v = (
            await db.execute(
                select(MillingProgressLog.berat_kumulatif_kg)
                .where(MillingProgressLog.milling_process_id == pid)
                .order_by(MillingProgressLog.waktu_update.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if v is not None:
            giling_kg += float(v)
    if proc_mil:
        lines.append(
            f"⚙️ Output giling (PK): {_fmt_kg(giling_kg)} · {len(proc_mil)} proses"
        )
    else:
        lines.append("⚙️ Output giling (PK): tidak ada")

    # 4) Output penyosohan (Gudang 2) — kumulatif terakhir per (proses, jenis),
    #    dikaitkan ke tanggal MULAI proses penyosohan.
    proc_pol = (
        await db.execute(
            select(PolishingProcess.id).where(
                func.date(PolishingProcess.waktu_mulai) >= tgl_dari,
                func.date(PolishingProcess.waktu_mulai) <= tgl_sampai,
            )
        )
    ).scalars().all()
    # Kumulatif per jenis dibaca lewat `stok.output_sosoh` — corong yang SAMA
    # dengan yang dipakai layar Stok Produk. Polanya dulu ditulis di sini
    # sendiri, dan dua pembaca yang masing-masing menyusun aturan "ambil baris
    # terbaru per jenis" akan berselisih pada perubahan berikutnya.
    from app.services.stok import output_sosoh

    beras_kg = 0.0
    samping_kg = 0.0
    for pid in proc_pol:
        for jenis, kg in (await output_sosoh(db, pid)).items():
            if adalah_samping(jenis):
                samping_kg += float(kg)
            else:
                beras_kg += float(kg)
    if proc_pol:
        lines.append(
            f"🏭 Output penyosohan: beras {_fmt_kg(beras_kg)} + samping "
            f"{_fmt_kg(samping_kg)} · {len(proc_pol)} proses"
        )
    else:
        lines.append("🏭 Output penyosohan: tidak ada")

    # 5) Barang keluar / dikirim.
    keluar = (
        await db.execute(
            select(
                func.coalesce(func.sum(OutgoingItem.berat_kg), 0),
                func.count(func.distinct(OutgoingRecord.id)),
            )
            .select_from(OutgoingRecord)
            .join(OutgoingItem, OutgoingItem.outgoing_record_id == OutgoingRecord.id)
            .where(
                OutgoingRecord.tanggal >= tgl_dari,
                OutgoingRecord.tanggal <= tgl_sampai,
            )
        )
    ).one()
    keluar_kg = float(keluar[0])
    keluar_n = int(keluar[1])
    if keluar_n:
        lines.append(f"🚚 Barang keluar: {_fmt_kg(keluar_kg)} · {keluar_n} pengiriman")
    else:
        lines.append("🚚 Barang keluar: tidak ada")

    return "\n".join(lines)


# ─────────────────────────── Detail / telusur ───────────────────────────
# `_rupiah` DIBUANG 29 September 2026 bersama seluruh harga: pemformat mata
# uang yang masih berdiri di modul laporan adalah undangan untuk memakainya
# lagi, dan yang memakainya nanti tak akan membaca sejarah keputusan ini.


# ─────────────────────────── Status berjalan ───────────────────────────
async def status_gudang1(db: AsyncSession) -> str:
    """Gabungan semua proses yang sedang berlangsung di Gudang 1."""
    from app.penggilingan.gudang1.services.drying import dryer_load_kg, laporan_pengeringan
    from app.penggilingan.gudang1.services.milling import laporan_milling
    from app.penggilingan.gudang1.services.silo import laporan_silo
    from app.models import SiloStorage
    from app.services.transfer import laporan_pk_siap_transfer

    # Milling berjalan?
    mill_running = (
        await db.execute(
            select(func.count())
            .select_from(MillingProcess)
            .where(MillingProcess.status == "proses")
        )
    ).scalar_one()
    # Gabah di dryer (menunggu/dikeringkan/didinginkan)?
    in_dryer = await dryer_load_kg(db)
    # Isi silo (lot hasil pengeringan ATAU kering menunggu)?
    silo_isi = (
        await db.execute(
            select(func.count()).select_from(SiloStorage)
            .where(SiloStorage.status == "terisi")
        )
    ).scalar_one()

    # PK yang menumpuk di lantai ITU JUGA keadaan Gudang 1.
    #
    # Dulu tidak dihitung di sini, dan akibatnya persis terbalik dari yang
    # dibutuhkan: begitu giling selesai dan silo kosong, laporan berkata
    # "tidak ada proses saat ini" — padahal belasan ton PK sedang menunggu di
    # lantai. Tumpukan itu menghilang dari layar tepat ketika ia satu-satunya
    # hal yang tersisa untuk dikerjakan.
    from app.penggilingan.gudang1.services.milling import stok_pk_g1
    # `termasuk_jasa=True`: pertanyaan baris ini "apakah Gudang 1 ADA
    # pekerjaannya", bukan "berapa yang pabrik punya". PK pelanggan yang
    # menunggu diambil adalah pekerjaan yang nyata; melewatkannya membuat
    # laporan berbunyi "tidak ada gabah/proses saat ini" sementara belasan ton
    # barang orang berdiri di lantai — persis kerusakan yang catatan di bawah
    # lahir untuk menutupnya.
    pk_menumpuk = await stok_pk_g1(db, termasuk_jasa=True)

    if not mill_running and in_dryer <= 0 and not silo_isi and pk_menumpuk <= 0:
        return (
            "📍 Gudang 1: tidak ada gabah/proses saat ini.\n"
            "(Dryer & silo kosong, tak ada giling aktif, lantai PK kosong.)"
        )

    parts = ["📍 Status Gudang 1:\n"]
    if in_dryer > 0:
        parts.append(await laporan_pengeringan(db))
    if silo_isi:
        parts.append(await laporan_silo(db))
    if mill_running:
        parts.append(await laporan_milling(db))
    # Info tambahan PK menunggu transfer (bila ada).
    trf = await laporan_pk_siap_transfer(db)
    if "Tidak ada" not in trf:
        parts.append(trf)
    return "\n\n".join(parts)


# ─────────────────────────── Pending verifikasi ───────────────────────────
async def pending_verifikasi(db: AsyncSession) -> str:
    """Daftar yang masih perlu diverifikasi staff/admin."""
    lines: list[str] = []

    # ⚠ BLOK "Harga gabah belum diverifikasi" DICABUT 29 September 2026 —
    # keputusan pemilik. Verifikasi harga bukan pekerjaan Pos Produksi, jadi
    # menagihnya di daftar ini menagih pekerjaan yang tak punya tombolnya di
    # sini: yang membacanya akan mencari-cari, lalu berhenti mempercayai
    # seluruh daftarnya.
    #
    # `flag_unverified` sendiri TIDAK disentuh — ia dipakai jalur lain untuk
    # menandai batch yang bobotnya belum final, bukan harganya.

    # 2. Output PK milling (selesai) belum diverifikasi.
    verified_ids = select(MillingProcessVerification.milling_process_id)
    mills = (
        await db.execute(
            select(MillingProcess)
            .where(
                MillingProcess.status == "selesai",
                MillingProcess.id.not_in(verified_ids),
            )
            .order_by(MillingProcess.kode_proses)
        )
    ).scalars().all()
    if mills:
        lines.append(f"\n⚙️ Output PK belum diverifikasi ({len(mills)}):")
        for m in mills[:10]:
            lines.append(f"• {m.kode_proses}")

    # 3. Milling (selesai) belum ada QC.
    qc_ids = select(MillingQcLog.milling_process_id).distinct()
    no_qc = (
        await db.execute(
            select(MillingProcess.kode_proses)
            .where(
                MillingProcess.status == "selesai",
                MillingProcess.id.not_in(qc_ids),
            )
            .order_by(MillingProcess.kode_proses)
        )
    ).scalars().all()
    if no_qc:
        lines.append(f"\n🔬 Milling belum ada QC ({len(no_qc)}):")
        for k in no_qc[:10]:
            lines.append(f"• {k}")

    if not lines:
        return "✅ Tidak ada yang perlu diverifikasi. Semua beres."
    return "📋 Perlu ditindaklanjuti:\n" + "\n".join(lines)

