# Peta migrasi ke Laravel Rust dan React

Disusun 26 Desember 2026 dari kode PadiFlow `ae3d1ec0` dan TeraFlow `307a0cfb`.
Struktur tujuannya ada di [standar-struktur.md](standar-struktur.md).

## Ringkasan

- Kedua aplikasi masih Python di pintu depannya. Rust dan React sudah dipakai,
  tetapi sebagai bagian yang dipanggil Python.
- Usulan urutan: **selesaikan TeraFlow dulu**, lalu PadiFlow. TeraFlow
  seperempat ukuran PadiFlow, banyak layarnya sudah React, dan
  penyimpanan timbangnya sudah lewat Rust.
- Di PadiFlow, yang dibaca pindah lebih dulu daripada yang menulis stok.
- Setiap tahap adalah titik berhenti yang aman: aplikasi tetap utuh bila tahap
  berikutnya ditunda.

## Keadaan sekarang

| | PadiFlow | TeraFlow |
|---|---|---|
| Python di `app/` | 98.800 baris, 468 berkas | 23.300 baris, 279 berkas |
| Templat halaman server | 210 berkas | 49 berkas |
| Rute baca / tulis | 361 / 232 | tulis: sekitar 40 |
| Transaksi lewat Rust | Jeda proses, QC sosoh, QC gabah kering | Timbang pertama, timbang kedua, partai, transfer, retur |
| Layar React | Fasilitas, operasional, integrasi, sebagian Riwayat dan QC | 16 kelompok fitur, termasuk antrean, rincian, rekap, dan audit |

### Tiga temuan yang menentukan urutan

1. **Penjaga sidik membuat jalur Rust mati diam-diam.** Beberapa jalur Rust
   hanya aktif bila berkas Python yang ditirunya tidak berubah satu huruf pun.
   Akibatnya jalur berikut sekarang kembali ke Python:
   - PadiFlow, QC PK luar: `services/jasa.py` dan `gudang2/service.py` berubah.
   - TeraFlow, rincian tiket tertaut serta retur pelanggan dan supplier:
     `service.py` dan `rincian_keluar.py` berubah.

   Datanya tetap benar, tetapi pola ini tidak bisa dipakai untuk modul besar.
2. **Penulis Rust di TeraFlow belum memegang aturan.** Python menghitung dan
   memeriksa, Rust hanya menyimpan rencana yang sudah jadi. Memindahkan aturan
   timbang adalah pekerjaan yang masih tersisa, walau statusnya `ready`.
3. **Setiap proses web PadiFlow menyalakan tiga program Rust.** Dengan empat
   proses web, setelan bawaannya, itu berarti 12 program dan sampai 16 koneksi
   database. Pola ini tidak boleh berlipat bersama jumlah modul.

## Aturan memindahkan modul

1. Satu modul pindah utuh: aturan, SQL, layar, koreksi, dan pembatalannya.
2. Satu aksi hanya punya satu penulis. Tabel stok boleh ditulis Python dan Rust
   selama masa peralihan hanya bila aksinya berbeda, urutan penguncian barisnya
   sama, dan batasan di database sama.
3. Satu transaksi database tidak boleh terbelah antara Python dan Rust. Bila
   sebuah aksi menyentuh stok, bagian stoknya harus sudah tersedia di Rust.
4. Kontrak ditulis dulu di `contracts/openapi/`; tipe frontend dibuat darinya.
5. Uji Postgres yang memanggil lewat HTTP dipakai ulang untuk versi Rust.
   Perilakunya harus sama, termasuk pesan galat dan pencegahan kiriman ganda.
6. Untuk yang hanya dibaca, hasil Python dan Rust dibandingkan pada data nyata
   sebelum dialihkan. Untuk yang menulis, tidak ada percobaan ganda di produksi.
7. Versi Python dihapus pada rilis berikutnya sesudah versi Rust terbukti dipakai.
   Sebelum dihapus, jalan mundurnya adalah kembali ke rilis sebelumnya.
8. Penjaga sidik tidak ditambah lagi. Yang ada dicabut bersama modulnya.
9. Selama sebuah modul dipindah, fitur baru di modul itu ditahan.

Skema database tetap diurus Alembic sampai Python terakhir hilang, supaya hanya
ada satu pemilik skema. Karena itu `migrations/` pindah ke `backend/` paling akhir.

## TeraFlow

