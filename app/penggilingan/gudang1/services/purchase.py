"""Logika bisnis pembelian gabah (Gudang 1)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import input_time, now_local, tanggal_lokal
from app.models import Jasa, PurchaseBatch, Supplier, User
from app.models.jasa import BERJALAN, HASIL_DITAHAN_BAWAAN
from app.penggilingan.gudang1.services.timbang_link import bobot_awal_dari_tiket
from app.penggilingan.gudang1.services.timbang_link import (
    TiketSudahDipakai,
    adalah_jasa,
    ambil_tiket,
    kunci_tiket_untuk_ditaut,
)
from app.penggilingan.peta_jenis import intake_dari_jenis, is_gabah
from app.models.peristiwa import GABAH_MASUK
from app.services import peristiwa as buku
from app.services.activity_log import log_activity
from app.services.codegen import next_jasa_code, next_purchase_batch_code
from app.services.notification import create_notification
from app.services.armada import armada_dari_nomor_polisi




def _pesan_integritas(e: IntegrityError, tabel: str, kode: str) -> str:
    """Terjemahkan pelanggaran basis data jadi kalimat yang JUJUR.

    Dulu setiap `IntegrityError` di sini dilabeli "Tiket timbang ini sudah
    ditautkan ke batch lain" — apa pun sebabnya. Itu menutupi dua hal
    sekaligus. Pertama, tabrakan kode harian (P-K-01) muncul sebagai kalimat
    tentang tiket, sehingga operator mencari masalah di tempat yang salah
    seharian. Kedua, pelanggaran lain jadi tak terlihat sama sekali.

    Dibedakan menurut NAMA CONSTRAINT-nya, bukan menurut tebakan: hanya
    pelanggaran unik tautan tiket yang boleh berbunyi soal tiket.
    """
    nama = ""
    asli = getattr(e, "orig", None)
    for atribut in ("constraint_name", "diag"):
        nilai = getattr(asli, atribut, None)
        nama = nama or getattr(nilai, "constraint_name", None) or (
            nilai if isinstance(nilai, str) else "")
    nama = (nama or str(asli))[:200]

    if f"uq_{tabel}_timbangan" in nama or "timbangan_transaksi_id" in nama:
        return "Tiket timbang ini sudah ditautkan ke batch lain."
    if kode and kode in nama or "kode" in nama:
        return (f"Nomor {kode} ternyata sudah dipakai. Coba simpan sekali lagi — "
                "nomornya akan diterbitkan ulang.")
    return (f"Tersimpan gagal karena aturan basis data: {nama}. "
            "Sebutkan pesan ini ke admin bila berulang.")

async def find_or_create_supplier(db: AsyncSession, nama: str) -> tuple[Supplier, bool]:
    """Cari supplier aktif (case-insensitive). Kembalikan (supplier, dibuat_baru)."""
    nama = nama.strip()
    stmt = select(Supplier).where(
        func.lower(Supplier.nama_supplier) == nama.lower(),
        Supplier.deleted_at.is_(None),
    )
    supplier = (await db.execute(stmt)).scalars().first()
    if supplier:
        return supplier, False
    supplier = Supplier(nama_supplier=nama, status="aktif")
    try:
        # SAVEPOINT: tabrakan di sini tak boleh menggugurkan transaksi
        # pemanggil — kunci tiket yang sudah terpasang harus tetap terpasang.
        async with db.begin_nested():
            db.add(supplier)
            await db.flush()
    except IntegrityError:
        # ── Ada yang mendahului di antara "cari" dan "buat" ──
        #
        # Tiga penulis menyentuh tabel ini — jalur ini, sinkron kontak Kledo,
        # dan penyemai data uji — dan tak satu pun tahu tentang yang lain.
        # Indeks unik parsial (migrasi 0045) kini menolak yang kedua; di sini
        # penolakan itu diterjemahkan jadi "pakai yang sudah ada", bukan jadi
        # galat. Yang meminta memang cuma ingin pemasoknya, bukan barisnya.
        # Temuan QA X-20.
        supplier = (await db.execute(stmt)).scalars().first()
        if supplier is None:
            raise
        return supplier, False
    return supplier, True


async def count_batches_on(db: AsyncSession, tgl: date) -> int:
    stmt = (
        select(func.count())
        .select_from(PurchaseBatch)
        .where(PurchaseBatch.tanggal_pembelian == tgl)
    )
    return (await db.execute(stmt)).scalar_one()


@dataclass
class CreatedBatch:
    batch: PurchaseBatch
    #: Kosong untuk barang JASA: tak ada yang menjual, jadi tak ada pemasok.
    #: Pemanggil yang membaca `.supplier.nama_supplier` tanpa memeriksa ini akan
    #: pecah pada tiket jasa pertama — pakai `pemilik` atau `nama_pihak()`.
    supplier: Supplier | None
    supplier_created: bool
    #: Pesanan jasa yang memiliki barangnya — None untuk barang pabrik.
    #: `jasa_baru` menandai pesanan yang LAHIR dari pencatatan ini, supaya
    #: kalimat balasannya bisa menyebut kodenya ("pesanan baru JAS-…") alih-alih
    #: diam tentang nomor yang akan ditanyakan pelanggan nanti.
    jasa: "Jasa | None" = None
    jasa_baru: bool = False


async def cari_pelanggan_by_nama(db: AsyncSession, nama: str):
    """Cari pelanggan aktif (case-insensitive) — BACA SAJA, tak pernah membuat.

    SATU aturan pencocokan, dipakai di SINI dan oleh layar (`jasa.
    pelanggan_tiket`) yang perlu tahu "nama bebas ini sudah pernah jadi
    pelanggan?" tanpa berhak membuat barisnya — kartu antrean digambar tiap
    kali layar dibuka, dan membuat baris `pelanggan` dari layar yang cuma
    DILIHAT akan melahirkan pelanggan tanpa ada truk yang benar-benar datang.
    `find_or_create_pelanggan` di bawah memanggil ini dulu, sebelum membuat.
    """
    from app.models import Pelanggan

    nama = (nama or "").strip()
    if not nama:
        return None
    stmt = select(Pelanggan).where(
        func.lower(Pelanggan.nama_pelanggan) == nama.lower(),
        Pelanggan.deleted_at.is_(None),
    )
    return (await db.execute(stmt)).scalars().first()


async def find_or_create_pelanggan(db: AsyncSession, nama: str) -> tuple:
    """Cari pelanggan aktif (case-insensitive), buat bila belum ada.

    ⚠ KENAPA INI ADA, dan kenapa ia tidak sama bahayanya dengan pemasok palsu.
    Pos Timbang sengaja mengizinkan nama pemilik DIKETIK BEBAS: cermin
    `pelanggan` disegarkan dari Kledo sekali seminggu, jadi pelanggan yang baru
    dibuat hari ini memang bisa belum ada di daftar — dan borang yang menolaknya
    akan menghentikan truk di halaman sampai sinkronisasi berikutnya.

    Pesanan jasa, di sisi lain, WAJIB menunjuk baris pelanggan: tanpa itu
    barangnya tak punya alamat untuk dikembalikan, dan pesanannya tak bisa
    ditutup. Jadi salah satu harus mengalah, dan yang mengalah bukan truknya.

    Bedanya dengan `find_or_create_supplier` (yang spek larang dipakai untuk
    jasa): pemasok palsu MENIPU ANGKA — ia ikut ke skor pemasok, laporan
    pembelian, dan HPP sebagai pembelian yang tak pernah terjadi. Baris
    pelanggan dari nama yang diketik tidak menipu apa pun: ia memang pelanggan
    yang memang menitipkan barang. Risikonya cuma KEMBAR dengan baris Kledo
    yang ejaannya beda — merugikan, tetapi bisa dibereskan belakangan, dan jauh
    lebih murah daripada muatan yang tak bisa dicatat.

    `kledo_contact_id` dibiarkan KOSONG, dan itu penting: sinkronisasi mingguan
    memakai kolom itu untuk mengenali barisnya sendiri, jadi baris ini tak akan
    ditimpa — dan ia terbaca sebagai "belum tertaut Kledo" oleh siapa pun yang
    membereskan kembarannya nanti.
    """
    from app.models import Pelanggan

    nama = (nama or "").strip()
    ada = await cari_pelanggan_by_nama(db, nama)
    if ada is not None:
        return ada, False
    baru = Pelanggan(nama_pelanggan=nama, status="aktif")
    try:
        # SAVEPOINT — tabrakan di sini tak boleh menggugurkan transaksi
        # pemanggil: kunci tiket yang sudah terpasang harus tetap terpasang.
        # Pelajaran yang sama sudah dibayar di `find_or_create_supplier`.
        async with db.begin_nested():
            db.add(baru)
            await db.flush()
    except IntegrityError:
        ada = (await db.execute(stmt)).scalars().first()
        if ada is None:
            raise
        return ada, False
    return baru, True


async def pesanan_jasa_dari_tiket(
    db: AsyncSession, *, user: User, tiket: dict,
) -> tuple[Jasa, bool]:
    """Pesanan jasa untuk tiket ini: yang ditunjuknya, atau yang baru lahir.

    ⚠ PESANANNYA LAHIR DI SINI, BUKAN DI POS TIMBANG, dan ada tiga sebab —
    yang ketiga yang menentukan:

      a. batas antar-app utuh: tugas Pos Timbang menjawab "apa yang masuk dan
         berapa"; pesanan jasa objek produksi;
      b. arah tautannya memang sudah begitu hari ini —
         `purchase_batches.timbangan_transaksi_id` ditulis di sini, bukan di
         sana. Jasa tidak memperkenalkan arah baru;
      c. **tiket bisa dibatalkan atau direvisi** (`status_transaksi='VOID'`,
         `jumlah_revisi`, `void_alasan` — semuanya sudah ada). Tiket batal yang
         sudah melahirkan pesanan meninggalkan pesanan YATIM: ia berdiri di
         daftar menuntut barang yang tak pernah ada. Kalau pesanannya lahir
         saat operator produksi menerimanya, tiket batal tak melahirkan apa pun.

    SATU PESANAN, BEBERAPA TRUK. Tiket yang menunjuk pesanan berjalan ikut ke
    pesanan itu — itulah gunanya `timbangan_transaksi.jasa_id`. Pak Budi yang
    menjasakan 24 ton dengan truk 12 ton punya dua tiket dan SATU pesanan;
    tanpa penunjuk itu ia punya dua pesanan, dan `pastikan_satu_jasa()` akan
    menolak menggiling keduanya bersama — benar menurut aturannya, salah
    menurut kenyataannya.
    """
    pelanggan_id = tiket.get("pelanggan_id")
    if pelanggan_id is None:
        # Nama diketik bebas di Pos Timbang — pelanggan baru yang belum sampai
        # ke cermin Kledo. Barisnya dibuat di sini; lihat
        # `find_or_create_pelanggan` untuk kenapa ini tidak sama bahayanya
        # dengan pemasok palsu.
        nama = (tiket.get("pihak_nama") or "").strip()
        if not nama:
            raise ValueError(
                "Tiket jasa ini tak menyebut pemilik barangnya sama sekali — "
                "tak ada alamat untuk mengembalikan barangnya. Lengkapi "
                "pemiliknya di Pos Timbang dulu.")
        pel, _baru = await find_or_create_pelanggan(db, nama)
        pelanggan_id = pel.id

    tunjuk = tiket.get("jasa_id")
    if tunjuk is not None:
        pesanan = await db.get(Jasa, int(tunjuk))
        if pesanan is None:
            raise ValueError(
                "Tiket menunjuk pesanan jasa yang tidak ada. Perbaiki tiketnya "
                "di Pos Timbang, atau buat pesanan baru.")
        # Dua pemeriksaan, dan keduanya pernah jadi kerusakan di tempat lain:
        # pesanan milik ORANG LAIN akan menyerahkan barang ke yang salah, dan
        # pesanan yang sudah ditutup akan dibuka kembali oleh barang yang
        # datang — notanya sudah dipegang pelanggan.
        if pesanan.pelanggan_id != int(pelanggan_id):
            raise ValueError(
                f"Pesanan {pesanan.kode} milik pelanggan lain. Tiket ini tak "
                "boleh ditambahkan ke sana.")
        if pesanan.status != BERJALAN:
            raise ValueError(
                f"Pesanan {pesanan.kode} sudah {pesanan.status} — tak bisa "
                "menerima barang lagi. Buat pesanan baru.")
        return pesanan, False

    pesanan = Jasa(
        kode=await next_jasa_code(db, tanggal_lokal(
            tiket.get("timbang1_waktu") or now_local())),
        pelanggan_id=int(pelanggan_id),
        # CUPLIKAN, bukan pembacaan kebijakan yang berlaku — lihat
        # `Jasa.hasil_ditahan`.
        hasil_ditahan=HASIL_DITAHAN_BAWAAN,
        status=BERJALAN,
        dibuat_oleh_id=user.id,
    )
    db.add(pesanan)
    await db.flush()
    return pesanan, True


async def pesanan_jasa_manual(
    db: AsyncSession, *, user: User, pelanggan_id: int | None = None, jasa_id: int | None = None,
) -> tuple[Jasa, bool, str]:
    """Pesanan jasa untuk titipan TANPA tiket: `(pesanan, baru, nama pelanggan)`.

    Tepat satu yang diisi: `jasa_id` menambah pesanan berjalan, `pelanggan_id`
    membuka pesanan baru. Aturannya tetap satu, di `pesanan_jasa_dari_tiket`.

    Pesanannya dikunci sampai barangnya tersimpan. Tanpa itu pesanan bisa
    ditutup atau dibatalkan di sela pemeriksaan dan pencatatan, dan barangnya
    berdiri pada pesanan yang sudah tidak berjalan."""
    from app.models import Pelanggan
    from app.services.jasa import kunci_jasa

    if jasa_id is not None:
        await kunci_jasa(db, jasa_id)
        pesanan = await db.get(Jasa, jasa_id, populate_existing=True)
        if pesanan is None:
            raise ValueError("Pesanan jasa tidak ditemukan. Pilih lagi dari daftar.")
        pelanggan_id = pesanan.pelanggan_id
    pelanggan = await db.scalar(select(Pelanggan).where(Pelanggan.id == pelanggan_id))
    if pelanggan is None or (jasa_id is None and (
            pelanggan.deleted_at is not None or pelanggan.status != "aktif")):
        raise ValueError("Pelanggan tidak ditemukan atau tidak aktif. Pilih lagi dari daftar.")
    pesanan, baru = await pesanan_jasa_dari_tiket(
        db, user=user, tiket={"pelanggan_id": pelanggan.id, "jasa_id": jasa_id})
    return pesanan, baru, pelanggan.nama_pelanggan


async def create_purchase_batch(
    db: AsyncSession,
    *,
    user: User,
    warehouse_id: int | None = None,
    nama_supplier: str | None,
    berat_kg: float,
    kondisi_gabah: str,
    no_polisi_truk: str | None,
    kadar_air_awal_persen: float | None,
    tanggal: date | None = None,
    jam: time | None = None,
    kunci_kiriman: str | None = None,
    titipan: dict | None = None,
) -> CreatedBatch:
    """Buat batch gabah TANPA tiket timbang + audit.

    `titipan` (`pelanggan_id` atau `jasa_id`) menjadikannya barang jasa: milik
    pelanggan, dan `nama_supplier` tidak dipakai. Pemasok TIDAK pernah dibuat
    dari nama pelanggan, sebab itu akan terbaca sebagai pembelian.

    `kunci_kiriman` (dipakai layar) mencatatnya lewat peristiwa `gabah_masuk`
    yang sama dengan jalur tiket. Tanpa tiket tak ada indeks unik yang menolak
    truk yang sama dicatat dua kali karena simpan ditekan ulang saat jaringan
    putus; kunci inilah satu-satunya penggantinya.

    `tanggal`/`jam` opsional untuk backdate (isi mundur); default sekarang.

    TIDAK ADA batas jumlah batch per hari. Dulu ada — tiga — dan pemilik
    menegaskan batas itu tak pernah ada dalam pekerjaannya: berapa truk yang
    datang hari itu ditentukan panen, bukan oleh aplikasi. Yang lebih buruk,
    batasnya menolak dengan melemparkan ANGKA-nya saja, jadi operator truk
    keempat berhenti bekerja di depan lembar galat bertuliskan "3".
    """
    if kunci_kiriman:
        await buku.antre_kiriman(db, kunci_kiriman)
        ada = await _batch_dari_kunci(db, kunci_kiriman)
        if ada is not None:
            return CreatedBatch(
                batch=ada, supplier_created=False,
                supplier=await db.get(Supplier, ada.supplier_id) if ada.supplier_id else None,
                jasa=await db.get(Jasa, ada.jasa_id) if ada.jasa_id else None)

    now = input_time(tanggal, jam)  # BackdateError bila di masa depan
    armada = await armada_dari_nomor_polisi(db, no_polisi_truk)

    supplier, created, jasa_ini, jasa_baru, pelanggan = None, False, None, False, None
    if titipan is None:
        supplier, created = await find_or_create_supplier(db, nama_supplier)
        sebut = supplier.nama_supplier
    else:
        jasa_ini, jasa_baru, pelanggan = await pesanan_jasa_manual(db, user=user, **titipan)
        sebut = f"JASA {jasa_ini.kode} {pelanggan}"

    hari = tanggal_lokal(now)
    kode = await next_purchase_batch_code(db, hari)
    plat = armada.nomor_polisi if armada else no_polisi_truk
    e = None
    if kunci_kiriman:
        e = await buku.catat(
            db, jenis=GABAH_MASUK, pelaku_id=user.id, kunci_kiriman=kunci_kiriman, waktu=now,
            muatan={"warehouse_id": warehouse_id, "kode_batch": kode,
                    "timbangan_transaksi_id": None,
                    "supplier_id": supplier.id if supplier else None,
                    "nama_supplier": supplier.nama_supplier if supplier else None,
                    "jasa_id": jasa_ini.id if jasa_ini else None,
                    "jasa_kode": jasa_ini.kode if jasa_ini else None,
                    "pelanggan_id": jasa_ini.pelanggan_id if jasa_ini else None,
                    "nama_pelanggan": pelanggan,
                    "berat_kg": berat_kg, "sumber_berat": "manual",
                    "kondisi": kondisi_gabah, "no_polisi": plat,
                    "kadar_air_awal_persen": kadar_air_awal_persen,
                    "tanggal": hari, "waktu": now})
        if not e.baru:
            # Batch hidupnya sudah dicari di atas, jadi yang tersisa: dibatalkan.
            raise ValueError("Penerimaan ini sudah pernah dicatat lalu dibatalkan. "
                             "Buka formulir baru untuk mencatat lagi.")
    batch = PurchaseBatch(
        peristiwa_id=e.id if e else None,
        warehouse_id=warehouse_id,
        kode_batch=kode,
        # TEPAT SATU dari keduanya: `ck_purchase_batches_beli_atau_jasa`.
        supplier_id=supplier.id if supplier else None,
        jasa_id=jasa_ini.id if jasa_ini else None,
        berat_total_kg=berat_kg,
        no_polisi_truk=plat,
        armada_id=armada.id if armada else None,
        kondisi_gabah=kondisi_gabah,
        kadar_air_awal_persen=kadar_air_awal_persen,
        tanggal_pembelian=hari,
        waktu_pembelian=now,
        input_by=user.id,
        status_batch="baru",
        flag_unverified=True,
    )
    db.add(batch)
    await db.flush()
    if e is not None:
        e.proyeksi.purchase_batch_id = batch.id
        if jasa_baru:
            jasa_ini.peristiwa_id = e.id

    await log_activity(
        db,
        table_name="purchase_batches",
        record_id=batch.id,
        action="INSERT",
        changed_by=user.id,
        new_value=f"{kode} | {sebut} | {berat_kg:.0f}kg | {kondisi_gabah}",
    )
    # Kabar "menunggu verifikasi harga" DIBUANG 28 September 2026: harga keluar
    # dari Pos Produksi (keputusan pemilik), jadi tak ada lagi yang bisa
    # mengerjakannya di sini. Kabar yang menagih pekerjaan yang tak punya
    # pintu akan dibaca, ditekan, lalu diabaikan selamanya.

    await db.commit()
    await db.refresh(batch)
    return CreatedBatch(batch=batch, supplier=supplier, supplier_created=created,
                        jasa=jasa_ini, jasa_baru=jasa_baru)


async def create_purchase_batch_dari_timbang(
    db: AsyncSession,
    *,
    user: User,
    warehouse_id: int | None = None,
    timbangan_transaksi_id: int,
    kadar_air_awal_persen: float | None = None,
    kondisi_gabah: str | None = None,
    tanggal: date | None = None,
    jam: time | None = None,
    kunci_kiriman: str | None = None,
) -> CreatedBatch:
    """Buat batch gabah DARI tiket TIMBANG (aplikasi terpisah, DB terintegrasi).

    Operator hanya memilih tiket; SUPPLIER, BOBOT, NOPOL diturunkan dari timbang (tak
    diinput ulang → cegah dobel). Bobot & `sumber_berat` ikut tiket: NOTA bila ada,
    selain itu REAL timbang. `timbangan_transaksi_id` UNIQUE → satu tiket satu batch.

    **Jalur PERISTIWA (Tahap 3, aksi pertama yang dipindahkan).** Satu
    transaksi: kunci tiket (FOR UPDATE) → pemeriksaan → nomor dari penghitung
    atomik → peristiwa `gabah_masuk` (kunci kiriman idempoten) → proyeksi
    `proyeksi_gabah_masuk` (constraint: satu tiket satu pencatatan hidup) →
    cermin `purchase_batches` untuk layar lama → jejak & notifikasi → commit.
    Gagal di mana pun = tak ada yang tersimpan, termasuk nomornya.

    `kunci_kiriman` dari klien (bila ada) membuat kiriman ulang mengembalikan
    batch yang sama; tanpa itu kuncinya diturunkan dari tiket dan urutan
    pencatatannya.
    """
    # Kunci dulu, baru baca. Urutannya penting: pemeriksaan "tiket ini sudah
    # dipakai?" yang dilakukan sebelum kunci terpasang selalu bisa disalip.
    try:
        await kunci_tiket_untuk_ditaut(db, timbangan_transaksi_id)
    except TiketSudahDipakai as e:
        raise ValueError(str(e))
    tiket = await ambil_tiket(db, timbangan_transaksi_id)
    if tiket is None:
        raise ValueError(
            "Tiket timbang tidak ditemukan atau sudah dibatalkan/ditutup paksa."
        )
    if tiket.get("arah") != "MASUK":
        raise ValueError("Tiket timbang bukan barang MASUK.")
    # Komoditasnya diperiksa DI SINI, bukan hanya di daftar pilihan mini-app.
    # Daftar itu memang sudah menyaring, tetapi ia hanya menentukan apa yang
    # mudah dipilih — bukan apa yang bisa dikirim. Tiket PK yang id-nya
    # dikirim ke jalur gabah dulu lolos utuh dan menjadi batch gabah.
    if not is_gabah(tiket.get("jenis_kode", "")):
        raise ValueError("Tiket ini bukan gabah masuk.")
    # Bobot boleh belum ada (batch dibuat saat bongkar). Referensi bobot = tiket:
    # nota bila ada, selain itu netto timbang. Kosong → status "menunggu bobot",
    # diisi otomatis oleh sinkronisasi saat tiket punya bobot (nota/timbang-2).
    # Tiga keadaan (QA P6, 21 September 2026): pasti / perkiraan dari tara
    # truk yang sama / tak diketahui. Lihat `bobot_awal_dari_tiket`.
    berat, sumber, berat_perkiraan = await bobot_awal_dari_tiket(db, tiket)
    ada_bobot = berat is not None

    # WAKTU KEDATANGAN DIAMBIL DARI TIKET, bukan dari saat operator mengetik.
    #
    # Truk ditimbang saat ia tiba; pencatatannya di produksi bisa menyusul
    # sejam kemudian — atau berhari-hari, pada tiket susulan. Memakai jam
    # ketik berarti laporan "jam kedatangan gabah" menggambarkan kebiasaan
    # mengetik, bukan kebiasaan truk datang, dan atas dasar itulah giliran
    # jaga diatur.
    #
    # `timbang1_waktu` = penimbangan pertama, yaitu truk masuk bermuatan.
    # Bila tiket tak punya (data lama), barulah jatuh ke jam sekarang.
    now = tiket.get("timbang1_waktu") or input_time(tanggal, jam)
    if tanggal or jam:            # operator menyebut waktunya sendiri — itu menang
        now = input_time(tanggal, jam)
    # ── DIBELI atau DITITIPKAN — dan jalannya berpisah di sini ──
    #
    # ⚠ CABANG JASA HARUS LEBIH DULU, dan sebabnya bukan kerapian. Cabang lama
    # di bawah berbunyi "tak ada supplier_id → CARI ATAU BUAT dari nama pihak",
    # dan tiket jasa memang tak punya `supplier_id`. Tanpa cabang ini, tiket
    # jasa pertama akan melahirkan baris `suppliers` bernama pelanggan — lalu
    # supplier palsu itu ikut ke `timbangan_skor_supplier`, laporan pembelian,
    # dan HPP: tiga tempat yang menghitung barang yang tak pernah dibeli sebagai
    # pembelian, dan ketiganya baru terbaca salah berbulan-bulan kemudian.
    jasa_ini: Jasa | None = None
    jasa_baru = False
    supplier: Supplier | None = None
    created = False
    if adalah_jasa(tiket):
        pass                      # pesanannya dibuat sesudah pemeriksaan ulang
    elif tiket.get("supplier_id"):
        supplier = await db.get(Supplier, tiket["supplier_id"])
    else:
        nama = tiket.get("nama_supplier") or tiket.get("pihak_nama") or "Tanpa Nama"
        supplier, created = await find_or_create_supplier(db, nama)

    _info = intake_dari_jenis(tiket.get("jenis_kode", ""))
    kondisi = kondisi_gabah or (_info.kondisi if _info and _info.kondisi else "basah")
    # ── Tanggalnya tanggal JAKARTA, bukan tanggal UTC ──
    #
    # `now` di jalur ini datang dari basis data (`timbang1_waktu`), dan
    # asyncpg mengembalikan timestamptz sebagai datetime ber-UTC. Mengambil
    # `.date()` langsung memberi tanggal UTC: truk yang ditimbang 05:30 WIB
    # tanggal 11 dibukukan GB-20260910-01, sementara nota timbangnya
    # bertanggal 11 — dan rekap harian kedua sistem tak pernah cocok.
    hari = tanggal_lokal(now)

    # ── Kiriman ulang? Peristiwanya sudah ada → kembalikan batch yang sama ──
    if kunci_kiriman:
        ada = await _batch_dari_kunci(db, kunci_kiriman)
        if ada is not None:
            from app.services.cakupan_fasilitas import lokasi
            if warehouse_id is not None and await db.scalar(select(lokasi(PurchaseBatch)).where(PurchaseBatch.id==ada.id))!=warehouse_id:
                raise ValueError('Penerimaan sudah tercatat pada gudang berbeda. Periksa catatan tersimpan.')
            # Kiriman ULANG: pesanannya — kalau ada — sudah lahir di kiriman
            # pertama. Membuatnya lagi di sini berarti satu truk melahirkan dua
            # pesanan hanya karena jaringannya buruk.
            return CreatedBatch(
                batch=ada, supplier=supplier, supplier_created=False,
                jasa=(await db.get(Jasa, ada.jasa_id) if ada.jasa_id else None))
    else:
        urutan = await buku.jumlah_jenis(db, GABAH_MASUK, "timbangan_transaksi_id",
                                         timbangan_transaksi_id)
        kunci_kiriman = f"{GABAH_MASUK}:tiket:{timbangan_transaksi_id}:{urutan + 1}"

    # Pesanan jasa dibuat SESUDAH pemeriksaan kiriman ulang di atas dan SEBELUM
    # peristiwanya dicatat: muatan buku besar menyebut kodenya, dan buku besar
    # itu TAMBAH-SAJA — kode yang menyusul tak bisa ditambalkan ke sana.
    if adalah_jasa(tiket):
        jasa_ini, jasa_baru = await pesanan_jasa_dari_tiket(db, user=user, tiket=tiket)

    kode = await next_purchase_batch_code(db, hari)
    muatan = {
        "warehouse_id": warehouse_id,
        "kode_batch": kode, "timbangan_transaksi_id": timbangan_transaksi_id,
        "tiket_kode": tiket.get("kode"),
        "supplier_id": supplier.id if supplier else None,
        "nama_supplier": supplier.nama_supplier if supplier else None,
        # Pemiliknya ikut ke buku besar, dan NAMANYA ikut juga. Muatan peristiwa
        # tak boleh bergantung pada tabel lain untuk bisa dibaca: pesanan boleh
        # dibatalkan, pelanggan boleh berubah nama di cermin Kledo, dan baris
        # buku besar yang artinya bergeser mengikuti tabel lain bukan lagi
        # catatan tentang apa yang terjadi.
        "jasa_id": jasa_ini.id if jasa_ini else None,
        "jasa_kode": jasa_ini.kode if jasa_ini else None,
        "pelanggan_id": tiket.get("pelanggan_id"),
        "nama_pelanggan": tiket.get("nama_pelanggan"),
        "berat_kg": berat, "sumber_berat": sumber,
        "kondisi": kondisi, "no_polisi": tiket.get("nomor_polisi"),
        "kadar_air_awal_persen": kadar_air_awal_persen, "tanggal": hari, "waktu": now,
    }
    try:
        e = await buku.catat(db, jenis=GABAH_MASUK, pelaku_id=user.id, kunci_kiriman=kunci_kiriman,
                             muatan=muatan, waktu=now)
    except IntegrityError as e_:
        raise ValueError(_pesan_integritas(e_, "proyeksi_gabah_masuk", kode))
    if not e.baru:
        ada = await _batch_dari_kunci(db, kunci_kiriman)
        if ada is not None:
            if warehouse_id is not None and ada.warehouse_id not in (None,warehouse_id):
                raise ValueError("Penerimaan sudah tercatat pada gudang berbeda.")
            return CreatedBatch(batch=ada, supplier=supplier, supplier_created=False,
                                jasa=jasa_ini)

    armada = await armada_dari_nomor_polisi(db, tiket.get("nomor_polisi"), dari_tiket_lama=True)

    # Cermin untuk layar & laporan lama — bentuknya persis seperti sebelum
    # Tahap 3, ditambah penunjuk ke peristiwanya.
    batch = PurchaseBatch(
        warehouse_id=warehouse_id,
        kode_batch=kode,
        # TEPAT SATU dari keduanya — `ck_purchase_batches_beli_atau_jasa`.
        supplier_id=supplier.id if supplier else None,
        jasa_id=jasa_ini.id if jasa_ini else None,
        berat_total_kg=berat,  # None = menunggu bobot (disinkron dari tiket)
        no_polisi_truk=armada.nomor_polisi if armada else tiket.get("nomor_polisi"),
        armada_id=armada.id if armada else None,
        kondisi_gabah=kondisi,
        kadar_air_awal_persen=kadar_air_awal_persen,
        tanggal_pembelian=hari,
        waktu_pembelian=now,
        input_by=user.id,
        status_batch="baru",
        flag_unverified=True,
        timbangan_transaksi_id=timbangan_transaksi_id,
        sumber_berat=sumber,
        berat_perkiraan_kg=berat_perkiraan,
        peristiwa_id=e.id,
    )
    db.add(batch)
    try:
        await db.flush()
    except IntegrityError as e_:
        await db.rollback()
        raise ValueError(_pesan_integritas(e_, "purchase_batches", kode))
    # Penunjuk cermin di proyeksi — objeknya sudah di tangan, tanpa kueri baru.
    getattr(e, "proyeksi", None) and setattr(e.proyeksi, "purchase_batch_id", batch.id)

    b_str = (f"{'± ' if sumber == 'perkiraan' else ''}{berat:.0f}kg ({sumber})"
             if ada_bobot else "menunggu bobot")
    pihak = (f"JASA {jasa_ini.kode} {tiket.get('nama_pelanggan') or ''}".strip()
             if jasa_ini else supplier.nama_supplier)
    await log_activity(
        db, table_name="purchase_batches", record_id=batch.id, action="INSERT",
        changed_by=user.id,
        new_value=f"{kode} | {pihak} | {b_str} | timbang {tiket['kode']}",
    )
    # Kabar "menunggu verifikasi harga" DIBUANG 28 September 2026: harga keluar
    # dari Pos Produksi (keputusan pemilik), jadi tak ada lagi yang bisa
    # mengerjakannya di sini. Kabar yang menagih pekerjaan yang tak punya
    # pintu akan dibaca, ditekan, lalu diabaikan selamanya.

    # Pesanan yang baru lahir menunjuk peristiwa yang melahirkannya — di
    # transaksi yang sama, supaya tak pernah ada pesanan tanpa asal usul.
    if jasa_baru and jasa_ini is not None:
        jasa_ini.peristiwa_id = e.id

    await db.commit()
    await db.refresh(batch)
    return CreatedBatch(batch=batch, supplier=supplier, supplier_created=created,
                        jasa=jasa_ini, jasa_baru=jasa_baru)


async def _batch_dari_kunci(db: AsyncSession, kunci_kiriman: str) -> PurchaseBatch | None:
    """Cermin batch dari peristiwa berkunci ini — untuk kiriman ulang."""
    from app.models import Peristiwa

    return (await db.execute(
        select(PurchaseBatch).join(Peristiwa, Peristiwa.id == PurchaseBatch.peristiwa_id)
        .where(Peristiwa.kunci_kiriman == kunci_kiriman)
    )).scalars().first()


async def undo_purchase_batch(db: AsyncSession, *, batch_id: int, user: User) -> bool:
    """Batalkan batch dalam jendela waktu (default 15 menit) bila belum diproses.

    Kembalikan True jika berhasil dibatalkan.
    """
    from app.services.barang_keluar import _kunci_saldo_keluar
    from app.models.retur_supplier import ReturSupplierItem
    await _kunci_saldo_keluar(db)
    if await db.scalar(select(ReturSupplierItem.id).where(ReturSupplierItem.purchase_batch_id==batch_id).limit(1)):
        return False  # FK dan riwayat sumber dipertahankan, termasuk pengajuan batal.
    batch = await db.get(PurchaseBatch, batch_id)
    if batch is None:
        return False

    window = timedelta(minutes=settings.undo_window_minutes)
    if now_local() - batch.waktu_pembelian > window:
        return False
    if batch.status_batch != "baru":
        return False  # sudah ada transaksi lanjutan (mis. masuk lot/silo)

    await log_activity(
        db,
        table_name="purchase_batches",
        record_id=batch.id,
        action="DELETE",
        changed_by=user.id,
        old_value=batch.kode_batch,
        alasan="Dibatalkan operator dalam jendela undo",
    )
    await db.delete(batch)
    await db.commit()
    return True
