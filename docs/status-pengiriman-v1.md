# Kandidat API status verifikasi Pengiriman

Baseline PadiFlow: `cf35392d95abd573ad650b447214bdc86e0add1b` (#158).
TeraFlow tetap v138/#39; tidak ada perubahan halaman atau pemanggilnya.

GET `/internal/pengiriman/v1/tiket/{tid}/status` adalah pembaca milik
PadiFlow. Kontrak lengkap: `contracts/openapi/pengiriman-status-v1.json`.
Semua penulis, muatan aktual, snapshot timbang, verifikasi, cetak, perangkat,
izin dan migrasi tetap. Tidak ada harga/HPP/nama pelanggan pada respons ini.

## Lapisan dan proses

- `app/web/internal_pengiriman_status.py`: adapter autentikasi kanonis
  layanan/manusia yang masih Native, penerbit bukti internal berumur pendek,
  validasi respons, dan komposisi HTTP publik. Controller tidak memindahkan
  aturan ke frontend. Seluruh sesi auth ditutup sebelum RPC.
- `backend/src/presentation/{endpoints,controllers}/pengiriman_status.rs`: endpoint/controller
  Laravel Rust; controller memanggil use case dan memetakan respons HTTP.
- `backend/src/business/{use_cases,services}/pengiriman_status.rs`: use case melalui kontrak
  repository; pengelompokan status bebas HTTP/ORM/koneksi.
- `backend/src/persistence/{repositories,dao}/pengiriman_status.rs`: query hanya pada tabel
  PadiFlow `outgoing_records`, `kiriman_keluar` dan metadata ruang PadiFlow.
  Tidak membaca tabel tiket TeraFlow atau database lain.
- Launcher dan kolam koneksi pembaca (`backend/src/bootstrap/pembaca.rs`) dipakai kembali.
  Tidak menambah proses/layanan/pool atau memindahkan modul lama massal.
  Ini belum penyelesaian restrukturisasi seluruh backend lama.

Pool tetap maksimum dua koneksi; pembacaan status berada dalam transaksi
REPEATABLE READ, READ ONLY. Pagar perusahaan diperiksa setiap transaksi.
Batas waktu statement lama 2 detik dan batas handler 3 detik dipertahankan.
Tidak menambah cache lintas permintaan, indeks atau tabel.

## Makna status

| kode | arti |
| --- | --- |
| `belum` | Tidak ada perintah aktif tertaut pada referensi tiket ini; termasuk seluruh perintah dibatalkan. Bukan bukti tiket TeraFlow tidak ada. |
| `menunggu` | Satu perjalanan aktif, masih ada perintah berstatus perintah/dimuat. |
| `terverifikasi` | Satu perjalanan aktif dan semua perintah aktif selesai. |
| `tidak_pasti` | Skema belum siap, hubungan perjalanan ambigu, status di luar katalog, atau batas baca terlampaui. Daftar perintah tidak dikirim parsial. |

Aturan COALESCE tautan dan perjalanan legacy mengikuti pembaca TeraFlow
lama. Setiap perintah legacy tanpa `kiriman_id` dianggap perjalanan sendiri.
Anggota `batal` tidak masuk status agregat. Kegagalan SQL/RPC bukan `belum`:
HTTP 503 dengan `READ_UNAVAILABLE`, tanpa payload sukses atau daftar nol.

Pembatas defensif baru: paling banyak 1.001 baris dibaca untuk mendeteksi
lebih dari 1.000; bila terlampaui, respons `tidak_pasti/batas_baca`, bukan
menghitung status dari subset. Status di luar katalog juga fail-closed.
Ini harus dipertahankan/dinilai saat review, bukan diklaim parity untuk
data di luar kontrak. LIMIT membatasi materialisasi; tidak membuktikan SQL
berbiaya konstan pada arsip besar. Tidak ada klaim speedup.

`checked_at` adalah waktu respons pemeriksaan, bukan waktu verifikasi atau
janji keadaan final. Tautan hanya relatif `/barang-keluar/{id}` dari perintah
yang lolos pembacaan perusahaan. Tidak menautkan atau memverifikasi apa pun
ketika dibuka. Semua respons data menggunakan `private, no-store`.

## Akses

Wajib token layanan, company/ruang eksplisit yang sama dengan konfigurasi
server, ID akun bersama, dan versi token sesi yang sudah divalidasi oleh
pemanggil. API memeriksa ulang akun, versi token, pengguna, integrasi dan
hak kedua produk dari DB; header tidak dapat memilih koneksi perusahaan.

Pagar halaman Pengiriman lama tetap: Admin ke atas atau Operator Gudang 2
pada view kerja yang sah. Akun Operator Gudang 1/tanpa gudang tidak diberi
akses baru. `lihat sebagai` memakai kebijakan kanonis penurunan peran dan
pergantian gudang; upaya menaikkan peran tidak menaikkan hak. Produk maupun
keanggotaan yang dicabut ditolak pada permintaan berikutnya.

Bukti RPC terikat company/ruang, actor, path berisi ID tiket, ability dan
expiry. Bukti salah path/perusahaan/ruang, kadaluwarsa atau ability lain
ditolak. Pencabutan yang terjadi setelah auth request sudah lolos masih
mengikuti batas request in-flight/bukti singkat yang sama dengan pembaca
existing; tidak mengklaim transaksi auth lintas RPC atau snapshot global.

## Pengujian kandidat

- Cargo offline/locked dengan Laravel Rust resmi 0.2.0: dua unit domain
  baru lulus, build binary lokal macOS berhasil. Bukan image Linux rilis.
- 18 tes Python kontrak/decoder/regresi exception metadata lulus. Dependensi
  uji jsonschema dicatat pada requirements-dev; runtime tidak berubah.
- Rehearsal PostgreSQL 18.6 lokal terisolasi: dua database perusahaan 41/42
  dengan ID tiket/perintah sama namun kode berbeda. Ada 42 pasangan respons
  dengan fungsi pembaca Native asli yang diekstrak dari source #39; urutan,
  ID/status/kode perintah sama. Tiga peran yang berhak, tujuh skenario tautan.
- Per perusahaan: 13 penolakan akses termasuk empat pencabutan/pemulihan,
  tiga ID tidak sah, sembilan penolakan proof privat, tiga gangguan RPC,
  baca setelah commit, skema legacy/tabel belum ada, drift metadata,
  switch-off, pembaca mati dan restart. Tidak ada sukses/daftar nol palsu.
- Pada gangguan RPC, fixture juga memeriksa tidak ada koneksi auth tertahan.
  Sidik semua tabel identik sebelum/sesudah pemulihan; seluruh cluster,
  database dan proses fixture dihentikan/dihapus setelah suite selesai.
- Rehearsal dan receipt tersimpan di fase workspace
  `output/padiflow-status-pengiriman-20261209/`; tidak memuat data produksi.

Pengukuran diagnostik, bukan benchmark: satu GET per perusahaan sekitar
10,22/10,84 ms. Gateway menjalankan 19 statement auth termasuk pagar ruang;
Rust enam statement termasuk BEGIN/COMMIT (tiga SELECT + SET transaksi).
Pool pembaca teramati satu koneksi, konfigurasi maksimal dua. Pembaca lama
lima statement termasuk pagar/savepoint/introspeksi tetapi tidak mencakup
autentikasi layanan baru; angka tersebut tidak setara untuk klaim speedup.
Plan data pada tujuh perintah/empat kiriman: dua shared-hit blocks, tanpa
temp I/O; ini tidak mewakili arsip besar. p50/p95/p99/CPU/RSS/konkurensi
representatif belum diukur; tidak diklaim.

Hambatan harness yang sudah diperbaiki terpisah: socket PostgreSQL berpath
panjang/spasi, panjang kunci/nonce fixture, ekspektasi view peran, dan handle
log restart. Satu bug kandidat ditemukan: exception metadata tenant belum
dipetakan; sudah ditutup dengan HTTP 503 dan regresi unit/integrasi.

## Pemulihan dan gerbang berikut

Kandidat belum dirilis. `PADIFLOW_RUST_PENGIRIMAN_STATUS` bawaan **0**:
endpoint terautentikasi mengembalikan 503 NOT_ENABLED. Aktivasi 1 hanya pada
fixture sejauh ini. Switch-off dan restart diuji; konsumen TeraFlow tetap
memakai Native sehingga tidak ada cutover/rollback UI.

Sebelum promosi dibutuhkan review kontrak/cakupan, uji image Linux serta
startup/rollback dalam jalur rilis existing, verifikasi baseline/live dan
required checks yang berlaku. Izin satu PR publik TeraFlow #39 sudah habis
dan tidak berlaku di PadiFlow. Belum membuat PR publik, push atau deploy.
Tidak menjalankan CI penuh, mengubah data/izin/skema produksi atau Website.
Rekonsiliasi lintas proyek melalui Jimmy sebelum konsumen baru diaktifkan.

## Koneksi autentikasi Operator

Gerbang Linux pertama pada 50b7d1d gagal ReadTimeout pada pembacaan serentak.
Review menemukan pemeriksaan gudang kanonis meminjam koneksi sendiri ketika
sesi auth luar masih terbuka. Fixture PostgreSQL pool satu koneksi membuktikan
versi lama memberi 503 untuk Operator; sesudah sesi luar ditutup sebelum helper
gudang, G2 mendapat 200 dan G1/tanpa gudang tetap 403, pada dua perusahaan.
Empat pembaca G2 serentak lulus dengan satu koneksi; fingerprint tabel tetap.
Aturan helper, grant dan peran tidak diubah. Pemeriksaan sesi milik setiap
permintaan tetap wajib sebelum RPC; koneksi aktif milik permintaan lain bukan
bukti sesi permintaan ini masih terbuka. Run Linux exact berikutnya wajib
menutup startup/rollback dan konkurensi 1/2/4 tanpa menaikkan pool.

Gerbang b1dc500 menutup startup/off/on/off/rollback serta 720 GET (100 ribu
perintah sintetis, Admin dan Operator G2, konkurensi 1/2/4). Pemeriksaan
sidik akhir gagal hanya pada tabel heartbeat native: sebelum 0, sesudah 2.
Sumber kolektor yang identik baseline selalu upsert padiflow+portal saat
lifespan, tanpa memakai HMU_MONITORING_ENABLED. Harness diperketat untuk
memeriksa dua kunci company/aplikasi, waktu dan versi itu secara eksplisit;
seluruh sidik tabel bisnis/auth tetap wajib identik. Bukan penghapusan guard
data atau perubahan monitoring produk. Run green exact masih wajib.