| Tahap | Isi | Ukuran | Selesai bila |
|---|---|---|---|
| T1 | Hidupkan lagi pembaca rincian tertaut dan retur di Rust, tanpa penjaga sidik | Kecil | Rincian terbaca dari Rust dan sama dengan Python |
| T2 | Aturan timbang: hitungan bersih, tara, jenis, partai, timbang sementara, pratinjau | Besar | Rust menghitung dan menyimpan; `logic.py` dan penyimpan Python dihapus |
| T3 | Koreksi, batal, ubah jenis, pemeriksaan, tutup paksa, hapus | Sedang | PadiFlow tetap menerima perubahan tiket otomatis |
| T4 | Kendaraan, tara, master, printer, akun, audit | Sedang | Pengaturan tidak lagi memakai halaman server |
| T5 | Cetak tiket, ePOS, laporan, PDF, mode luring | Sedang | Printer dan kiriman luring teruji di perangkat timbangan |
| T6 | Masuk, sesi, izin, klaim, salinan, pintu depan | Sedang | Rust menerima permintaan langsung; Python hilang dari image |

## PadiFlow

Angka baris adalah kode domain itu sendiri. Isi `web/api.py` (6.800 baris) dan
layar bersama ikut pindah sedikit demi sedikit bersama modulnya.

| Tahap | Isi | Baris Python | Risiko | Selesai bila |
|---|---|---|---|---|
| P0 | Satu program Rust per kontainer; kerangka React (navigasi, formulir, tabel, klien API); QC PK luar aktif lagi | 2.000 (jembatan) | Rendah | 12 program menjadi satu; layar baru tidak perlu jembatan sendiri |
| P1 | Yang dibaca: stok, pekerjaan berjalan, riwayat, laporan, cetak PDF, portal pelanggan | 15.000 | Rendah | Angka stok Rust sama dengan Python pada data nyata |
| P2 | QC lengkap, pengaturan dan master, kabar | 6.600 | Rendah | Tiga domain ini tanpa Python |
| P3 | Akun, izin, Console, masuk; Rust menjadi pintu depan | 5.200 | Sedang | Yang belum pindah diteruskan Rust ke Python |
| P4 | Inti stok, penerimaan, komunikasi TeraFlow | 8.000, ditambah inti stok | Tinggi | Penerimaan bertiket dan manual menulis stok lewat Rust tanpa klaim ganda |
| P5 | Pengeringan, giling, silo gabah | 10.300 | Tinggi | Satu siklus gabah sampai PK lewat Rust |
| P6 | Penyosohan, kemasan, permintaan PK, transfer | 14.000 | Tinggi | Satu siklus PK sampai beras kemasan lewat Rust |
| P7 | Pengiriman, retur, jasa, kepemilikan | 15.200 | Tinggi | Seluruh barang keluar dan kembali lewat Rust |
| P8 | Sisa koreksi dan pembatalan, asisten AI, Kledo, pekerja latar; `migrations/` pindah | Sisa | Sedang | Python hilang dari image |

### Mengapa urutannya begitu

- **P1 lebih dulu** karena hitungan stok yang dipakai layar adalah hitungan yang
  dibutuhkan penulis di P4 sampai P7. Selisih ketahuan saat masih baca saja.
- **P3 sebelum transaksi besar** supaya modul sesudahnya langsung memakai pintu
  Rust, tanpa bukti bertanda tangan dan jembatan Python untuk setiap modul.
- **Inti stok di P4** karena barisnya dibuat dari banyak tempat: stok beras dari
  7 berkas, stok hasil samping dari 8 berkas. Semuanya harus lewat satu pintu
  sebelum modul berikutnya pindah. Kepemilikan barang dasar ikut di sini.
- **Pembatalan ikut modulnya.** `undo.py` membatalkan pengeringan, silo, giling,
  transfer, penyosohan, dan pengiriman. Bila ditinggal di akhir, Python akan
  membatalkan catatan yang dibuat Rust.

## Titik keputusan

Sesudah P3, tinjau ulang sebelum meneruskan. Pada titik itu seluruh layar baca,
QC, pengaturan, dan akun sudah di Rust dan React, sedangkan transaksi stok masih
di Python yang sudah teruji. P4 sampai P7 paling mahal dan paling berisiko, dan
sebaiknya dimulai hanya bila tahap sebelumnya berjalan tenang di pabrik.

## Risiko

| Risiko | Pencegahan |
|---|---|
| Pembulatan bobot berbeda antara Python dan Rust | Uji memakai contoh dari data nyata, termasuk angka di batas pembulatan |
| Dua jalur saling mengunci saat menulis stok | Urutan penguncian ditulis di inti stok dan diuji dengan dua operator serentak |
| `laravel-rust` masih versi 0.2.0 | Versinya dikunci; SQL dan aturan tidak bergantung pada kerangka |
| Cetak PDF belum punya padanan di Rust | Pilih pustakanya di T5, sebelum P1 membutuhkannya |
| Operator menghadapi layar baru | Tata letak dan urutan isian dipertahankan; perubahan UX dirilis terpisah |

## Yang belum diketahui

- Seberapa sering transaksi di produksi jatuh ke jalur Python. Jumlahnya perlu
  dicatat sebelum penyimpan Python dihapus di T2.
- Lamanya. Ukuran di atas adalah jumlah kode, bukan jadwal. T1 dan T2 menjadi
  patokan pertama.
