# Pembaca pelanggan Laravel for Rust

Satu penggantian baca: `GET /api/actions/pelanggan-kledo`. Native PadiFlow
memeriksa sesi, akses produk, perusahaan dan `can_see_financials` terlebih dahulu.
Laravel for Rust resmi **0.2.0**, dikelola Cargo dengan `Cargo.lock`, membaca
PostgreSQL langsung memakai Query Builder dan transaksi Laravel. Tidak ada
panggilan Kledo, perubahan skema, penulis, sinkronisasi atau perubahan frontend.

Kontrak tetap daftar `{value: string ID, label: nama}`; hanya kontak Kledo aktif
yang tidak dihapus, urut nama. Seluruh pilihan tetap mengikuti kontrak widget
lama. Ini bukan perubahan pagination master pelanggan. Internal REST v1 tertera
pada `contracts/openapi/pembaca-v1.json`; route internal tidak diterbitkan pada server publik.

Setiap worker Python memiliki satu anak loopback dan pool Laravel maksimal dua
koneksi (maksimal delapan untuk empat worker native). Koneksi diinisialisasi
`default_transaction_read_only=on`, timeout statement 2 detik, acquire 750 ms,
batas pembacaan 3 detik dan deadline startup 8 detik. Setiap transaksi mengecek identitas ruang perusahaan
yang sama dengan native, termasuk batas sesi lama. Bukti HMAC berumur 2 detik
hanya diterbitkan setelah otorisasi native; tidak ada cache hasil lintas request.
Readiness memakai nonce instance dan mengecek database baca-saja tanpa data bisnis.

Kegagalan proses, timeout, kontrak rusak atau flag
`PADIFLOW_RUST_PELANGGAN=0` memakai query lama. Header
`X-PadiFlow-Pelanggan-Reader` menunjukkan pembaca yang benar-benar menjawab.
Rollback kode memakai deployment baseline **6811bbd7** melalui prosedur Railway
existing; startup baseline → kandidat → baseline → kandidat writer-off diuji
pada image rebuild sintetis, bukan klaim salinan image produksi historis.
Tidak ada migrasi maupun dual-write.

Uji terarah `.github/workflows/uji-rust-pelanggan.yml` membangun image tanpa
publikasi, memakai PostgreSQL 18.6, dua database tenant sintetis, bootstrap
kanonis PadiFlow/TeraFlow terpin, browser Chromium/WebKit serta pemulihan.
Bukti membedakan ketepatan data, timing ASGI, dan image TCP; bukan angka produksi.
CI penuh tetap hanya manual dan tidak dipicu workflow ini. UI fisik iPhone/Safari,
kinerja Railway produksi, dan trafik pengguna terautentikasi nyata tidak disimulasikan
menggunakan akun produksi.

## Acuan nama operator

`GET /api/acuan` memakai router Laravel for Rust `/api/v1/acuan` dalam proses
serta pool yang sama (maksimal dua koneksi per worker native). Empat SELECT
nama plus pemeriksaan ruang, READ ONLY, tanpa cache hasil lintas request.
Pemasok/pelanggan aktif dan belum dihapus; pelanggan tanpa kontak Kledo tetap
termasuk. Semua nama silo tetap dibaca sesuai kontrak lama (termasuk arsip);
pengering selain maintenance tetap termasuk. Urutan dan pemotongan nama
Gudang tetap. Jenis barang dan waktu pembaruan disusun native, tanpa frontend
baru. Autentikasi/produk/tenant masih diperiksa native pada setiap GET.

`PADIFLOW_RUST_ACUAN=0` mengembalikan hanya Acuan ke native, pelanggan tetap
Rust. Saklar induk `PADIFLOW_RUST_PELANGGAN=0` menghentikan pembaca bersama
sehingga kedua jalur native. Payload tidak lengkap, proses mati, batas waktu
atau scope tidak cocok memakai seluruh pembaca native. Readiness Acuan
privat memerlukan nonce instance dan tidak mengembalikan data pelanggan.
Tidak ada migrasi/backfill/penulis; rollback kode ke #155 tetap kompatibel.

## Pemilih lini produksi

Satu SELECT master untuk `/api/actions/lini-produksi?jenis=...` berpindah ke
router Laravel for Rust `/api/v1/lini-produksi`, memakai pool yang sama.
Native `_is_jenis_operator` tetap dijalankan sebelum capability dan
`izin_gudang` tetap dijalankan pada aktor efektif sebelum DTO menuju UI.
Kolom warehouse_id hanya kontrak internal. Value publik tetap integer.
Filter jenis aktif/lini aktif/gudang aktif dan urutan id sama. Tidak membaca
alat sibuk, bahan atau stok; validasi Simpan tetap di writer kanonis.

