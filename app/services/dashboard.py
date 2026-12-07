"""Data terpadu untuk dashboard staff produksi (web + Telegram).

Satu sumber data: `dashboard_data(db)` → dict terstruktur. Dirender jadi teks
(bot) atau HTML (web). Menampilkan status operasional live & tugas verifikasi/QC.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
import logging

from app.database import now_local

log = logging.getLogger("dashboard")
from app.models import (
    DryingLot,
    MillingProcess,
    MillingProcessVerification,
    MillingQcLog,
    PurchaseBatch,
    Silo,
    SiloStorage,
    Supplier,
)
from app.penggilingan.gudang1.services.drying import _latest_log
from app.penggilingan.gudang1.services.milling import (
    pk_breakdown_banyak,
    pk_jenis_banyak,
    progress_banyak,
)
from app.penggilingan.gudang1.services.silo import (
    _active_storage,
    _g1_warehouse_id,
    _lot_kg,
    _lot_suppliers,
)


def _jam(now: datetime, dt: datetime | None) -> float | None:
    return (now - dt).total_seconds() / 3600 if dt else None


async def _gabah_hari_ini(db: AsyncSession, today) -> dict:
    """Gabah yang MASUK hari ini — termasuk yang dititipkan, disebut terpisah.

    Pertanyaan baris ini "apa yang turun dari truk hari ini", bukan "apa yang
    pabrik beli", jadi gabah jasa ikut dihitung: menyembunyikannya membuat
    dashboard berselisih dengan jumlah tiket timbang hari itu, dan selisih yang
    tak dijelaskan selalu dicari sebagai kesalahan.

    Tetapi ia DISEBUT TERPISAH (`jasa_kg`, `jasa_batch`), sebab yang membaca
    angka "gabah masuk" sebagian memakainya untuk memperkirakan pembelian — dan
    dua arti dalam satu angka adalah cara tercepat membuat keduanya salah.
    """
    rows = (
        await db.execute(
            select(PurchaseBatch.berat_total_kg, PurchaseBatch.kondisi_gabah,
                   PurchaseBatch.jasa_id)
            .where(PurchaseBatch.tanggal_pembelian == today)
        )
    ).all()
    total = basah = kering = 0.0
    jasa_kg = 0.0
    jasa_batch = 0
    menunggu = 0
    for kg, kondisi, jasa_id in rows:
        if jasa_id is not None:
            jasa_batch += 1
            if kg is not None:
                jasa_kg += float(kg)
        # ── Berat NULL adalah keadaan yang SAH ──
        #
        # Batch yang tiketnya sudah ditautkan tetapi timbangan KEDUA-nya belum
        # turun memang belum punya berat. `float(None)` di sini membuat
        # Beranda kosong DIAM-DIAM dan `/internal/produksi/operasional`
        # menjawab 500 — sehingga briefing Kantor berkata "sistem produksi
        # bermasalah" untuk keadaan yang sebetulnya normal: satu truk sedang
        # di jembatan. Temuan QA X-06.
        if kg is None:
            menunggu += 1
            continue
        kg = float(kg)
        total += kg
        if kondisi == "kering":
            kering += kg
        else:
            basah += kg
    # Yang menunggu disebut TERPISAH, bukan dijumlahkan sebagai nol: nol
    # membuatnya hilang dari pandangan justru saat ia perlu ditindak.
    return {"batch": len(rows), "total_kg": total, "basah_kg": basah,
            "kering_kg": kering, "menunggu_bobot": menunggu,
            "jasa_kg": jasa_kg, "jasa_batch": jasa_batch}


async def _pengeringan_berjalan(db: AsyncSession, now) -> list[dict]:
    lots = (
        await db.execute(
            select(DryingLot).where(DryingLot.status == "proses").order_by(DryingLot.id)
        )
    ).scalars().all()

    bawaan = float(settings.kadar_air_target_persen)
    out = []
    for lot in lots:
        # Target milik LOT lebih dulu — operator menetapkannya sebelum mesin
        # dinyalakan, dan itu yang sesungguhnya dituju muatan ini. Setelan
        # aplikasi hanya nilai bawaan untuk lot lama yang belum punya.
        target = (float(lot.target_kadar_air)
                  if lot.target_kadar_air is not None else bawaan)
        log = await _latest_log(db, lot.id)
        tes = float(log.kadar_air_tes_manual) if log is not None and log.kadar_air_tes_manual is not None else None
        mesin = float(log.kadar_air_indikator) if log is not None and log.kadar_air_indikator is not None else None
        # `kadar_air` dipertahankan untuk pembaca lama (bot, ringkasan teks).
        ka = tes if tes is not None else mesin

        # Titik tolak dan rumusnya dipinjam dari layanan pengeringan — layar
        # Beranda memakai yang sama persis, dan dua salinan rumus yang sama
        # adalah dua angka yang cepat atau lambat berbeda.
        from app.penggilingan.gudang1.services.drying import kadar_air_awal, kemajuan, indikator_mesin_terakhir

        awal = await kadar_air_awal(db, lot.id)
        indikator_progres = await indikator_mesin_terakhir(db, lot.id)
        maju = kemajuan(awal, indikator_progres, target)

        out.append({
            "kode": lot.kode_lot,
            "kadar_air": ka,
            "tes": tes,
            "mesin": mesin,
            "awal": awal,
            "target": target,
            "maju": maju,
            "indikator_progres": indikator_progres,
            "jam": _jam(now, lot.waktu_mulai_pengeringan),
            "suppliers": await _lot_suppliers(db, lot.id),
            "kg": await _lot_kg(db, lot.id),
        })
    return out


async def _silo_status(db: AsyncSession) -> list[dict]:
    wid = await _g1_warehouse_id(db)
    silos = (
        await db.execute(
            select(Silo).where(Silo.warehouse_id == wid, Silo.aktif.is_(True)).order_by(Silo.nama_silo)
        )
    ).scalars().all()
    out = []
    for silo in silos:
        st = await _active_storage(db, silo.id)
        item = {
            "nama": silo.nama_silo.replace("Silo ", ""),
            "kapasitas_ton": float(silo.kapasitas_ton) if silo.kapasitas_ton is not None else None,
            "terisi": st is not None,
            "isi": None, "suppliers": [], "kg": 0.0,
        }
        if st is not None:
            if st.drying_lot_id:
                lot = await db.get(DryingLot, st.drying_lot_id)
                item["isi"] = lot.kode_lot if lot else "lot"
                item["suppliers"] = await _lot_suppliers(db, st.drying_lot_id)
                item["kg"] = await _lot_kg(db, st.drying_lot_id)
            elif st.purchase_batch_id:
                b = await db.get(PurchaseBatch, st.purchase_batch_id)
                sup = await db.get(Supplier, b.supplier_id) if b else None
                item["isi"] = b.kode_batch if b else "batch"
                item["suppliers"] = [sup.nama_supplier] if sup else []
                item["kg"] = float(b.berat_total_kg or 0) if b else 0.0
        out.append(item)
    return out


async def _giling_berjalan(db: AsyncSession, now) -> list[dict]:
    procs = (
        await db.execute(
            select(MillingProcess).where(MillingProcess.status == "proses").order_by(MillingProcess.id)
        )
    ).scalars().all()
    # Dua pertanyaan untuk SELURUH proses sekaligus, bukan dua kueri per
    # proses. Lihat `milling.pk_jenis_banyak` untuk sebabnya.
    prog = await progress_banyak(db, [p.id for p in procs])
    jenis = await pk_jenis_banyak(db, procs)
    return [{
        "kode": proc.kode_proses,
        "pk_kg": prog.get(proc.id),
        "jenis": jenis.get(proc.id),
        "jam": _jam(now, proc.waktu_mulai),
    } for proc in procs]


async def _stok_pk(db: AsyncSession) -> dict:
    """PK siap kirim, per proses giling.

    Dulu: SELURUH proses giling dibaca tanpa saringan apa pun, lalu empat
    kueri dikeluarkan untuk masing-masing di dalam gelung. Dengan data
    setahun itu ribuan kueri untuk menghitung stok yang isinya belasan baris —
    dan hampir semuanya menjawab "tersedia 0" untuk proses yang sudah lama
    habis terkirim. Temuan QA P-S-02.

    Sekarang: satu kueri untuk daftar prosesnya, lalu tujuh kueri untuk
    seluruh sisanya, berapa pun banyak prosesnya.
    """
    # ⚠ `jasa_id IS NULL`: "PK siap kirim" adalah stok PABRIK. PK pelanggan
    # tidak siap dikirim ke mana pun selain kembali ke pemiliknya, dan kartu yang
    # menjumlahkannya ke sini mengajari pembacanya memperlakukan barang orang
    # lain sebagai persediaan.
    #
    # ⚠⚠ TETAPI IA TETAP DIDAFTAR, terpisah dan bernama. Laporan lapangan 2
    # Oktober 2026: papan ini dan Beranda sama-sama menyebut PK = 0 sementara
    # tujuh ton barang pelanggan berdiri di lantai Gudang 1 — lalu orang
    # menyimpulkan tak ada apa-apa untuk dipindahkan. Menyaring tanpa
    # menyebutkan sama buruknya dengan menjumlahkan.
    from app.services.jasa import nama_pemilik_banyak

    semua = (
        await db.execute(select(MillingProcess)
                         .order_by(MillingProcess.kode_proses))
    ).scalars().all()
    procs = [p for p in semua if p.jasa_id is None]
    procs_jasa = [p for p in semua if p.jasa_id is not None]
    rincian = await pk_breakdown_banyak(db, [p.id for p in semua])
    # Jenis PK hanya dicari untuk proses yang MASIH punya stok — itu pekerjaan
    # paling mahal di sini, dan proses yang stoknya nol tak muncul di layar
    # mana pun.
    punya = [p for p in procs if rincian[p.id].tersedia > 0]
    peta_jenis = await pk_jenis_banyak(db, punya)

    total = 0.0
    per_jenis: dict[str, float] = {}
    per_proses = []
    for proc in punya:
        bd = rincian[proc.id]
        jenis = peta_jenis.get(proc.id) or "?"
        total += bd.tersedia
        per_jenis[jenis] = per_jenis.get(jenis, 0.0) + bd.tersedia
        hari = None
        if proc.waktu_selesai or proc.waktu_mulai:
            sejak = proc.waktu_selesai or proc.waktu_mulai
            hari = (now_local() - sejak).total_seconds() / 86400
        per_proses.append({"kode": proc.kode_proses, "jenis": jenis,
                           "kg": bd.tersedia, "hari": hari})
    # Yang paling lama menumpuk disebut lebih dulu: itulah yang harus dikirim
    # duluan, dan urutan daftar adalah cara termurah mengatakannya.
    per_proses.sort(key=lambda p: (p["hari"] is None, -(p["hari"] or 0)))

    # Titipan: cukup totalnya dan KODE PESANANNYA. Rinciannya per jenis tidak
    # disusun — yang diputuskan atas PK jasa bukan "dijual ke siapa" melainkan
    # "disosoh atau dikembalikan", dan jawabannya ada di layar Jasa. Kodenya ada
    # supaya orang bisa mencarinya di sana.
    jasa_punya = [p for p in procs_jasa if rincian[p.id].tersedia > 0]
    # Lewat `jasa.nama_pemilik_banyak` — satu kueri, dan satu TEMPAT. Berkas
    # ini sempat punya `_kode_jasa` sendiri yang berarti hal yang sama persis;
    # dua penyusun "JAS-… Nama" akan menulis namanya dengan dua cara begitu
    # salah satunya disentuh, dan yang membacanya mengira itu dua pesanan.
    kode_jasa = await nama_pemilik_banyak(db, {p.jasa_id for p in jasa_punya})
    return {"total": total, "per_jenis": per_jenis, "per_proses": per_proses,
            "maks": settings.g1_pk_tumpukan_maks_kg,
            "jasa_total": sum(rincian[p.id].tersedia for p in jasa_punya),
            "jasa_proses": [{"kode": p.kode_proses,
                             "jasa": kode_jasa.get(p.jasa_id, "?"),
                             "kg": rincian[p.id].tersedia}
                            for p in jasa_punya]}


async def _tugas(db: AsyncSession) -> dict:
    # Verifikasi harga: batch belum diverifikasi.
    vh_rows = (
        await db.execute(
            select(PurchaseBatch, Supplier.nama_supplier)
            .join(Supplier, Supplier.id == PurchaseBatch.supplier_id)
            .where(PurchaseBatch.flag_unverified.is_(True))
            .order_by(PurchaseBatch.id)
        )
    ).all()
    verifikasi_harga = [
        {"kode": b.kode_batch, "supplier": nama, "kg": float(b.berat_total_kg or 0)}
        for b, nama in vh_rows
    ]

    # Milling selesai: butuh QC dan/atau verifikasi output.
    selesai = (
        await db.execute(
            select(MillingProcess).where(MillingProcess.status == "selesai").order_by(MillingProcess.id)
        )
    ).scalars().all()
    # Dua pertanyaan, dua kueri — bukan dua kueri PER PROSES. Daftar ini
    # memuat seluruh giling yang pernah selesai, jadi dengan data setahun
    # gelung lamanya sendirian mengeluarkan ribuan kueri. Temuan QA P-S-02.
    ids = [p.id for p in selesai]
    sudah_qc = set((await db.execute(
        select(MillingQcLog.milling_process_id)
        .where(MillingQcLog.milling_process_id.in_(ids))
        .group_by(MillingQcLog.milling_process_id)
    )).scalars()) if ids else set()
    sudah_verif = set((await db.execute(
        select(MillingProcessVerification.milling_process_id)
        .where(MillingProcessVerification.milling_process_id.in_(ids),
               MillingProcessVerification.berat_output_final_kg.isnot(None))
    )).scalars()) if ids else set()

    qc_output = [{"kode": p.kode_proses} for p in selesai if p.id not in sudah_qc]
    verifikasi_output = [{"kode": p.kode_proses} for p in selesai
                         if p.id not in sudah_verif]
    return {
        "verifikasi_harga": verifikasi_harga,
        "qc_output": qc_output,
        "verifikasi_output": verifikasi_output,
    }










async def _berhenti_hari_ini(db: AsyncSession, now) -> dict:
    from datetime import time as _time

    from app.penggilingan.gudang1.services.jeda import rekap_berhenti

    pagi = datetime.combine(now.date(), _time.min, tzinfo=now.tzinfo)
    rekap = await rekap_berhenti(db, sejak=pagi, sampai=now)
    return {
        "total_jam": sum(b.detik for b in rekap) / 3600,
        "per_sebab": [{"sebab": b.sebab, "jam": b.detik / 3600, "kali": b.kali}
                      for b in rekap],
    }


async def _aman(nama: str, coro, bawaan):
    """Jalankan satu bagian dashboard; kegagalannya tak menjatuhkan sisanya.

    Sebelum ini seluruh halaman disusun dalam satu ekspresi, jadi satu galat
    di satu bagian mengosongkan SEMUANYA — dan diam-diam: Beranda tampil
    kosong tanpa menyebutkan ada yang gagal, sementara `/internal` menjawab
    500 sehingga briefing Kantor berkata "sistem produksi bermasalah".

    Bagian yang gagal mengembalikan bawaannya dan MENYEBUTKAN dirinya di
    `galat`, supaya yang hilang terlihat sebagai bagian yang hilang — bukan
    sebagai pabrik yang tak bekerja.
    """
    try:
        return await coro, None
    except Exception as e:  # noqa: BLE001
        log.exception("Bagian dashboard '%s' gagal", nama)
        return bawaan, f"{nama}: {type(e).__name__}"


async def ringkasan_beranda(db: AsyncSession) -> dict:
    """Hanya angka yang tampil di petak; rincian ada pada daftar pekerjaan.

    Beranda tidak memakai nama pemasok per silo, riwayat KA per dryer,
    rincian QC, lama jeda, atau tugas dashboard Kantor. Menghitung semuanya
    lalu membuang hasilnya mengulang sebagian besar pekerjaan layar lain.
    """
    from app.models import Warehouse
    from app.penggilingan.gudang1.services.milling import stok_pk_g1_pemilik

    pengeringan, giling = (await db.execute(select(
        select(func.count(DryingLot.id)).where(DryingLot.status == "proses").scalar_subquery(),
        select(func.count(MillingProcess.id)).where(MillingProcess.status == "proses").scalar_subquery(),
    ))).one()
    isi = select(SiloStorage.id).where(
        SiloStorage.silo_id == Silo.id, SiloStorage.status == "terisi").exists()
    silo = (await db.execute(select(Silo.id, isi.label("terisi"))
        .join(Warehouse, Warehouse.id == Silo.warehouse_id)
        .where(Warehouse.kode_fungsi == "g1", Warehouse.aktif.is_(True), Silo.aktif.is_(True))
        .order_by(Silo.nama_silo))).all()
    pabrik, jasa = await stok_pk_g1_pemilik(db)
    return {
        "gabah_hari_ini": await _gabah_hari_ini(db, now_local().date()),
        "pengeringan_n": pengeringan, "giling_n": giling,
        "silo": [{"terisi": bool(s.terisi)} for s in silo],
        "stok_pk": {"total": pabrik, "jasa_total": jasa,
                    "maks": settings.g1_pk_tumpukan_maks_kg},
    }


async def dashboard_data(db: AsyncSession) -> dict:
    """Snapshot terstruktur untuk dashboard staff produksi."""
    now = now_local()
    today = now.date()
    galat: list[str] = []

    async def ambil(nama, coro, bawaan):
        nilai, pesan = await _aman(nama, coro, bawaan)
        if pesan:
            galat.append(pesan)
        return nilai

    operasional = {
        "gabah_hari_ini": await ambil(
            "gabah hari ini", _gabah_hari_ini(db, today),
            {"batch": 0, "total_kg": 0.0, "basah_kg": 0.0, "kering_kg": 0.0,
             "menunggu_bobot": 0}),
        "pengeringan": await ambil("pengeringan", _pengeringan_berjalan(db, now), []),
        "silo": await ambil("silo", _silo_status(db), []),
        "giling": await ambil("giling", _giling_berjalan(db, now), []),
        "stok_pk": await ambil("stok PK", _stok_pk(db), []),
        # Berapa lama pabrik BERHENTI hari ini, dijumlah per sebab.
        # Satu-satunya angka di dashboard ini yang bisa langsung diperbaiki
        # besok — dan ia hanya ada karena tiap jeda mencatat sebabnya, bukan
        # cuma mencatat bahwa berhenti.
        "berhenti": await ambil("berhenti", _berhenti_hari_ini(db, now), []),
    }
    return {
        "generated_at": now,
        "operasional": operasional,
        "tugas": await ambil("tugas", _tugas(db), []),
        # Kosong = semua bagian berhasil. Disebutkan apa adanya supaya
        # pembacanya tahu angka mana yang sedang tak bisa dipercaya.
        "galat": galat,
    }
