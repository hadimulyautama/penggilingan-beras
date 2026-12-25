"""Undo tindakan terakhir — berbasis activity_logs.

v1: mendukung operasi PENGERINGAN (bentuk lot, gabung, kadar air, pendinginan,
selesai) + pembelian. Silo & milling menyusul. Admin bisa membatasi 'undo
terakhir oleh siapa' (operator gudang 1/2, staff, nama, atau semua).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from hmu_identitas import peran as _P

from app.models import (
    ActivityLog,
    DryingCoolingLog,
    DryingLot,
    DryingLotBatch,
    DryingMoistureLog,
    InternalTransfer,
    MillingProcess,
    MillingProcessVerification,
    MillingProgressLog,
    MillingQcLog,
    PkGudang2Intake,
    PkPurchaseBatch,
    PkPurchaseVerification,
    PurchaseBatch,
    PurchaseBatchVerification,
    Silo,
    SiloMovingLog,
    SiloStorage,
    User,
)
from app.services.activity_log import log_activity
from app.database import now_local
from app.services.penerimaan_produk import AKSI_MANUAL

# Tabel yang tindakannya bisa di-undo.
_UNDOABLE = {
    "drying_lots", "drying_moisture_logs", "drying_cooling_logs", "purchase_batches",
    "silo_storage", "milling_process", "internal_transfers", "milling_qc_logs",
    "milling_process_verifications", "milling_progress_logs", "silo_moving_logs",
    "pk_purchase_batches", "pk_purchase_verifications", "pk_purchase_qc_logs", "pk_gudang2_intakes",
    "pk_tumpukan_to_silo", "beras_ke_silo",
    # Hasil penyosohan bisa dibatalkan SEJAK 28 September 2026, dan itu bukan
    # kenyamanan melainkan syarat: angkanya berubah dari kumulatif jadi
    # per-prosesan (migrasi 0060). Kumulatif TAHAN salah ketik — ketik ulang,
    # nilai terakhir menang. Entri yang bertambah tidak: satu ketukan ganda
    # menambah dua kali tanpa terlihat, dan angka salah tak bisa dibetulkan
    # dengan mengetik ulang. Ia harus bisa dicabut.
    "polishing_output_logs", "jeda_catatan",
    # Penutupan silo penyosohan bisa dibatalkan SEJAK 28 September 2026, atas
    # laporan operator: satu ketukan tak sengaja pada "selesai penyosohan"
    # sampai hari itu tak punya jalan kembali sama sekali. Yang dibatalkan
    # baris PEMAKAIAN SILO, bukan barisan prosesnya — lihat
    # `_undo_tutup_silo_sosoh`.
    "polishing_silo_usage",
    # Rantai barang keluar bisa dibatalkan SEJAK 29 September 2026, dan ia
    # masuk belakangan bukan karena lupa: rantainya sendiri baru lahir sehari
    # sebelumnya. Yang membuatnya WAJIB adalah bentuk rantainya — `batalkan`
    # menolak yang sudah dimuat (benar: barangnya di atas truk), jadi tanpa
    # pembatalan input terakhir seluruh langkah sesudah "perintah" tak punya
    # jalan kembali sama sekali. Operator yang salah menekan "dimuat" atas dua
    # ratus karung akan mengurangi stok yang tak pernah keluar, dan tak ada
    # layar mana pun yang bisa membetulkannya.
    #
    # Empat langkahnya sama-sama UPDATE pada tabel ini, jadi yang memilih
    # penangan WAJIB tagnya — lihat `_undo_barang_keluar`.
    "outgoing_records",
}


def bisa_dibatalkan(log: ActivityLog) -> bool:
    """Ada penangannya? Tabel stok barang jadi TIDAK masuk `_UNDOABLE`: hanya
    baris dari penerimaan manual yang punya jalan kembali, bukan packing atau
    penerimaan bertiket yang menulis ke tabel yang sama."""
    return log.table_name in _UNDOABLE or log.aksi in ("akhiri_penyosohan", AKSI_MANUAL)

#: Label ramah per tabel — untuk pesan "belum bisa di-undo" MAUPUN untuk
#: memberitahu apa yang akan dibatalkan sebelum tombolnya ditekan.
#:
#: Mencakup tabel yang didukung dan yang tidak. Dulu hanya yang tidak
#: didukung, karena satu-satunya tempat label dipakai adalah pesan penolakan;
#: sejak ada pratinjau, yang didukung justru yang paling sering ditampilkan.
#: Lewat ini, tindakan tak bisa dibatalkan lagi — lihat `undo_last`.
BATAS_UNDO = timedelta(hours=48)

_TABLE_LABEL = {
    "hmu_companies": "master perusahaan",
    "hmu_factory_sites": "lokasi pabrik",
    "hmu_warehouse_sites": "penetapan gudang",
    "hmu_company_memberships": "keanggotaan perusahaan",
    "pk_penyesuaian_stok": "penyesuaian stok PK lama",
    # Bisa dibatalkan
    "drying_lots": "lot pengeringan",
    "drying_moisture_logs": "catatan kadar air",
    "drying_cooling_logs": "catatan pendinginan",
    "purchase_batches": "gabah masuk",
    "silo_storage": "isi silo",
    "milling_process": "proses giling",
    "internal_transfers": "pemindahan PK",
    # Bukan tabel yang bisa di-undo: ia muncul di sini karena kabar rantai
    # permintaan menyebutnya sebagai `table_name`, dan pratinjau undo
    # menampilkan tindakan terakhir APA PUN tabelnya. Tanpa label, layar akan
    # berbunyi "permintaan_pk" — kalimat yang tak menolong pembacanya.
    "permintaan_pk": "permintaan lot PK",
    "milling_qc_logs": "QC giling",
    "milling_process_verifications": "verifikasi output giling",
    "milling_progress_logs": "hasil giling",
    "silo_moving_logs": "pemindahan silo",
    "pk_purchase_batches": "PK luar masuk",
    "pk_purchase_verifications": "verifikasi harga PK luar",
    "pk_purchase_qc_logs": "QC PK luar",
    # Bukan tabel yang bisa di-undo: penolakan PK luar tidak pernah jadi
    # stok, jadi tak ada apa pun untuk dibatalkan (`create_pk_rejection_dari_
    # timbang` tak lewat jalur peristiwa). Ia di sini karena pratinjau undo
    # menampilkan tindakan terakhir APA PUN tabelnya.
    "pk_rejections": "penolakan PK luar",
    "pk_gudang2_intakes": "PK masuk Gudang 2",
    "pk_tumpukan_to_silo": "PK tumpukan ke silo",
    "polishing_silo_usage": "selesai penyosohan (silo)",
    "polishing_output_logs": "hasil penyosohan",
    "polishing_process": "proses penyosohan",
    # Bukan tabel yang bisa di-undo: penutupan & pembatalan pesanan jasa punya
    # penjaganya sendiri (aturan "selesai", dan "belum pernah menerima
    # barang"). Ia di sini karena pratinjau undo menampilkan tindakan terakhir
    # APA PUN tabelnya — dan layar yang berbunyi "jasa · status=selesai" tak
    # menolong siapa pun yang membacanya.
    "jasa": "pesanan jasa",
    # Belum bisa dibatalkan
    # Jeda tidak dibatalkan lewat undo: yang benar bukan menghapus catatan
    # berhentinya melainkan MELANJUTKAN prosesnya, dan itu punya aksinya
    # sendiri. Berhenti yang dihapus membuat jam berjalan ikut berbohong.
    "jeda_proses": "proses berhenti sementara",
    "jeda_catatan": "kejadian jeda proses",
    # Setelan tidak dibatalkan lewat undo: yang benar adalah mengubahnya
    # kembali di layar Pengaturan, dan itu meninggalkan jejaknya sendiri.
    "setelan_pabrik": "setelan pabrik",
    # Pengelolaan akun juga tak dibatalkan lewat undo — membatalkan "reset
    # sandi" berarti mengembalikan sandi yang sudah tidak berlaku. Labelnya
    # tetap ada karena jejaknya MUNCUL di layar List audit, dan baris yang
    # berbunyi "produksi_akun" di sana tak menolong siapa pun.
    "produksi_akun": "akun & login",
    "polishing_process": "penyosohan", "polishing_output_logs": "hasil penyosohan",
    "polishing_silo_usage": "penyosohan", "finished_goods": "stok barang jadi",
    "packaging_stock": "stok kemasan", "beras_stock": "stok beras",
    "packaging_purchases": "pembelian karung",
    "outgoing_records": "barang keluar",
    "byproduct_prices": "harga hasil samping",
    "purchase_batch_verifications": "verifikasi harga gabah",
    "purchase_batch_qc": "penutupan QC gabah",
    "finished_goods_stock": "stok barang jadi",
    "byproduct_stock": "stok hasil samping",
    # Pembebasan silo per-silo (`tutup_silo_giling`, 5 Oktober 2026) belum
    # bisa dibatalkan lewat undo — bentuknya BEDA dari `tutup_silo_sosoh`
    # Gudang 2 (satu baris per silo): satu pembebasan di sini menutup
    # BANYAK baris sumber sekaligus, dan sisa yang diketik dibagi antar
    # baris itu (lihat docstring fungsinya) — membatalkannya berarti
    # menyusun ulang pembagian itu dengan benar, bukan sekadar membuka satu
    # baris. Labelnya tetap ada karena jejaknya MUNCUL di List audit.
    "milling_process_sources": "bahan giling (per silo)",
    # Pemindahan broken ke silo (`pindah_broken_ke_silo`, 6 Oktober 2026) juga
    # belum bisa dibatalkan lewat undo — sengaja tak dibangun di jalur
    # peristiwa (owner tak memintanya), sama seperti `tutup_silo_giling`.
    # Labelnya tetap ada karena jejaknya MUNCUL di List audit.
    "broken_ke_silo": "broken dipindah ke silo",
    # Gabah kering dikemas & ditimbang (pesan kerja 7 Oktober 2026 butir 6,
    # migrasi 0077) juga belum lewat jalur peristiwa — sama alasannya dengan
    # `broken_ke_silo`. Labelnya tetap ada karena jejaknya MUNCUL di List audit.
    "gabah_kering_lots": "gabah kering dikemas",
    "gabah_kering_bongkar": "gabah kering dibongkar ke silo",
    # Beras masuk silo bisa dibatalkan sejak 17 Oktober 2026. Input baru
    # menyimpan sumber FIFO dan stok yang dikurangi untuk jalan kembalinya.
    "beras_ke_silo": "beras dipindah ke silo",
    "hasil_samping_ke_silo": "hasil samping dipindah ke silo",
}


def label_tabel(nama: str) -> str:
    return _TABLE_LABEL.get(nama, nama)


class UndoError(Exception):
    """Kesalahan undo dengan pesan siap-tampil (args[0])."""


# ─────────────────────── Cakupan: catatan siapa, di gudang mana ───────────────────────
_SCOPE_LABEL = {
    "operator_gudang1": "operator Gudang 1",
    "operator_gudang2": "operator Gudang 2",
    "semua": "semua",
}
_SCOPE_GUDANG = {"operator_gudang1": _P.G1, "operator_gudang2": _P.G2}


@dataclass(frozen=True)
class Cakupan:
    """Catatan mana yang boleh dibatalkan: oleh siapa, dan di gudang mana.

    Dua saringan yang berdiri sendiri. `actor_ids` menyaring PENCATATNYA
    (None = siapa pun); `gudang` menyaring CATATANNYA lewat
    `activity_logs.gudang` (None = gudang mana pun).

    Dulu keduanya ditumpuk pada satu daftar orang: "operator Gudang 1" =
    operator yang HARI INI berprofil Gudang 1. Sejak operator boleh berpindah
    gudang untuk saling menggantikan, daftar itu berubah surut — pada hari
    Rusdi menggantikan rekannya di Gudang 2, cakupan "operator Gudang 1"
    berhenti mengenai catatan lamanya, dan cakupan "operator Gudang 2" ikut
    menyapu seluruh pekerjaannya di Gudang 1. Temuan QA P4-02.

    Sekarang "operator Gudang 1" berarti: dicatat oleh SEORANG OPERATOR (siapa
    pun, di gudang mana pun ia berprofil hari ini) dan catatannya MILIK
    Gudang 1. Catatan yang gudangnya tak diketahui tak pernah tersapu.
    """

    actor_ids: list[int] | None
    gudang: str | None = None
    label: str | None = None


async def cakupan(
    db: AsyncSession, *, scope: str | None, nama: str | None, self_id: int,
) -> Cakupan:
    """Terjemahkan pilihan di layar ('saya', 'operator_gudang1', nama, …)."""
    if nama:
        ids = (
            await db.execute(
                select(User.id).where(func.lower(User.nama).like(f"%{nama.lower()}%"))
            )
        ).scalars().all()
        if not ids:
            raise UndoError(f"Pengguna '{nama}' tidak ditemukan.")
        return Cakupan(list(ids), label=f"'{nama}'")
    if scope in (None, "saya"):
        return Cakupan([self_id])
    if scope == "semua":
        return Cakupan(None, label="semua")
    q = select(User.id)
    if scope.startswith("operator"):
        # Semua operator — gudang tempat ia berprofil hari ini BUKAN saringan;
        # gudang catatannya yang menyaring, lewat `Cakupan.gudang`.
        q = q.where(User.role == _P.OPERATOR)
    ids = (await db.execute(q)).scalars().all()
    return Cakupan(list(ids), gudang=_SCOPE_GUDANG.get(scope),
                   label=_SCOPE_LABEL.get(scope, scope))


# ─────────────────────────── Reversal ───────────────────────────
async def _lot_or_error(db: AsyncSession, lot_id: int) -> DryingLot:
    lot = await db.get(DryingLot, lot_id)
    if lot is None:
        raise UndoError("Lot sudah tidak ada (mungkin sudah dibatalkan).")
    return lot


async def _guard_lot_belum_lanjut(db: AsyncSession, lot_id: int, kode: str) -> None:
    in_silo = (
        await db.execute(select(SiloStorage.id).where(SiloStorage.drying_lot_id == lot_id))
    ).first()
    if in_silo:
        raise UndoError(f"Lot {kode} sudah masuk silo — tidak bisa dibatalkan.")
    milled = (
        await db.execute(select(MillingProcess.id).where(MillingProcess.drying_lot_id == lot_id))
    ).first()
    if milled:
        raise UndoError(f"Lot {kode} sudah digiling — tidak bisa dibatalkan.")


async def _undo_lot_create(db: AsyncSession, lot_id: int) -> str:
    lot = await _lot_or_error(db, lot_id)
    if lot.status != "proses":
        raise UndoError(f"Lot {lot.kode_lot} sudah {lot.status} — tidak bisa dibatalkan.")
    await _guard_lot_belum_lanjut(db, lot_id, lot.kode_lot)
    bids = (
        await db.execute(
            select(DryingLotBatch.purchase_batch_id).where(DryingLotBatch.drying_lot_id == lot_id)
        )
    ).scalars().all()
    for bid in bids:
        b = await db.get(PurchaseBatch, bid)
        if b:
            b.status_batch = "baru"
    # Bersihkan referensi sebelum hapus lot.
    await db.execute(delete(DryingLotBatch).where(DryingLotBatch.drying_lot_id == lot_id))
    await db.execute(delete(DryingMoistureLog).where(DryingMoistureLog.drying_lot_id == lot_id))
    await db.execute(delete(DryingCoolingLog).where(DryingCoolingLog.drying_lot_id == lot_id))
    await db.execute(delete(SiloMovingLog).where(SiloMovingLog.drying_lot_id == lot_id))
    kode = lot.kode_lot
    await db.delete(lot)
    return f"✓ Dibatalkan: pembentukan lot {kode} — {len(bids)} batch kembali ke 'baru'."


async def _undo_lot_merge(db: AsyncSession, lot_id: int, new_value: str | None) -> str:
    lot = await _lot_or_error(db, lot_id)
    if lot.status != "proses":
        raise UndoError(f"Lot {lot.kode_lot} sudah {lot.status} — tidak bisa dibatalkan.")
    m = re.search(r"\+(\d+)\s*batch", new_value or "")
    n = int(m.group(1)) if m else 1
    rows = (
        await db.execute(
            select(DryingLotBatch)
            .where(DryingLotBatch.drying_lot_id == lot_id)
            .order_by(DryingLotBatch.id.desc())
            .limit(n)
        )
    ).scalars().all()
    kodes: list[str] = []
    for r in rows:
        b = await db.get(PurchaseBatch, r.purchase_batch_id)
        if b:
            b.status_batch = "baru"
            kodes.append(b.kode_batch)
        await db.delete(r)
    return f"✓ Dibatalkan: penggabungan {len(rows)} batch ke {lot.kode_lot} ({', '.join(kodes)} kembali ke 'baru')."


async def _undo_finish_drying(db: AsyncSession, lot_id: int) -> str:
    lot = await _lot_or_error(db, lot_id)
    if lot.status != "selesai":
        raise UndoError(f"Lot {lot.kode_lot} tidak dalam status selesai.")
    await _guard_lot_belum_lanjut(db, lot_id, lot.kode_lot)
    from app.models import JedaProses
    jeda = await db.scalar(select(JedaProses).where(
        JedaProses.drying_lot_id == lot.id,
        JedaProses.selesai == lot.waktu_selesai_pengeringan,
        JedaProses.dibatalkan_pada.is_(None))) if lot.waktu_selesai_pengeringan else None
    if jeda:
        from app.penggilingan.gudang1.services.jeda import batalkan_akhir_proses
        await batalkan_akhir_proses(db, jeda)
    lot.status = "proses"
    lot.waktu_selesai_pengeringan = None
    return f"✓ Dibatalkan: penandaan selesai {lot.kode_lot} (kembali 'proses')."


async def _undo_last_moisture(db: AsyncSession, lot_id: int) -> str:
    log = (
        await db.execute(
            select(DryingMoistureLog)
            .where(DryingMoistureLog.drying_lot_id == lot_id)
            .order_by(DryingMoistureLog.waktu_update.desc())
            .limit(1)
        )
    ).scalars().first()
    if log is None:
        raise UndoError("Tidak ada log kadar air untuk dibatalkan.")
    lot = await db.get(DryingLot, lot_id)
    await db.delete(log)
    return f"✓ Dibatalkan: log kadar air terakhir {lot.kode_lot if lot else ''}.".strip()


async def _undo_last_cooling(db: AsyncSession, lot_id: int) -> str:
    log = (
        await db.execute(
            select(DryingCoolingLog)
            .where(DryingCoolingLog.drying_lot_id == lot_id)
            .order_by(DryingCoolingLog.waktu.desc())
            .limit(1)
        )
    ).scalars().first()
    if log is None:
        raise UndoError("Tidak ada log pendinginan untuk dibatalkan.")
    lot = await db.get(DryingLot, lot_id)
    await db.delete(log)
    return f"✓ Dibatalkan: log pendinginan terakhir {lot.kode_lot if lot else ''}.".strip()


async def _ambil_termasuk_batal(db: AsyncSession, model, id_: int):
    """Baris cermin TERMASUK yang sudah dibatalkan — saringan sesi dilewati,
    supaya pembatalan ganda bisa dijawab 'sudah dibatalkan', bukan 'tak ada'."""
    from app.models.cermin import TERMASUK_DIBATALKAN

    return (await db.execute(
        select(model).where(model.id == id_).execution_options(**{TERMASUK_DIBATALKAN: True})
    )).scalars().first()


async def _undo_purchase(db: AsyncSession, batch_id: int) -> str:
    from app.services.retur_supplier_reservasi import pastikan_boleh_batal_sumber
    try:await pastikan_boleh_batal_sumber(db,f'gabah:{batch_id}')
    except ValueError as exc:raise UndoError(str(exc)) from exc
    b = await _ambil_termasuk_batal(db, PurchaseBatch, batch_id)
    if b is None:
        raise UndoError("Batch sudah tidak ada.")
    if b.dibatalkan_pada is not None:
        raise UndoError(f"{b.kode_batch} sudah dibatalkan sebelumnya.")
    if b.status_batch != "baru":
        raise UndoError(f"{b.kode_batch} sudah diproses ({b.status_batch}) — tidak bisa dibatalkan.")
    in_lot = (
        await db.execute(select(DryingLotBatch.id).where(DryingLotBatch.purchase_batch_id == batch_id))
    ).first()
    if in_lot:
        raise UndoError(f"{b.kode_batch} sudah masuk lot pengeringan — tidak bisa dibatalkan.")
    kode = b.kode_batch
    if b.peristiwa_id is not None:
        # ── Jalur peristiwa (Tahap 3): pembatalan = peristiwa LAWAN ──
        #
        # Buku besar tak pernah kehilangan apa pun: `gabah_masuk` tetap ada,
        # `gabah_masuk_dibatalkan` menunjuknya, dan proyeksinya ditandai.
        from app.models.peristiwa import GABAH_MASUK_DIBATALKAN
        from app.services import peristiwa as buku

        await buku.batalkan(db, jenis_lawan=GABAH_MASUK_DIBATALKAN, peristiwa_id=b.peristiwa_id,
                            pelaku_id=None, muatan={"kode_batch": kode,
                                                    "alasan": "Dibatalkan lewat Batalkan input terakhir"})
    # Cermin BERTANDA, bukan dihapus: pembaca menyaringnya lewat
    # `app/models/cermin.py`, dan tiketnya bebas dicatat lagi (indeks parsial).
    from app.database import now_local as _now
    b.dibatalkan_pada = _now()

    # ── PESANAN JASA YANG JADI YATIM ──
    #
    # Pesanan lahir dari pencatatan ini (`purchase.pesanan_jasa_dari_tiket`), dan
    # kalau pencatatannya dibatalkan sementara pesanannya dibiarkan, yang
    # tertinggal adalah pesanan BERJALAN tanpa satu kilogram pun di pabrik: ia
    # berdiri di daftar menuntut barang yang tak pernah ada, dan "sisa"-nya nol
    # karena kosong — tak bisa dibedakan dari pesanan yang sudah diambil habis.
    #
    # Dibatalkan HANYA bila ini batch terakhirnya yang hidup. Pesanan dengan dua
    # truk yang satu truknya dibatalkan tetap berjalan — barangnya memang masih
    # ada.
    sebut_jasa = ""
    if b.jasa_id is not None:
        from app.models import Jasa
        from app.models.jasa import BERJALAN, DIBATALKAN

        sisa = (await db.execute(
            select(PurchaseBatch.id).where(
                PurchaseBatch.jasa_id == b.jasa_id,
                PurchaseBatch.id != b.id,
                PurchaseBatch.dibatalkan_pada.is_(None)))).first()
        pesanan = await db.get(Jasa, b.jasa_id)
        if sisa is None and pesanan is not None and pesanan.status == BERJALAN:
            pesanan.status = DIBATALKAN
            pesanan.dibatalkan_pada = _now()
            sebut_jasa = f" Pesanan jasa {pesanan.kode} ikut dibatalkan — tak ada barangnya lagi."
        elif pesanan is not None:
            sebut_jasa = f" Pesanan jasa {pesanan.kode} TETAP berjalan — truk lainnya masih ada."
    return f"✓ Dibatalkan: input pembelian {kode}.{sebut_jasa}"


async def _undo_penempatan(db: AsyncSession, batch_id: int) -> str:
    """Batalkan PENEMPATAN gabah: masuk mesin pengering, atau ditumpuk.

    Cabang ini pernah tidak ada, dan akibatnya tombol Batalkan di List audit
    menolak dengan "belum bisa di-undo otomatis — fitur menyusul" untuk
    tindakan yang paling sering dilakukan orang. Yang tercatat sebagai
    `purchase_batches` INSERT adalah pembuatan batch-nya; penempatannya
    tercatat sebagai UPDATE terpisah, dan itulah yang berdiri paling atas di
    daftar sesudah gabah masuk.

    Gabah dikembalikan ke keadaan "belum punya tempat" — ia muncul lagi di
    antrean, dan tujuannya bisa dipilih ulang. Batch-nya sendiri TIDAK
    dihapus: yang salah tempatnya, bukan kedatangannya, dan menghapus batch
    berarti tiketnya ikut terlepas padahal truknya sungguh datang.
    """
    b = await db.get(PurchaseBatch, batch_id)
    if b is None:
        raise UndoError("Batch sudah tidak ada.")
    if b.status_batch == "baru":
        raise UndoError(f"{b.kode_batch} memang belum ditempatkan.")
    if b.status_batch not in ("di_dryer", "ditumpuk"):
        raise UndoError(
            f"{b.kode_batch} sudah diproses ({b.status_batch}) — "
            "batalkan dulu langkah sesudahnya."
        )
    in_lot = (await db.execute(
        select(DryingLotBatch.id).where(DryingLotBatch.purchase_batch_id == batch_id)
    )).first()
    if in_lot:
        raise UndoError(
            f"{b.kode_batch} sudah masuk lot pengeringan — batalkan lotnya dulu."
        )
    semula = b.status_batch
    b.status_batch = "baru"
    b.dryer_id = None
    dari = "mesin pengering" if semula == "di_dryer" else "tumpukan"
    return (f"✓ Dibatalkan: {b.kode_batch} dikeluarkan dari {dari} — "
            "kembali menunggu ditentukan tempatnya.")


# ── Silo ──
async def _revert_lot_batches(db: AsyncSession, lot_id: int, status: str) -> None:
    bids = (
        await db.execute(
            select(DryingLotBatch.purchase_batch_id).where(DryingLotBatch.drying_lot_id == lot_id)
        )
    ).scalars().all()
    for bid in bids:
        b = await db.get(PurchaseBatch, bid)
        if b:
            b.status_batch = status


async def _undo_masuk_silo(db: AsyncSession, silo_id: int) -> str:
    st = (
        await db.execute(
            select(SiloStorage)
            .where(SiloStorage.silo_id == silo_id, SiloStorage.status == "terisi")
            .order_by(SiloStorage.id.desc())
            .limit(1)
        )
    ).scalars().first()
    if st is None:
        raise UndoError("Tidak ada gabah masuk silo untuk dibatalkan.")
    milled = (
        await db.execute(select(MillingProcess.id).where(MillingProcess.silo_storage_id == st.id))
    ).first()
    if milled:
        raise UndoError("Isi silo sudah digiling — tidak bisa dibatalkan.")
    lot_to_delete = None
    if st.tipe_masuk == "langsung_kering" and st.drying_lot_id:
        # Lot ini DIBUAT oleh intake (gabah kering langsung) -> hapus juga.
        await _revert_lot_batches(db, st.drying_lot_id, "baru")
        await db.execute(
            delete(DryingLotBatch).where(DryingLotBatch.drying_lot_id == st.drying_lot_id)
        )
        lot_to_delete = st.drying_lot_id
    elif st.drying_lot_id:
        # Lot dari pengeringan -> tetap ada, batch balik 'dikeringkan'.
        await _revert_lot_batches(db, st.drying_lot_id, "dikeringkan")
    elif st.purchase_batch_id:
        b = await db.get(PurchaseBatch, st.purchase_batch_id)
        if b:
            b.status_batch = "baru"
    silo = await db.get(Silo, silo_id)
    if silo:
        silo.status = "kosong"
    nama = silo.nama_silo if silo else "silo"
    await db.delete(st)
    if lot_to_delete is not None:
        lot = await db.get(DryingLot, lot_to_delete)
        if lot:
            await db.delete(lot)
    return f"✓ Dibatalkan: gabah masuk {nama}."


async def _undo_silo_merge(db: AsyncSession, silo_id: int) -> str:
    """Undo penggabungan batch kering ke lot yang ada di silo: lepas batch terakhir."""
    st = (
        await db.execute(
            select(SiloStorage)
            .where(SiloStorage.silo_id == silo_id, SiloStorage.status == "terisi")
            .order_by(SiloStorage.id.desc())
            .limit(1)
        )
    ).scalars().first()
    if st is None or not st.drying_lot_id:
        raise UndoError("Tidak ada penggabungan silo untuk dibatalkan.")
    milled = (
        await db.execute(select(MillingProcess.id).where(MillingProcess.silo_storage_id == st.id))
    ).first()
    if milled:
        raise UndoError("Isi silo sudah digiling — tidak bisa dibatalkan.")
    row = (
        await db.execute(
            select(DryingLotBatch)
            .where(DryingLotBatch.drying_lot_id == st.drying_lot_id)
            .order_by(DryingLotBatch.id.desc())
            .limit(1)
        )
    ).scalars().first()
    if row is None:
        raise UndoError("Tidak ada batch untuk dilepas.")
    b = await db.get(PurchaseBatch, row.purchase_batch_id)
    kode = b.kode_batch if b else "?"
    if b:
        b.status_batch = "baru"
    await db.delete(row)
    return f"✓ Dibatalkan: penggabungan {kode} ke lot di silo (kembali 'baru')."


async def _undo_keluar_silo(db: AsyncSession, silo_id: int) -> str:
    st = (
        await db.execute(
            select(SiloStorage)
            .where(SiloStorage.silo_id == silo_id, SiloStorage.status == "kosong")
            .order_by(SiloStorage.id.desc())
            .limit(1)
        )
    ).scalars().first()
    if st is None:
        raise UndoError("Tidak ada pengosongan silo untuk dibatalkan.")
    st.status = "terisi"
    st.tanggal_keluar = None
    silo = await db.get(Silo, silo_id)
    if silo:
        silo.status = "terisi"
    return f"✓ Dibatalkan: pengosongan {silo.nama_silo if silo else 'silo'} (terisi lagi)."


# ── Milling ──
async def _undo_start_milling(db: AsyncSession, proc_id: int) -> str:
    from app.services.pk_persediaan import pastikan_sumber_tidak_diubah
    try:await pastikan_sumber_tidak_diubah(db,'giling:'+str(proc_id))
    except ValueError as e:raise UndoError(str(e)) from None
    proc = await db.get(MillingProcess, proc_id)
    if proc is None:
        raise UndoError("Proses giling sudah tidak ada.")
    if proc.status == "selesai":
        raise UndoError(f"{proc.kode_proses} sudah selesai — tidak bisa dibatalkan.")
    for M in (MillingProgressLog, MillingQcLog):
        exists = (
            await db.execute(select(M.id).where(M.milling_process_id == proc_id))
        ).first()
        if exists:
            raise UndoError(
                f"{proc.kode_proses} sudah ada progress/QC — batalkan itu dulu."
            )
    from app.models import MillingProcessSource
    if await db.scalar(select(MillingProcessSource.id).where(
        MillingProcessSource.milling_process_id == proc_id,
        MillingProcessSource.berat_akhir_kg.is_not(None)).limit(1)):
        raise UndoError("Sisa silo proses ini sudah diperiksa. Minta Admin melakukan koreksi; mulai giling tidak boleh dihapus dan mengembalikan bahan terpakai menjadi stok.")
    kode = proc.kode_proses
    # ── Klaim silonya dilepas DI SINI, bukan diserahkan ke FK ──
    #
    # `ON DELETE SET NULL` memang melepaskannya juga, tetapi hanya di Postgres
    # dan hanya bila FK-nya masih ada. Pembatalan yang mengembalikan separuh
    # keadaan lebih buruk daripada pembatalan yang menolak: silo yang klaimnya
    # tertinggal tak bisa digiling lagi oleh siapa pun, dan tak ada satu pun
    # kalimat di layar yang menyebutkan sebabnya.
    await db.execute(
        update(SiloStorage).where(SiloStorage.milling_process_id == proc_id)
        .values(milling_process_id=None))
    await db.delete(proc)
    return f"✓ Dibatalkan: mulai giling {kode}."


async def _undo_finish_milling(db: AsyncSession, proc_id: int) -> str:
    from app.services.pk_persediaan import pastikan_sumber_tidak_diubah
    try:await pastikan_sumber_tidak_diubah(db,'giling:'+str(proc_id))
    except ValueError as e:raise UndoError(str(e)) from None
    proc = await db.get(MillingProcess, proc_id, with_for_update=True)
    if proc is None:
        raise UndoError("Proses giling sudah tidak ada.")
    if proc.status != "selesai":
        raise UndoError(f"{proc.kode_proses} tidak dalam status selesai.")
    trf = (
        await db.execute(select(InternalTransfer.id).where(InternalTransfer.milling_process_id == proc_id, InternalTransfer.status == "terkirim"))
    ).first()
    if trf:
        raise UndoError(f"{proc.kode_proses} sudah ada transfer PK — tidak bisa dibatalkan.")
    selesai_log = await db.scalar(select(ActivityLog).where(
        ActivityLog.table_name == "milling_process", ActivityLog.record_id == proc_id,
        ActivityLog.field_name == "status", ActivityLog.new_value == "selesai",
        ActivityLog.dibatalkan_pada.is_(None)).order_by(ActivityLog.id.desc()).limit(1))
    dari_pemeriksaan = selesai_log is not None and selesai_log.aksi == "selesai_giling_terperiksa"
    if not dari_pemeriksaan:
        raise UndoError("Penyelesaian lama belum memisahkan pemeriksaan sisa silo. Minta Admin melakukan koreksi; isi dan klaim silo tidak diubah otomatis.")
    from app.models import JedaProses
    jeda = await db.scalar(select(JedaProses).where(
        JedaProses.milling_process_id == proc.id,
        JedaProses.selesai == proc.waktu_selesai,
        JedaProses.dibatalkan_pada.is_(None))) if proc.waktu_selesai else None
    if jeda:
        from app.penggilingan.gudang1.services.jeda import batalkan_akhir_proses
        await batalkan_akhir_proses(db, jeda)
    proc.status = "proses"
    proc.waktu_selesai = None

    # Pembatalan selesai mesin tidak membatalkan pemeriksaan sisa yang sudah
    # dilakukan sebelumnya. Penyimpanan bisa sudah dipakai proses berikutnya.
    # Catatan lama yang tidak membuktikan pemeriksaan sisa ditolak di atas.
    from hmu_core.proses_db import ProsesTerpadu
    bersama = await db.scalar(select(ProsesTerpadu).where(
        ProsesTerpadu.aplikasi == "produksi", ProsesTerpadu.tabel_sumber == "milling_process",
        ProsesTerpadu.id_sumber == str(proc.id)).with_for_update())
    if bersama:
        bersama.status = "berjalan"
        bersama.waktu_selesai = None
    return f"✓ Dibatalkan: selesai giling {proc.kode_proses} (kembali proses; pemeriksaan sisa silo tetap tercatat)."


async def _undo_transfer(db: AsyncSession, transfer_id: int, *,
                         user_id: int | None = None,
                         alasan: str | None = None) -> str:
    """Batalkan transfer PK ke Gudang 2 — stok siap kirim kembali bertambah."""
    from app.models import PengirimanPkItem
    if await db.scalar(select(PengirimanPkItem.id).where(PengirimanPkItem.internal_transfer_id==transfer_id).limit(1)):
        raise UndoError('Transfer ini bagian perjalanan timbang bertahap; pembatalan terpisah akan memutus jejak muatan.')

    from app.services.pk_koreksi_rantai import alasan_perubahan_terpisah
    reason=await alasan_perubahan_terpisah(db,'transfers',transfer_id)
    if reason:raise UndoError(reason)
    t = await db.get(InternalTransfer, transfer_id)
    if t is None:
        raise UndoError("Transfer sudah tidak ada.")
    if t.status != "terkirim":
        raise UndoError(f"Transfer {t.kode_transfer} sudah dibatalkan sebelumnya.")
    proc = await db.get(MillingProcess, t.milling_process_id)
    kode = proc.kode_proses if proc else ""
    berat = float(t.berat_kg)
    label = await _label_g2(db, t.lokasi_tujuan, t.silo_id)
    # ── Transfer + pemasukan = SATU pembatalan (P-K-10) ──
    #
    # PK-nya sudah ada di Gudang 2. Pemasukannya lewat penjaga hilir yang
    # sama dengan aksi "Masukkan PK": bila silonya sudah dipoles atau
    # tumpukannya sudah dipindah, seluruh pembatalan ditolak — bukan
    # transfernya hilang sementara PK-nya tetap terhitung di sebelah.
    it = (await db.execute(
        select(PkGudang2Intake).where(PkGudang2Intake.internal_transfer_id == t.id)
    )).scalars().first()
    if it is not None:
        await _undo_pk_intake(db, it.id, lewat_transfer=True)
    if t.peristiwa_id is not None:
        from app.models.peristiwa import PK_DIPINDAH_G1G2_DIBATALKAN
        from app.services import peristiwa as buku

        await buku.batalkan(db, jenis_lawan=PK_DIPINDAH_G1G2_DIBATALKAN, peristiwa_id=t.peristiwa_id,
                            pelaku_id=user_id, muatan={"kode_transfer": t.kode_transfer, "berat_kg": berat,
                                                    "alasan": (alasan or "Dibatalkan lewat Batalkan input terakhir")})
    # Cermin TIDAK dihapus: `_transferred_pk` dan pembaca lain menyaring
    # status `terkirim`, jadi menandainya sudah mengembalikan saldo.
    t.status = "dibatalkan"
    kg = f"{berat:,.0f} kg".replace(",", ".")
    return (
        f"✓ Dibatalkan: transfer {t.kode_transfer} ({kg} PK dari {kode} → "
        f"{label} Gudang 2). Stok siap kirim {kode} kembali bertambah."
    ).strip()


async def _label_g2(db: AsyncSession, tujuan: str | None, silo_id: int | None) -> str:
    """Nama tempat PK di Gudang 2, dibaca dari MASTER.

    Dulu dua kamus di berkas ini memetakan `silo_a`/`silo_b` ke namanya. Kamus
    seperti itu diam saja pada silo ketiga — `.get` mengembalikan kata mentah,
    jadi kalimat pembatalan berbunyi "dimasukkan ke silo_c". Migrasi 0057.
    """
    from app.penggilingan.gudang2.service import label_tujuan

    return await label_tujuan(db, tujuan, silo_id)


async def _undo_last_progress(db: AsyncSession, proc_id: int) -> str:
    from app.services.pk_persediaan import pastikan_sumber_tidak_diubah
    try:await pastikan_sumber_tidak_diubah(db,'giling:'+str(proc_id))
    except ValueError as e:raise UndoError(str(e)) from None
    p = (
        await db.execute(
            select(MillingProgressLog)
            .where(MillingProgressLog.milling_process_id == proc_id)
            .order_by(MillingProgressLog.id.desc())
            .limit(1)
        )
    ).scalars().first()
    if p is None:
        raise UndoError("Tidak ada progress giling untuk dibatalkan.")
    proc = await db.get(MillingProcess, proc_id)
    await db.delete(p)
    return f"✓ Dibatalkan: progress giling terakhir {proc.kode_proses if proc else ''}.".strip()


async def _undo_output_sosoh(db: AsyncSession, log_id: int) -> str:
    from app.models import Peristiwa
    if await db.scalar(select(Peristiwa.id).where(Peristiwa.jenis=='koreksi_asal_pengemasan',Peristiwa.muatan['catatan_id'].as_integer()==log_id).limit(1)):
        raise UndoError('Catatan hasil sudah memiliki koreksi/pembatalan per transaksi. Gunakan catatan asal dan versi efektifnya; Undo lama tidak boleh menghapus riwayat tersebut.')
    """Cabut SATU entri hasil penyosohan.

    Pasangan wajib dari perubahan kumulatif → per-prosesan (28 September 2026):
    tanpa ini, angka yang salah ketik tak punya jalan perbaikan sama sekali.

    Menolak bila prosesnya SUDAH DITUTUP — rendemen dan seluruh Stok Produk
    sudah berdiri di atas angka itu, dan mencabutnya diam-diam akan mengubah
    keduanya tanpa satu pesan pun. Yang salah sesudah proses ditutup dibetulkan
    Admin, bukan dicabut operator.
    """
    from app.penggilingan.gudang2.models import PolishingOutputLog, PolishingProcess

    baris = await db.get(PolishingOutputLog, log_id)
    if baris is None:
        raise UndoError("Catatan hasil penyosohan sudah tidak ada.")
    proc = await db.get(PolishingProcess, baris.polishing_process_id)
    if proc is not None and proc.status == "selesai":
        raise UndoError(
            f"{proc.kode_proses} sudah ditutup — rendemen dan stok produknya "
            "sudah dihitung dari angka ini. Mintakan koreksi ke Admin.")
    jenis, kg = baris.jenis, float(baris.berat_kg or 0)
    await db.delete(baris)
    return (f"✓ Dibatalkan: hasil {jenis} {kg:.0f} kg"
            + (f" di {proc.kode_proses}" if proc else "") + ".")


async def _undo_akhiri_penyosohan(db: AsyncSession, proc_id: int) -> str:
    """Buka kembali mesin, tanpa mengubah sisa atau pemakaian silo."""
    from app.models import PolishingProcess, JedaProses
    from hmu_core.proses_db import ProsesTerpadu
    proc = await db.get(PolishingProcess, proc_id, with_for_update=True)
    if proc is None or proc.status != "selesai":
        raise UndoError("Penyosohan sudah berjalan atau tidak ditemukan.")
    selesai = proc.waktu_selesai
    proc.status = "proses"
    proc.waktu_selesai = None
    jeda = await db.scalar(select(JedaProses).where(
        JedaProses.polishing_process_id == proc.id,
        JedaProses.selesai == selesai)) if selesai else None
    if jeda:
        from app.penggilingan.gudang1.services.jeda import batalkan_akhir_proses
        await batalkan_akhir_proses(db, jeda)
    bersama = await db.scalar(select(ProsesTerpadu).where(
        ProsesTerpadu.aplikasi == "produksi", ProsesTerpadu.tabel_sumber == "polishing_process",
        ProsesTerpadu.id_sumber == str(proc.id)).with_for_update())
    if bersama:
        bersama.status = "berjalan"
        bersama.waktu_selesai = None
    return f"Dibatalkan: penyelesaian {proc.kode_proses}. Penyosohan kembali berjalan; silo tetap dibebaskan."


async def _undo_tutup_silo_sosoh(db: AsyncSession, usage_id: int) -> str:
    """Buka kembali satu silo penyosohan yang barusan ditandai selesai — dan,
    bila penutupan itu yang menutup prosesnya, buka prosesnya juga.

    Laporan operator Gudang 2, 28 September 2026: "jika operator tidak sengaja
    terpencet selesai penyosohan, tetapi belum memasukkan hasil beras dll,
    hasilnya akan hilang." Pagar di `selesai_penyosohan` menolak penutupan yang
    belum punya SATU PUN hasil; ia tak menolong penutupan yang hasilnya sudah
    dicatat tetapi sisanya salah, atau silonya salah. Untuk itu satu ketukan
    perlu jalan kembali — dan sampai hari ini seluruh penutupan penyosohan tak
    punya jalan kembali sama sekali.

    YANG DIKEMBALIKAN, semuanya, dan urutannya tidak penting sebab satu
    transaksi:

      · sisa & terpakai silo → kosong lagi (stok silonya naik kembali);
      · status proses → 'proses', `waktu_selesai` → kosong;
      · jeda yang IKUT DITUTUP oleh penutupan itu → terbuka lagi. Penutupan
        menutup jeda yang masih berjalan supaya jam tertahan tak terus
        bertambah (P-K-17); membiarkannya tertutup sesudah pembatalan berarti
        prosesnya kembali berjalan sambil kehilangan catatan bahwa ia sedang
        berhenti;
      · status silo dihitung ulang dari isinya, bukan dicap "terisi".

    TIGA PENOLAKAN, dan ketiganya soal hilir yang sudah berdiri di atas
    penutupan ini:

      1. sudah DIKEMAS (`finished_goods_stock` / `byproduct_stock` dengan
         `source_type='polishing'`). Beras yang sudah jadi karung tak bisa
         kembali jadi proses yang belum selesai — dan pengemasannya sendiri
         tidak ikut terbatalkan, jadi yang tersisa adalah karung tanpa asal;
      2. silonya sudah DIPAKAI penyosohan lain. `mulai_penyosohan` menolak silo
         yang sedang dipoles; membuka yang ini akan menghasilkan dua proses
         terbuka pada satu silo — keadaan yang tak satu pun layar bisa
         menggambar, dan yang stoknya terhitung dua kali;
      3. sudah dibatalkan sebelumnya (sisanya sudah kosong). Dua ketukan pada
         tombol yang sama tak boleh membuka silo kedua.

    Yang TIDAK menghalangi: PK baru yang dituang ke silo itu sesudah
    dibebaskan. Itu keadaan sehari-hari — orang menuang selagi prosesnya
    berjalan — dan `berat_masuk_kg` memang menampungnya. Stok silonya kembali
    berisi sisa lama DITAMBAH yang baru, dan itu angka yang benar.
    """
    from app.penggilingan.gudang2.models import (PolishingProcess,
                                                 PolishingSiloUsage)
    from app.penggilingan.inventory.models import ByproductStock, FinishedGoodsStock

    u = await db.get(PolishingSiloUsage, usage_id)
    if u is None:
        raise UndoError("Catatan pemakaian silo itu sudah tidak ada.")
    proc = await db.get(PolishingProcess, u.polishing_process_id)
    kode = proc.kode_proses if proc else f"#{u.polishing_process_id}"
    silo = await db.get(Silo, u.silo_id)
    nm = silo.nama_silo.replace("Silo ", "") if silo else "-"
    if u.berat_akhir_kg is None:
        raise UndoError(
            f"Silo {nm} pada {kode} sudah terbuka — sisanya belum tercatat, "
            "jadi tak ada penutupan yang bisa dibatalkan.")

    if proc is not None:
        for model, apa in ((FinishedGoodsStock, "dikemas"),
                           (ByproductStock, "dicatat sebagai hasil samping")):
            ada = (await db.execute(
                select(model.id).where(model.source_type == "polishing",
                                       model.source_id == proc.id).limit(1)
            )).first()
            if ada:
                raise UndoError(
                    f"{kode} sudah {apa} — penutupannya tak bisa dibatalkan "
                    "lagi. Mintakan koreksi ke Admin.")

    lain = (await db.execute(
        select(PolishingProcess.kode_proses)
        .join(PolishingSiloUsage,
              PolishingSiloUsage.polishing_process_id == PolishingProcess.id)
        .where(PolishingSiloUsage.silo_id == u.silo_id,
               PolishingSiloUsage.id != u.id,
               PolishingSiloUsage.berat_akhir_kg.is_(None),
               PolishingProcess.status == "proses")
        .limit(1)
    )).scalars().first()
    if lain:
        raise UndoError(
            f"Silo {nm} sudah dipakai penyosohan {lain} — {kode} tak bisa "
            "dibuka lagi tanpa membuat dua proses berebut satu silo. "
            "Mintakan koreksi ke Admin.")

    sisa = float(u.berat_akhir_kg or 0)
    u.berat_akhir_kg = None
    u.berat_terpakai_kg = None
    tutup_proses = proc is not None and proc.status == "selesai"
    if tutup_proses:
        selesai_pada = proc.waktu_selesai
        proc.status = "proses"
        proc.waktu_selesai = None
        # Yang dibuka kembali PERSIS jeda yang penutupan itu tutup — dikenali
        # dari `selesai` yang sama dengan `waktu_selesai` prosesnya, sebab
        # penutupan menyalin angka itu ke sana. BUKAN "jeda terakhir yang
        # tertutup": operator yang menghentikan mesin lalu melanjutkannya
        # sendiri pagi itu punya jeda tertutup yang sah, dan membukanya kembali
        # akan membuat jam tertahan tumbuh terus sampai seseorang menyadarinya.
        from app.penggilingan.gudang1.models import JedaProses

        if selesai_pada is not None:
            jeda = (await db.execute(
                select(JedaProses).where(
                    JedaProses.polishing_process_id == proc.id,
                    JedaProses.selesai == selesai_pada)
            )).scalars().first()
            if jeda is not None:
                from app.penggilingan.gudang1.services.jeda import batalkan_akhir_proses
                await batalkan_akhir_proses(db, jeda)
    from app.penggilingan.gudang2.service import segarkan_status_silo

    await segarkan_status_silo(db, u.silo_id)
    return (f"✓ Dibatalkan: penutupan Silo {nm} pada {kode} (sisa {sisa:.0f} kg "
            "dihapus, silonya terbuka lagi"
            + (f"; {kode} kembali berjalan)." if tutup_proses else ")."))


async def _undo_moving_log(db: AsyncSession, log_id: int) -> str:
    ml = await db.get(SiloMovingLog, log_id)
    if ml is None:
        raise UndoError("Catatan pemindahan sudah tidak ada.")
    tipe = ml.tipe
    await db.delete(ml)
    return f"✓ Dibatalkan: catatan pemindahan ({tipe})."


async def _undo_last_qc(db: AsyncSession, proc_id: int) -> str:
    q = (
        await db.execute(
            select(MillingQcLog)
            .where(MillingQcLog.milling_process_id == proc_id)
            .order_by(MillingQcLog.id.desc())
            .limit(1)
        )
    ).scalars().first()
    if q is None:
        raise UndoError("Tidak ada QC untuk dibatalkan.")
    await db.delete(q)
    return "✓ Dibatalkan: QC milling terakhir."


async def _undo_verify_output(db: AsyncSession, proc_id: int) -> str:
    from app.services.pk_persediaan import pastikan_sumber_tidak_diubah
    try:await pastikan_sumber_tidak_diubah(db,'giling:'+str(proc_id))
    except ValueError as e:raise UndoError(str(e)) from None
    v = (
        await db.execute(
            select(MillingProcessVerification).where(
                MillingProcessVerification.milling_process_id == proc_id
            )
        )
    ).scalars().first()
    if v is None:
        raise UndoError("Tidak ada verifikasi output untuk dibatalkan.")
    await db.delete(v)
    return "✓ Dibatalkan: verifikasi output milling."


# ── PK luar (Gudang 2) ──
async def _undo_pk_purchase(db: AsyncSession, batch_id: int) -> str:
    from app.services.retur_supplier_reservasi import pastikan_boleh_batal_sumber
    try:await pastikan_boleh_batal_sumber(db,f'pk:{batch_id}')
    except ValueError as exc:raise UndoError(str(exc)) from exc
    b = await _ambil_termasuk_batal(db, PkPurchaseBatch, batch_id)
    if b is None:
        raise UndoError("PK luar sudah tidak ada.")
    if b.dibatalkan_pada is not None:
        raise UndoError(f"{b.kode_batch} sudah dibatalkan sebelumnya.")
    intake = (
        await db.execute(
            select(PkGudang2Intake.id).where(PkGudang2Intake.pk_purchase_batch_id == batch_id)
        )
    ).first()
    if intake:
        raise UndoError(
            f"{b.kode_batch} sudah dimasukkan ke silo/tumpukan — batalkan pemasukannya dulu."
        )
    kode = b.kode_batch
    if b.peristiwa_id is not None:
        # Jalur peristiwa (Tahap 3): pembatalan = peristiwa LAWAN.
        from app.models.peristiwa import PK_LUAR_MASUK_DIBATALKAN
        from app.services import peristiwa as buku

        await buku.batalkan(db, jenis_lawan=PK_LUAR_MASUK_DIBATALKAN, peristiwa_id=b.peristiwa_id,
                            pelaku_id=None, muatan={"kode_batch": kode,
                                                    "alasan": "Dibatalkan lewat Batalkan input terakhir"})
    from app.database import now_local as _now
    b.dibatalkan_pada = _now()   # cermin bertanda, bukan dihapus
    return f"✓ Dibatalkan: catat PK luar {kode}."


async def _undo_pk_verif(db: AsyncSession, batch_id: int, field_name: str | None) -> str:
    if field_name != "harga":
        from app.models import PkPurchaseQcLog
        qc_id = await db.scalar(select(PkPurchaseQcLog.id).where(
            PkPurchaseQcLog.pk_purchase_batch_id == batch_id).order_by(PkPurchaseQcLog.id.desc()).limit(1))
        if qc_id:
            return await _undo_pk_qc(db, qc_id)
    verif = (
        await db.execute(
            select(PkPurchaseVerification).where(
                PkPurchaseVerification.pk_purchase_batch_id == batch_id
            )
        )
    ).scalars().first()
    b = await db.get(PkPurchaseBatch, batch_id)
    if verif is None or b is None:
        raise UndoError("Data PK luar sudah tidak ada.")
    if field_name == "harga":
        verif.harga_per_kg = None
        verif.total_biaya = None
        verif.metode_harga = None
        b.flag_unverified = True
        # Balik snapshot HPP intake yang tadi di-backfill.
        intakes = (
            await db.execute(
                select(PkGudang2Intake).where(
                    PkGudang2Intake.pk_purchase_batch_id == batch_id
                )
            )
        ).scalars().all()
        for it in intakes:
            it.hpp_per_kg = None
            it.flag_hpp_belum_tersedia = True
        return f"✓ Dibatalkan: verifikasi harga PK {b.kode_batch} (harga dikosongkan)."
    # default: undo input kualitas
    verif.kadar_air = None
    verif.broken_persen = None
    verif.penyusutan_persen = None
    verif.butir_kuning = None
    verif.gabah = None
    verif.merang = None
    verif.catatan_lab = None
    return f"✓ Dibatalkan: input kualitas PK {b.kode_batch}."


async def _undo_pk_qc(db: AsyncSession, qc_id: int) -> str:
    from app.models import PkPurchaseQcLog
    from app.penggilingan.gudang2.service import segarkan_qc_pk_luar
    qc = await db.get(PkPurchaseQcLog, qc_id)
    if qc is None:
        raise UndoError("Catatan QC PK luar sudah tidak ada.")
    batch_id = qc.pk_purchase_batch_id
    await db.execute(select(PkPurchaseBatch.id).where(PkPurchaseBatch.id == batch_id).with_for_update())
    await db.delete(qc)
    await segarkan_qc_pk_luar(db, batch_id)
    return "✓ Dibatalkan: satu putaran QC PK luar; rata-rata dihitung ulang."


async def _undo_pk_intake(db: AsyncSession, intake_id: int, *, lewat_transfer: bool = False) -> str:
    from app.services.pk_persediaan import pastikan_sumber_tidak_diubah
    try:await pastikan_sumber_tidak_diubah(db,'tumpukan:'+str(intake_id))
    except ValueError as e:raise UndoError(str(e)) from None
    it = await _ambil_termasuk_batal(db, PkGudang2Intake, intake_id)
    if it is None:
        raise UndoError("Pemasukan PK sudah tidak ada.")
    if it.pk_purchase_batch_id:
        from app.services.retur_supplier_reservasi import pastikan_boleh_batal_sumber
        try:await pastikan_boleh_batal_sumber(db,f'pk:{it.pk_purchase_batch_id}')
        except ValueError as exc:raise UndoError(str(exc)) from exc
    if it.dibatalkan_pada is not None:
        raise UndoError("Pemasukan PK itu sudah dibatalkan sebelumnya.")
    if it.sumber_tipe == 'retur':
        raise UndoError('Pemasukan ini bagian dari retur dan tidak dapat dibatalkan terpisah dari penerimaannya. Periksa detail retur terkait.')
    # Pemasukan yang lahir dari TRANSFER G1 → G2 tak berdiri sendiri: yang
    # dibatalkan adalah pemindahannya, dan pemasukannya ikut (P-K-10:
    # transfer + pemasukan = satu pembatalan). "Batalkan input terakhir"
    # menemukan jejak pemasukan karena ia ditulis terakhir — dialihkan.
    if it.internal_transfer_id is not None and not lewat_transfer:
        return await _undo_transfer(db, it.internal_transfer_id)
    lok = await _label_g2(db, it.tujuan, it.silo_id)
    await _tolak_bila_pk_sudah_dipakai(db, it, lok)
    b = await db.get(PkPurchaseBatch, it.pk_purchase_batch_id) if it.pk_purchase_batch_id else None
    if it.peristiwa_id is not None:
        from app.models.peristiwa import PK_MASUK_G2_DIBATALKAN
        from app.services import peristiwa as buku

        await buku.batalkan(db, jenis_lawan=PK_MASUK_G2_DIBATALKAN, peristiwa_id=it.peristiwa_id,
                            pelaku_id=None, muatan={"tujuan": it.tujuan,
                                                    "silo_id": it.silo_id,
                                                    "berat_kg": (float(it.berat_kg) if it.berat_kg is not None else None),
                                                    "alasan": "Dibatalkan lewat Batalkan input terakhir"})
    from app.database import now_local as _now
    it.dibatalkan_pada = _now()   # cermin bertanda, bukan dihapus
    if b:
        b.status_batch = "diterima"  # kembali ke 'sudah masuk, belum ditempatkan'
        return f"✓ Dibatalkan: PK {b.kode_batch} dimasukkan ke {lok}."
    return f"✓ Dibatalkan: pemasukan PK ke {lok}."


async def _tolak_bila_silo_dipakai(db: AsyncSession, silo_id: int, sejak, lok: str) -> None:
    """Silo dipoles SESUDAH `sejak`, atau sedang dipoles → tolak (P-K-10)."""
    from sqlalchemy import or_

    from app.models import PolishingProcess, PolishingSiloUsage

    kode = (await db.execute(
        select(PolishingProcess.kode_proses)
        .join(PolishingSiloUsage, PolishingSiloUsage.polishing_process_id == PolishingProcess.id)
        .where(PolishingSiloUsage.silo_id == silo_id,
               or_(PolishingProcess.waktu_mulai >= sejak,
                   PolishingSiloUsage.berat_akhir_kg.is_(None)))
        .order_by(PolishingProcess.id.desc()).limit(1)
    )).scalars().first()
    if kode is not None:
        raise UndoError(
            f"Tak bisa dibatalkan: {lok} sudah dipoles sesudah PK ini masuk "
            f"(penyosohan {kode}). Membatalkannya membuat stok silo minus. "
            "Perbaiki lewat koreksi, atau batalkan penyosohannya lebih dulu.")


async def _undo_pindah_tumpukan(db: AsyncSession, move_id: int) -> str:
    """Batalkan pindah tumpukan → silo: PK kembali ke tumpukan (P-K-10 dijaga)."""
    from app.models import PkTumpukanToSilo, Silo
    from app.services.pk_koreksi_rantai import alasan_perubahan_terpisah
    reason=await alasan_perubahan_terpisah(db,'moves',move_id)
    if reason:raise UndoError(reason)

    m = await _ambil_termasuk_batal(db, PkTumpukanToSilo, move_id)
    if m is None:
        raise UndoError("Pemindahan itu sudah tidak ada.")
    if m.dibatalkan_pada is not None:
        raise UndoError(f"Pemindahan {m.kode_pindah} sudah dibatalkan sebelumnya.")
    silo = await db.get(Silo, m.silo_id)
    lok = silo.nama_silo if silo else f"silo #{m.silo_id}"
    await _tolak_bila_silo_dipakai(db, m.silo_id, m.waktu, lok)
    if m.peristiwa_id is not None:
        from app.models.peristiwa import PK_TUMPUKAN_KE_SILO_DIBATALKAN
        from app.services import peristiwa as buku

        await buku.batalkan(db, jenis_lawan=PK_TUMPUKAN_KE_SILO_DIBATALKAN, peristiwa_id=m.peristiwa_id,
                            pelaku_id=None, muatan={"kode_pindah": m.kode_pindah, "berat_kg": None if m.berat_kg is None else float(m.berat_kg),
                                                    "jumlah_karung": m.jumlah_karung,
                                                    "alasan": "Dibatalkan lewat Batalkan input terakhir"})
    kode, kg = m.kode_pindah, None if m.berat_kg is None else float(m.berat_kg)
    from app.database import now_local as _now
    m.dibatalkan_pada = _now()   # cermin bertanda, bukan dihapus
    angka = f"{m.jumlah_karung} karung" if m.jumlah_karung is not None else f"{kg:,.0f} kg"
    return f"✓ Dibatalkan: pemindahan {kode} ({angka}) — PK kembali ke tumpukan.".replace(",", ".")


async def _tolak_bila_pk_sudah_dipakai(db: AsyncSession, it: PkGudang2Intake, lok: str) -> None:
    """Pemasukan PK yang sudah DIPAKAI di hilir tak boleh dibatalkan — P-K-10.

    Dua rupa pemakaian, keduanya pernah membuat angka bohong:
      · silo-nya dipoles sesudah PK ini masuk (atau sedang dipoles: PK-nya
        sudah ikut dihitung sebagai bahan proses lewat `berat_masuk_kg`) —
        membatalkan pemasukannya membuat stok silo −7.000 kg (r07-E);
      · tumpukannya sudah dipindah (sebagian) ke silo — beratnya lenyap dari
        dua tempat sekaligus (r08-A).
    Yang benar: batalkan/koreksi pekerjaan hilirnya dulu, atau catat koreksi.
    """
    from app.models import PkTumpukanToSilo

    if it.silo_id is not None:
        await _tolak_bila_silo_dipakai(db, it.silo_id, it.waktu_masuk, lok)
    else:
        kode = (await db.execute(
            select(PkTumpukanToSilo.kode_pindah)
            .where(PkTumpukanToSilo.pk_gudang2_intake_id == it.id).limit(1)
        )).scalars().first()
        if kode is not None:
            raise UndoError(
                f"Tak bisa dibatalkan: PK ini sudah dipindah dari tumpukan ke silo "
                f"({kode}). Batalkan pemindahannya dulu.")


#: Tag aksi → penangan pembatalan. Disebut saat aksinya DIBUAT, jadi tak ada
#: yang perlu ditebak saat membatalkan.
_PENANGAN_TAG = {
    "ubah_target": "_undo_ubah_target",
    "betulkan_bobot": "_undo_betulkan_bobot",
    "silo_masuk": "_undo_masuk_silo_baris",
    "silo_gabung": "_undo_silo_merge_baris",
}


async def _undo_beras_masuk_silo(db: AsyncSession, log: ActivityLog, *, actor_id=None) -> str:
    """Kembalikan satu input FIFO beserta stok kemasannya, sebelum dipakai."""
    import json
    from app.models import BerasKeSilo, PolishingSiloUsage, PolishingOutputLog
    from app.penggilingan.inventory.models import FinishedGoodsStock
    from app.penggilingan.gudang2.service import hitung_stok_silo, segarkan_status_silo
    from app.services.jasa import kunci_silo

    if log.aksi != "beras_masuk_silo" or not log.old_value:
        raise UndoError("Input lama belum menyimpan rincian pembatalan. Mintakan koreksi ke Admin.")
    from app.services.barang_keluar import _kunci_saldo_keluar
    await _kunci_saldo_keluar(db)
    data = json.loads(log.old_value)
    moves = (await db.execute(select(BerasKeSilo).where(
        BerasKeSilo.id.in_(data["moves"])).with_for_update())).scalars().all()
    if len(moves) != len(data["moves"]):
        raise UndoError("Rincian pemindahan sudah berubah; pembatalan ditolak.")
    silo_id = moves[0].silo_id
    await kunci_silo(db, silo_id)
    usages = (await db.execute(select(PolishingSiloUsage).where(
        PolishingSiloUsage.silo_id == silo_id).with_for_update())).scalars().all()
    sekarang = sorted([[u.id, None if u.berat_akhir_kg is None else float(u.berat_akhir_kg)]
                       for u in usages])
    if sekarang != sorted(data["usages"]):
        raise UndoError("Bahan silo sudah dipakai atau pemakaian silo berubah. Batalkan langkah berikutnya dahulu.")
    aktif = [u for u in usages if u.id in data["usage_aktif"]]
    if aktif:
        hasil = (await db.execute(select(PolishingOutputLog.id).where(
            PolishingOutputLog.polishing_process_id.in_([u.polishing_process_id for u in aktif]),
            PolishingOutputLog.waktu_update >= log.waktu_perubahan).limit(1))).first()
        if hasil:
            raise UndoError("Sudah ada hasil penyosohan setelah input ini. Batalkan hasilnya dahulu.")
    from app.penggilingan.inventory.models import OutgoingItem
    keluar = (await db.execute(select(OutgoingItem.id).where(
        OutgoingItem.silo_id == silo_id,
        OutgoingItem.berat_kg > 0,
        OutgoingItem.updated_at >= log.waktu_perubahan).limit(1))).first()
    if keluar:
        raise UndoError("Sudah ada barang keluar dari silo setelah input ini. Batalkan pengeluarannya dahulu.")
    kg = sum(float(m.berat_kg) for m in moves)
    if await hitung_stok_silo(db, silo_id) + 0.01 < kg:
        raise UndoError("Stok silo sudah berkurang; bahan ini tidak bisa dikembalikan otomatis.")
    for u in aktif:
        if float(u.berat_masuk_kg or 0) + 0.01 < kg:
            raise UndoError("Tambahan bahan proses sudah berubah; mintakan koreksi ke Admin.")
        u.berat_masuk_kg = float(u.berat_masuk_kg or 0) - kg
    for item in data["stok"]:
        item = dict(item)
        rid = item.pop("id")
        # Cuplikan sebelum dukungan curah belum membawa penanda bentuk.
        item.setdefault("curah_kemas_ulang", False)
        row = (await db.execute(select(FinishedGoodsStock).where(
            FinishedGoodsStock.id == rid).with_for_update())).scalar_one_or_none()
        # ID stok lama dapat dipakai ulang setelah pembersihan data. Cocokkan
        # ASAL dan pemiliknya, bukan nomor baris saja; stok lain tidak boleh naik.
        identitas = ("source_type", "source_id", "product_sku_id",
                     "rice_quality_standard_id", "jasa_id", "warehouse_id",
                     "kemasan_mengurangi_stok", "curah_kemas_ulang")
        cocok = row is not None and all(
            getattr(row, k) == item[k] for k in identitas)
        if not cocok:
            item["waktu"] = datetime.fromisoformat(item["waktu"])
            db.add(FinishedGoodsStock(**item))
        else:
            row.jumlah_karung += item["jumlah_karung"]
            row.berat_total_kg = float(row.berat_total_kg) + item["berat_total_kg"]
    for move in moves:
        await db.delete(move)
    # Jejak bongkar kemasan bagian dari input yang sama, bukan input mandiri.
    from app.database import now_local
    for child in (await db.execute(select(ActivityLog).where(
        ActivityLog.id.in_(data.get("logs_karung", []))).with_for_update())).scalars():
        child.dibatalkan_pada = now_local()
        child.dibatalkan_oleh = actor_id or log.changed_by
    await db.flush()
    await segarkan_status_silo(db, silo_id)
    silo = await db.get(Silo, silo_id)
    return f"Pemasukan {kg:g} kg ke {silo.nama_silo} dibatalkan; stok asal dikembalikan."


async def _undo_one(db: AsyncSession, log: ActivityLog, *, actor_id=None) -> str:
    if log.aksi == 'koreksi_gudang_penerimaan':
        raise UndoError('Koreksi gudang diperbaiki melalui detail Barang Masuk dengan pemeriksaan dampak terbaru; undo umum tidak memindahkan saldo.')
    if log.aksi == 'koreksi_bahan_hasil_berjalan':
        raise UndoError('Koreksi bahan/hasil tersimpan sebagai satu rancangan atomik. Gunakan koreksi proses berjalan dengan nilai efektif terbaru; jangan membatalkan satu jejak anak secara terpisah.')
    tag = getattr(log, "aksi", None)
    # Tag eksplisit juga menentukan penolakan. Jangan menebak nama tabel
    # lebih dulu: koreksi ini memiliki alur pembatalan khusus di riwayat.
    if tag == "catat_bobot_kering_terukur":
        raise UndoError("Catatan flowing scale dikoreksi melalui Bobot hasil pengeringan; undo umum tidak mengubah lot atau stoknya.")
    if tag == "koreksi_hasil_giling":
        raise UndoError(
            "Koreksi hasil giling tidak dibatalkan lewat undo umum. "
            "Gunakan Catatan hasil di detail riwayat penggilingan."
        )
    # ── Tag lebih dulu, tebakan belakangan ──
    #
    # Tebakan dari nama tabel & kolom salah persis pada kasus yang paling
    # mudah keliru: "ubah target kadar air" dan "gabungkan batch ke lot"
    # sama-sama UPDATE pada `drying_lots`, jadi keduanya jatuh ke penangan
    # yang sama. Membatalkan perubahan target justru MENGELUARKAN gabah dari
    # lot yang sedang dikeringkan, dan targetnya tak kembali.
    #
    # Tebakan lamanya DIPERTAHANKAN untuk baris yang dibuat sebelum tag ada —
    # mereka memang tak punya tag, dan menolak membatalkannya berarti
    # mematikan tombol untuk pekerjaan hari ini.
    if tag in ("jeda_hentikan", "jeda_lanjutkan", "jeda_kondisi"):
        from app.penggilingan.gudang1.services.jeda import batalkan_kejadian, JedaError
        try:
            return await batalkan_kejadian(db, event_id=log.record_id,
                                           user=await db.get(User, actor_id or log.changed_by))
        except JedaError as e:
            raise UndoError(str(e)) from e
    if tag == "ubah_target":
        return await _undo_ubah_target(db, log)
    if tag == "betulkan_bobot":
        return await _undo_betulkan_bobot(db, log)
    if tag == "silo_masuk":
        return await _undo_masuk_silo_baris(db, log.record_id)
    if tag == "silo_gabung":
        return await _undo_silo_merge_baris(db, log.record_id)
    if tag == "akhiri_penyosohan":
        return await _undo_akhiri_penyosohan(db, log.record_id)
    if tag == AKSI_MANUAL:
        from app.services.penerimaan_produk import batalkan_manual
        try:
            return await batalkan_manual(db, tabel=log.table_name, baris_id=log.record_id,
                                         pelaku_id=actor_id or log.changed_by)
        except ValueError as e:
            raise UndoError(str(e)) from e
    if tag == "tutup_silo_sosoh":
        return await _undo_tutup_silo_sosoh(db, log.record_id)
    if tag and tag.startswith("barang_keluar_"):
        return await _undo_barang_keluar(db, log)

    if log.table_name == "beras_ke_silo" and log.action == "INSERT":
        return await _undo_beras_masuk_silo(db, log, actor_id=actor_id)

    t, rid, act = log.table_name, log.record_id, log.action
    if t == "drying_lots" and act == "INSERT":
        return await _undo_lot_create(db, rid)
    if t == "drying_lots" and act == "UPDATE" and log.field_name == "status":
        return await _undo_finish_drying(db, rid)
    if t == "drying_lots" and act == "UPDATE":
        return await _undo_lot_merge(db, rid, log.new_value)
    if t == "drying_moisture_logs" and act == "INSERT":
        return await _undo_last_moisture(db, rid)
    if t == "drying_cooling_logs" and act == "INSERT":
        return await _undo_last_cooling(db, rid)
    if t == "purchase_batches" and act == "INSERT":
        return await _undo_purchase(db, rid)
    if t == "purchase_batches" and act == "UPDATE":
        return await _undo_penempatan(db, rid)
    if t == "silo_storage" and act == "INSERT":
        return await _undo_masuk_silo(db, rid)
    if t == "silo_storage" and act == "UPDATE" and log.field_name == "gabung":
        return await _undo_silo_merge(db, rid)
    if t == "silo_storage" and act == "UPDATE":
        return await _undo_keluar_silo(db, rid)
    if t == "milling_process" and act == "INSERT":
        return await _undo_start_milling(db, rid)
    if t == "milling_process" and act == "UPDATE":
        return await _undo_finish_milling(db, rid)
    if t == "milling_progress_logs" and act == "INSERT":
        return await _undo_last_progress(db, rid)
    if t == "polishing_output_logs" and act == "INSERT":
        return await _undo_output_sosoh(db, rid)
    if t == "silo_moving_logs" and act == "INSERT":
        return await _undo_moving_log(db, rid)
    if t == "internal_transfers" and act == "INSERT":
        return await _undo_transfer(db, rid)
    if t == "milling_qc_logs" and act == "INSERT":
        return await _undo_last_qc(db, rid)
    if t == "milling_process_verifications":
        return await _undo_verify_output(db, rid)
    if t == "pk_purchase_batches" and act == "INSERT":
        return await _undo_pk_purchase(db, rid)
    if t == "pk_purchase_verifications":
        return await _undo_pk_verif(db, rid, log.field_name)
    if t == "pk_purchase_qc_logs" and act == "INSERT":
        return await _undo_pk_qc(db, rid)
    if t == "pk_gudang2_intakes" and act == "INSERT":
        return await _undo_pk_intake(db, rid)
    if t == "pk_tumpukan_to_silo" and act == "INSERT":
        return await _undo_pindah_tumpukan(db, rid)
    raise UndoError(
        f"Tindakan terakhir ({_TABLE_LABEL.get(t, t)}) belum bisa di-undo otomatis — "
        "fitur menyusul. Untuk sekarang koreksi lewat admin."
    )


def _cuplikan_muat_baris(log: ActivityLog) -> tuple[int, float, int | None]:
    """(id baris, berat sebelumnya, karung sebelumnya) dari cuplikan jejaknya.

    Jejak yang ditulis SEBELUM 29 September 2026 tak membawa cuplikan ini — ia
    lahir bersama jalan kembalinya. Yang tanpa cuplikan DITOLAK sambil menyebut
    sebabnya, bukan dibatalkan dengan menebak nol: baris yang dicatat ulang
    memang tidak berangkat dari nol, dan tebakan itu akan menaikkan stok atas
    karung yang masih tertulis di catatan.
    """
    medan = log.field_name or ""
    if not medan.startswith("item:") or not medan[5:].isdigit():
        raise UndoError(
            "Pencatatan muat itu tercatat sebelum jalan kembalinya ada, jadi "
            "baris mana yang berubah tidak tersimpan — koreksinya lewat Admin.")
    bagian = (log.old_value or "").split("|")
    try:
        berat = float(bagian[0] or 0)
    except ValueError:
        berat = 0.0
    karung = (int(bagian[1]) if len(bagian) > 1 and bagian[1].strip().isdigit()
              else None)
    return int(medan[5:]), berat, karung


async def _undo_barang_keluar(db: AsyncSession, log: ActivityLog) -> str:
    """Satu langkah rantai barang keluar, kembali satu langkah.

    SATU PINTU untuk keempat langkahnya, dan TAGNYA yang memilih — bukan nama
    tabel & kolom. Keempatnya adalah UPDATE pada `outgoing_records`, jadi
    tebakan dari tabel akan menjatuhkan "verifikasi" dan "pencatatan muat" ke
    penangan yang sama. Yang terjadi bukan sekadar pesan salah: membatalkan
    verifikasi padahal yang diminta pencatatan muat membuat stok tetap
    berkurang atas barang yang tak pernah naik ke truk. Kelas kesalahan yang
    sama dengan `ubah_target` vs `silo_gabung`.

    Aturan tiap langkahnya TIDAK ditulis di sini melainkan di modul barang
    keluar. Keadaan mana yang boleh dibatalkan, apa yang dikembalikan, dan
    kabar kepada siapa — itu pengetahuan rantainya, dan salinannya di dua
    berkas akan berselisih pada perubahan berikutnya.

    Langkah yang belum dikenal DITOLAK sambil menyebut namanya, bukan
    dibatalkan sebisanya: rantai ini masih tumbuh, dan penangan yang menebak
    langkah baru akan menebak persis pada hari pertama langkah itu dipakai.
    """
    from app.services import barang_keluar as bk

    langkah = (log.aksi or "")[len("barang_keluar_"):]
    rid = log.record_id
    try:
        if langkah == "perintah":
            return await bk.balik_perintah(db, rec_id=rid)
        if langkah == "muat_baris":
            item_id, berat, karung = _cuplikan_muat_baris(log)
            return await bk.balik_muat_baris(db, rec_id=rid, item_id=item_id,
                                             berat_lama=berat,
                                             karung_lama=karung)
        if langkah == "muat":
            # `old_value` NULL berarti jejak lama — sebelum cuplikan ada.
            # Kosong ("") berbeda artinya: ketukan itu memang tak mengisi satu
            # angka pun (operator mencatat per baris lebih dulu), dan
            # pembatalannya cukup membuka kembali keadaannya. Membedakan
            # keduanya penting: yang lama kalau dibuka tanpa menol-kan apa pun
            # akan berdiri di antrean dengan stok yang masih terpotong.
            if log.old_value is None:
                raise UndoError(
                    "Pencatatan muat itu tercatat sebelum jalan kembalinya "
                    "ada, jadi baris mana yang terisi tidak tersimpan — "
                    "koreksinya lewat Admin.")
            if log.field_name == "muatan_lama":
                import json
                cuplikan = json.loads(log.old_value)
                return await bk.balik_muat(db, rec_id=rid,
                                          diisi=[int(i) for i in cuplikan],
                                          cuplikan=cuplikan)
            ids = [int(x) for x in log.old_value.split(",") if x.strip().isdigit()]
            return await bk.balik_muat(db, rec_id=rid, diisi=ids)
        if langkah == "verifikasi":
            return await bk.balik_verifikasi(db, rec_id=rid)
        if langkah == "batal":
            return await bk.balik_batal(db, rec_id=rid)
    except bk.BarangKeluarError as e:
        raise UndoError(str(e.args[0]) if e.args else "Gagal membatalkan.") from None
    raise UndoError(
        f"Langkah '{langkah}' pada barang keluar belum bisa dibatalkan "
        "otomatis — koreksinya lewat Admin.")


async def _undo_betulkan_bobot(db: AsyncSession, log: ActivityLog) -> str:
    """Kembalikan bobot masuk giling ke cuplikan sebelum admin membetulkannya.

    Tanpa tag ia jatuh ke `_undo_finish_milling` — UPDATE pada
    `milling_process` — dan yang terjadi adalah giling yang sudah ditutup
    dibuka lagi, sementara bobotnya tetap yang baru. Dua kerusakan dari satu
    ketukan; pola yang sama dengan `ubah_target`.
    """
    from app.penggilingan.gudang1.services.koreksi_bobot import (
        KoreksiError, kembalikan_bobot_masuk)

    try:
        return await kembalikan_bobot_masuk(db, log.record_id, log.old_value)
    except KoreksiError as e:
        raise UndoError(str(e))


async def _undo_ubah_target(db: AsyncSession, log: ActivityLog) -> str:
    """Kembalikan target kadar air ke nilai sebelumnya — itu saja.

    Dulu perubahan target jatuh ke `_undo_lot_merge`, yang mengeluarkan batch
    TERAKHIR dari lot. Pratinjaunya berkata "lot pengeringan · 13.0"; yang
    terjadi adalah GB-02 kembali ke status "baru" tanpa lot, sementara
    targetnya tetap 13.0. Dua kerusakan sekaligus dari satu ketukan.
    """
    lot = await _lot_or_error(db, log.record_id)
    lama = log.old_value
    lot.target_kadar_air = float(lama) if lama not in (None, "", "None") else None
    sebut = f"{float(lama):g}%" if lot.target_kadar_air is not None else "kosong"
    return f"Target kadar air {lot.kode_lot} dikembalikan ke {sebut}."


async def _undo_masuk_silo_baris(db: AsyncSession, storage_id: int) -> str:
    """Batalkan SATU baris penyimpanan — yang ini, bukan yang terbaru.

    `record_id` dulu berisi id SILO, jadi pembatalan mengambil baris terbaru
    di silo itu: milik siapa pun yang terakhir mengisi. Budi membatalkan
    entrinya sendiri dan yang hilang entri Sari.
    """
    baris = await db.get(SiloStorage, storage_id)
    if baris is None:
        raise UndoError("Baris penyimpanan itu sudah tidak ada.")
    await _tolak_bila_sudah_dipakai(db, baris)
    silo = await db.get(Silo, baris.silo_id)
    if baris.drying_lot_id:
        await _revert_lot_batches(db, baris.drying_lot_id, "selesai")
    if baris.purchase_batch_id:
        b = await db.get(PurchaseBatch, baris.purchase_batch_id)
        if b is not None:
            b.status_batch = "baru"
    await db.delete(baris)
    return f"Pemasukan ke Silo {silo.nama_silo if silo else '?'} dibatalkan."


async def _undo_silo_merge_baris(db: AsyncSession, storage_id: int) -> str:
    """Sama, untuk penggabungan."""
    return await _undo_masuk_silo_baris(db, storage_id)


async def _tolak_bila_sudah_dipakai(db: AsyncSession, baris) -> None:
    """Tolak pembatalan bila isinya sudah TERPAKAI di hilir.

    Temuan QA P-K-10: pembatalan tak pernah melihat apa yang terjadi
    sesudahnya. Membatalkan pemasukan silo yang isinya sudah digiling
    meninggalkan proses giling yang sumbernya tak ada — dan angka rendemennya
    terbaca melambung tanpa ada yang tahu sebabnya.
    """
    from app.models import MillingProcessSource

    dipakai = (await db.execute(
        select(MillingProcessSource.milling_process_id)
        .where(MillingProcessSource.silo_storage_id == baris.id).limit(1)
    )).scalars().first()
    if dipakai is not None:
        proses = await db.get(MillingProcess, dipakai)
        raise UndoError(
            f"Tak bisa dibatalkan: isinya sudah dipakai giling "
            f"{proses.kode_proses if proses else f'#{dipakai}'}. "
            "Batalkan gilingnya lebih dulu, atau perbaiki lewat koreksi."
        )


async def id_log_terakhir(db: AsyncSession, user_id: int) -> int | None:
    """Id jejak terakhir milik satu orang — untuk tombol BATALKAN di kabar.

    Dipanggil tepat sesudah aksinya tersimpan, jadi yang ditemukan memang
    baris yang barusan ditulis. Id-nya dibawa ke layar supaya tombol BATALKAN
    membatalkan CATATAN ITU, bukan "yang terakhir" — antara menekan dan
    membatalkan, rekan di pos sebelah bisa saja sudah mencatat sesuatu.
    """
    return (await db.execute(
        select(ActivityLog.id)
        .where(ActivityLog.changed_by == user_id,
               ActivityLog.table_name != "undo",
               ActivityLog.dibatalkan_pada.is_(None))
        .order_by(ActivityLog.waktu_perubahan.desc(), ActivityLog.id.desc())
        .limit(1)
    )).scalars().first()


async def _log_terakhir(db: AsyncSession, cakupan: Cakupan | None):
    """Tindakan terakhir yang akan dibatalkan — SATU kueri untuk dua pemakai.

    Pratinjau dan pembatalan wajib menunjuk tindakan yang sama. Bila keduanya
    menyusun kueri sendiri-sendiri, suatu saat salah satunya akan diubah dan
    orang akan menekan tombol untuk membatalkan sesuatu yang lain dari yang
    tertulis di layar.
    """
    q = select(ActivityLog).where(
        ActivityLog.action.in_(["INSERT", "UPDATE"]),
        ActivityLog.table_name != "undo",
        # Pengelolaan organisasi tidak menggeser kandidat pembatalan
        # pekerjaan lantai; koreksi master tetap melalui Pengaturan.
        ActivityLog.table_name.not_in(("hmu_companies", "hmu_factory_sites", "hmu_warehouse_sites", "hmu_company_memberships")),
        ActivityLog.aksi.not_in(("pengaturan_perusahaan", "penetapan_perusahaan_lama")) | ActivityLog.aksi.is_(None),
        # Yang sudah dibatalkan bukan lagi "tindakan terakhir". Dulu ia hilang
        # dari tabel sehingga tak perlu disaring; sekarang ia tinggal sebagai
        # jejak, dan jejak bukan pekerjaan.
        ActivityLog.dibatalkan_pada.is_(None),
    )
    if cakupan is not None and cakupan.actor_ids is not None:
        if not cakupan.actor_ids:
            raise UndoError("Tidak ada pengguna yang cocok untuk di-undo.")
        q = q.where(ActivityLog.changed_by.in_(cakupan.actor_ids))
    if cakupan is not None and cakupan.gudang is not None:
        # Gudang CATATAN, bukan gudang orangnya hari ini. NULL tak pernah
        # cocok — catatan yang gudangnya tak diketahui tak tersapu.
        q = q.where(ActivityLog.gudang == cakupan.gudang)
    q = q.order_by(ActivityLog.waktu_perubahan.desc(), ActivityLog.id.desc()).limit(1)
    return (await db.execute(q)).scalars().first()


@dataclass
class Pratinjau:
    """Apa yang akan dibatalkan — dibaca sebelum ada yang berubah."""

    log_id: int
    tabel: str
    label: str
    ringkas: str
    oleh: str
    waktu: datetime
    didukung: bool
    terkunci: str | None = None


async def pratinjau_terakhir(
    db: AsyncSession, *, cakupan: Cakupan | None
) -> Pratinjau | None:
    """Lihat tindakan terakhir tanpa menyentuhnya. None = tidak ada.

    Jalur bot langsung membatalkan lalu memberi tahu apa yang barusan hilang.
    Di layar itu tidak cukup: tombol yang tidak menyebutkan akibatnya akan
    ditekan untuk mencoba-coba. Karena itu yang ditawarkan adalah kalimat
    lengkapnya, dan yang ditekan orang adalah kalimat itu.
    """
    log = await _log_terakhir(db, cakupan)
    if log is None:
        return None
    nama = (await db.execute(
        select(User.nama).where(User.id == log.changed_by)
    )).scalars().first()
    ringkas = (log.new_value or "").strip() or f"#{log.record_id}"
    sebab = await sebab_terkunci(db, log)
    return Pratinjau(
        log_id=log.id,
        tabel=log.table_name,
        label=label_tabel(log.table_name),
        ringkas=ringkas.split("|")[0].strip()[:60],
        oleh=nama or "?",
        waktu=log.waktu_perubahan,
        didukung=sebab is None,
        terkunci=sebab,
    )


async def undo_last(
    db: AsyncSession, *, actor, cakupan: Cakupan | None, log_id: int | None = None,
    alasan: str | None = None,
) -> str:
    """Batalkan tindakan yang DITAMPILKAN — bukan "yang terakhir" lagi.

    `log_id` datang dari pratinjau yang dibaca orangnya. Dulu tak ada: layar
    menampilkan kalimatnya, POST hanya mengirim lingkupnya, dan fungsi ini
    mencari "aksi terakhir" SEKALI LAGI saat mengeksekusi. Bila ada aksi lain
    masuk di antara melihat dan menekan — dan di pos yang sibuk itu biasa —
    yang dibatalkan adalah aksi itu. Orang membaca satu kalimat lalu
    membatalkan kalimat yang lain, tanpa satu pun tanda.

    Barisnya DIKUNCI lalu diperiksa ulang: masih yang terbaru dalam lingkup
    ini? Kalau tidak, ditolak sambil menyebut apa yang menyusul.
    """
    if log_id is not None:
        log = (await db.execute(
            select(ActivityLog).where(ActivityLog.id == log_id).with_for_update()
        )).scalars().first()
        if log is None:
            raise UndoError("Tindakan itu sudah tidak ada.")
        if log.dibatalkan_pada is not None:
            raise UndoError("Tindakan itu sudah dibatalkan sebelumnya.")

        # ── Barisnya diuji terhadap CAKUPAN, bukan cuma terhadap "terbaru" ──
        #
        # Diambil dengan id saja, dan sampai 25 September 2026 cakupan tak
        # pernah dikenakan padanya: satu-satunya pagar yang tersisa adalah
        # perbandingan dengan `terbaru` di bawah — DAN PAGAR ITU DILEWATI
        # KETIKA `terbaru is None`. Akibatnya terbalik dari yang masuk akal:
        # semakin KOSONG lingkup seseorang, semakin bebas ia membatalkan
        # pekerjaan orang lain. Operator yang belum mencatat apa pun hari ini
        # adalah yang paling leluasa. Temuan QA.
        #
        # `aksi_undo` memang memeriksa NAMA lingkup yang diminta ("Anda hanya
        # boleh membatalkan input Anda sendiri"), dan komentarnya menuliskan
        # niatnya terang-terangan: "daftar itu disaring untuk kenyamanan, dan
        # kenyamanan bukan pengamanan". Nama lingkupnya diperiksa; id lognya
        # tidak — dan id log adalah bilangan kecil berurutan.
        #
        # Kalimat penolakannya SENGAJA tak menyebut lot, nama, atau apa pun
        # dari catatan itu: yang menekan tak berhak melihatnya, dan pesan
        # galat adalah cara termurah membocorkan isi daftar orang lain.
        if cakupan is not None:
            if cakupan.actor_ids is not None and log.changed_by not in cakupan.actor_ids:
                raise UndoError("Tindakan itu bukan input Anda.")
            if cakupan.gudang is not None and log.gudang != cakupan.gudang:
                raise UndoError("Tindakan itu bukan input Anda.")

        terbaru = await _log_terakhir(db, cakupan)
        if terbaru is not None and terbaru.id != log.id:
            raise UndoError(
                f"Sudah berubah: yang terakhir sekarang "
                f"'{(terbaru.new_value or '').split('|')[0].strip()[:50]}'. "
                "Buka lagi daftarnya supaya yang dibatalkan benar-benar yang "
                "Anda maksud."
            )
    else:
        log = await _log_terakhir(db, cakupan)
    if log is None:
        label = cakupan.label if cakupan is not None else None
        suffix = f" oleh {label}" if label else ""
        raise UndoError(f"Tidak ada input terakhir yang bisa dibatalkan{suffix}.")
    # ── Batas 48 jam ──
    # Bukan aturan tampilan: angka hari kemarin sudah masuk laporan dan sudah
    # dipakai orang lain memutuskan. Membiarkannya berubah berarti laporan
    # yang sama bisa berbeda isinya tiap kali dibuka. Salah yang baru ketahuan
    # setelah lewat diperbaiki dengan catatan koreksi baru — bukan dengan
    # membatalkan yang lama.
    #
    # Dijaga DI SINI, bukan di layar: menyembunyikan tombol bukan penjagaan,
    # dan jalur bot memakai fungsi yang sama.
    from app.database import now_local

    umur = now_local() - log.waktu_perubahan
    if umur > BATAS_UNDO:
        jam = umur.total_seconds() / 3600
        raise UndoError(
            f"Tindakan itu sudah {jam:.0f} jam lalu — lewat batas "
            f"{BATAS_UNDO.total_seconds() / 3600:.0f} jam. "
            "Perbaiki dengan catatan baru, bukan dengan membatalkan yang lama."
        )
    if not bisa_dibatalkan(log):
        raise UndoError(
            f"Tindakan terakhir ({label_tabel(log.table_name)}) "
            "belum bisa dibatalkan otomatis — koreksi lewat admin."
        )

    msg = await _undo_one(db, log, actor_id=actor.id)
    # ── Jejaknya DITANDAI, bukan dihapus ──
    #
    # Dulu `db.delete(log)`, dan itu melanggar ARSITEKTUR §6: jejak audit
    # bersifat tambah-saja. Ia satu-satunya catatan siapa mengerjakan apa, dan
    # menghapusnya membuang bukti persis pada saat bukti itu dicari — "kenapa
    # angka kemarin berubah?" tak bisa dijawab bila jejaknya ikut hilang
    # bersama yang dibatalkan.
    #
    # Penandanya sekaligus mencegah pembatalan ganda, tugas yang dulu dipikul
    # penghapusan.
    t, rid = log.table_name, log.record_id
    log.dibatalkan_pada = now_local()
    log.dibatalkan_oleh = actor.id
    await log_activity(
        db, table_name="undo", record_id=rid, action="UNDO",
        changed_by=actor.id, new_value=f"undo {t}#{rid}",
        aksi="undo", alasan=alasan,
    )
    await db.commit()
    return msg


async def sebab_terkunci(db: AsyncSession, log: ActivityLog) -> str | None:
    """Uji seluruh pagar penangan dalam transaksi yang SELALU dibatalkan.

    Penangan undo memuat banyak pemeriksaan stok dan jejak lama. Menyalinnya
    ke daftar pilihan akan tertinggal lagi. Transaksi luar dimiliki fungsi
    ini; bahkan commit dari penangan hanya melepas SAVEPOINT, tidak pernah
    mengesahkan transaksi luar. Tidak ada stok, audit, atau outbox yang
    tersimpan. Nomor sequence dapat berlubang, seperti transaksi ditolak.
    """
    from sqlalchemy.ext.asyncio import AsyncSession as Sesi
    if log.dibatalkan_pada is not None:
        return "Tindakan ini sudah dibatalkan. Periksa riwayat koreksinya."
    if now_local() - log.waktu_perubahan > BATAS_UNDO:
        return "Lewat batas 48 jam. Mintakan catatan koreksi baru kepada Admin."
    if not bisa_dibatalkan(log):
        return "Jenis tindakan belum mendukung pembatalan otomatis. Mintakan koreksi kepada Admin."
    # Koneksi terpisah memastikan simulasi tidak mengubah objek ORM pemanggil.
    async with db.bind.connect() as koneksi:
        transaksi = await koneksi.begin()
        try:
            async with Sesi(bind=koneksi, join_transaction_mode="create_savepoint") as simulasi:
                from sqlalchemy import text
                await simulasi.execute(text("SET LOCAL lock_timeout = '1500ms'"))
                target = await simulasi.get(ActivityLog, log.id)
                if target is None:
                    return "Catatan sudah tidak tersedia. Buka ulang riwayat."
                await _undo_one(simulasi, target, actor_id=log.changed_by)
                await simulasi.flush()
        except UndoError as e:
            return str(e)
        except Exception:
            # Gagal memeriksa bukan izin untuk membatalkan. Eksekusi tetap
            # memeriksa seluruh aturan sekali lagi di bawah kunci baris.
            return "Kelayakan belum dapat diperiksa. Buka ulang daftar; jika tetap terkunci, hubungi Admin."
        finally:
            await transaksi.rollback()
    return None