Capability mengikat path+jenis; header jenis tidak boleh dipertukarkan.
Tiga jenis standar didukung; jenis baru/kustom tetap native, tanpa menolak
kontrak lama. `PADIFLOW_RUST_LINI=0` mematikan irisan ini saja. Saklar induk
pelanggan tetap saklar proses bersama. Tidak ada cache lintas request,
proses/pool baru, skema, izin atau writer. Rollback kode ke #156 kompatibel.


Pembaruan worker `/sw.js` dapat dibaca WebKit tanpa cookie. Backend tidak
menerbitkan cookie CSRF dari skrip publik ini agar nonce formulir aktif tidak
tertimpa. Halaman/formulir tetap menerbitkan nonce dan seluruh validasi POST
serta izin tetap sama; sumber frontend/worker tidak diubah. Regresi HTTP
membuktikan permintaan worker tanpa cookie tidak menerbitkan nonce, formulir
mempertahankan nonce, dan POST tanpa token ke path worker tetap ditolak.

### Riwayat QC internal (gabah basah/kering, PK hasil giling/luar, beras sosoh)

`GET /api/v1/qc` memindahkan pembacaan daftar ke Laravel for Rust 0.2.0,
langsung PostgreSQL melalui **pool dan proses reader yang sama**. Native tetap
memeriksa sesi/fitur dan menurunkan cakupan gudang dari `cakupan_fasilitas`;
parameter ditandatangani dengan capability singkat terikat actor/company/room
serta digest parameter. SQL lokasi dihasilkan dari fungsi kanonis yang sama,
dikunci hash sumber; kebijakan cermin pembelian yang dibatalkan juga mengikuti
`app.models.cermin`. Kedua hash mengikat kontrak reader; sumber yang berubah
tanpa review kembali ke Native.
Tidak ada SQL/identifier yang dikirim pengguna.

Count, pemilihan induk, semua putaran QC induk terpilih, pemilik dan asal bahan
memakai satu transaksi **READ ONLY / REPEATABLE READ**. NUMERIC melintasi DTO
sebagai teks Decimal. Penilaian QC, formatter, UI, URL, detail dan portal tetap
Native. Pagination 10/20/50/100 (20 bawaan), pencarian literal dan tie order
mengikuti kontrak lama; tidak ada pemotongan putaran per induk.

`PADIFLOW_RUST_QC=0` memulihkan kelima daftar ke pembaca Native; saklar induk
reader tetap berlaku. Timeout, payload tidak sesuai, scope tidak didukung,
worker tidak siap atau hash lokasi berbeda memicu **fallback penuh**, bukan
penggabungan data parsial. Tidak ada cache hasil lintas permintaan, writer,
izin, skema, layanan atau pool baru. Rollback kode ke #157 kompatibel karena
tidak ada migrasi/backfill. Rehearsal image adalah rebuild sumber baseline,
bukan klaim digest image produksi identik.

Gerbang manual QC ada di workflow `uji-rust-pelanggan.yml`, hanya branch
`codex/padiflow-rust-qc-*` dan input `cakupan=rilis`; bukan CI penuh. Fixture
localhost milik runner, dua perusahaan, browser Chromium/WebKit Linux, image
baseline/kandidat/baseline/flag-off, fingerprint semua tabel dan cleanup wajib.
Batasnya bukan Safari fisik atau benchmark volume produksi. Dampak panduan/
pembaruan/contoh ID dan EN: perubahan implementasi pembaca internal, tanpa
perubahan langkah operator; pemeriksaan Website terpisah, tidak otomatis terbit.

Uji arsip terarah (`scripts/rust_qc/archive_profile.py`) membandingkan SQL
Native yang ditangkap dari GET Operator dengan count/pemilihan identitas
Rust pada halaman awal, halaman terakhir, pencarian dan batas gudang yang
sama. Fixture tambahan: 2.000 induk/kategori; gabah tetap maksimum lima
sampel yang sah, PK/beras 20 putaran (140.000 tambahan seluruh kategori).
Prepared statement, p50/p95/p99 100 sampel, generic/custom-plan counters dan
EXPLAIN EXECUTE ANALYZE BUFFERS dicatat terpisah dari HTTP.
Pengelompokan seluruh riwayat sebelum LIMIT/OFFSET **tetap ada**; migrasi ini
bukan bukti query ringan untuk arsip jutaan baris atau pagination immutable
antarpermintaan. Tidak ada cursor, indeks/proyeksi/skema baru atau perubahan
konfigurasi produksi. Status/angka hasil uji hanya sah bila receipt final ada.
