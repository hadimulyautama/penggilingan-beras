# Peta pemisahan database PadiFlow–TeraFlow

> Keadaan sebelum pemisahan. Selesai dipisah 26 Desember 2026; ketergantungan di bawah sudah tidak ada.

25 Desember 2026. Dibaca dari kode live: PadiFlow `1b4e7b9d`, TeraFlow `70a8e27`.
Data produksi tidak dibaca. Bagian "Yang masih menyilang" diperiksa ulang pada PadiFlow `9fbcb02c`.

Urutan kerja, API pengganti, dan cara pindahnya ada di [rencana-pemisahan-database.md](rencana-pemisahan-database.md).

## Ringkasan

**PadiFlow bisa berjalan di database miliknya sendiri selama integrasi mati.** Migrasi PadiFlow memang membuat tabel tiketnya sendiri, jadi halaman yang membacanya tetap terbuka walau TeraFlow tidak pernah memakai database itu. Yang belum siap adalah bagian saat kedua aplikasi terhubung: penulisan silang dan kunci tiket masih mengandalkan satu database.

Percobaan di database uji lokal, dengan integrasi mati:

| Kondisi | Alamat dibuka | Rusak karena tabel tiket |
|---|---|---|
| Database dibuat hanya oleh migrasi PadiFlow, termasuk halaman detail | 466 | 0 |
| Seluruh tabel `timbangan_*` dihapus paksa | 236 | 22 |

Baris kedua adalah percobaan pertama. Hasilnya sempat dibaca sebagai "PadiFlow belum bisa hidup sendiri", padahal keadaan itu tidak akan terjadi: tabelnya bagian dari skema PadiFlow. **Karena itu tabel `timbangan_*` di database PadiFlow tidak boleh dihapus sesudah pemisahan.** Tabel itu menjadi salinan riwayat tiket.

Alamat yang memerlukan program Rust, Console, atau identitas dokumen perusahaan tidak tuntas diuji karena bagian itu tidak dipasang di lingkungan uji. Siaran langsung (`/api/aliran`) juga tidak ikut.

## Celah yang ditutup di langkah 1

Saat integrasi mati, tiket masuk yang tersisa masih ditawarkan dan masih bisa diterima. Truk yang sama juga bisa dicatat lewat penerimaan manual, sehingga stoknya masuk dua kali. Sekarang:

- tiket masuk tidak ditawarkan di antrean maupun formulir;
- penerimaan gabah, PK luar, beras, broken, dan hasil samping dari tiket ditolak dengan arahan ke Penerimaan manual;
- tiket yang sudah pernah diterima tetap dijawab "sudah diterima", bukan disuruh mencatat manual;
- penolakan PK luar tetap bisa dicatat server karena tidak menambah stok, dan bisa dicatat tanpa tiket dari formulir penerimaan manual;
- halaman tiket lama tetap bisa dibaca.

Dijaga oleh `tests/pg/test_masuk_mode_mandiri.py`. Barang keluar, retur, dan Transfer PK sudah punya penjaga yang sama sebelumnya.

## Pemilik tabel

| Kelompok | Tabel | Pemilik |
|---|---|---|
| Timbang | 21 tabel `timbangan_*`: tiket, muatan, penimbangan, foto, cetak, pemeriksaan, audit, tara, sopir, akun pos | TeraFlow |
| Produksi | Sekitar 88 tabel: penerimaan, QC, proses, stok, pengiriman, retur, jasa, transfer | PadiFlow |
| Master | supplier, pelanggan, merek, ukuran dan bahan kemasan, standar mutu, gudang, silo | PadiFlow; TeraFlow memegang salinan baca |
| Tara kemasan | `kemasan_tara` | TeraFlow (diputuskan). Sekarang tabelnya masih milik PadiFlow |
| Kendaraan | `timbangan_kendaraan` | TeraFlow (diputuskan). PadiFlow menyimpan plat sebagai teks dan salinan |
| Akun dan perusahaan | `users`, `produksi_akun`, `hmu_*` | Console/PadiFlow; TeraFlow memegang salinan agar tetap bisa login sendiri |

## Yang masih menyilang

### 1. Menulis ke tabel aplikasi lain (paling berisiko)

| Arah | Yang ditulis | Lokasi |
|---|---|---|
| PadiFlow → TeraFlow | Mengisi pelanggan pada tiket armada | `app/services/barang_keluar.py:741` |
| PadiFlow → TeraFlow | Menutup paksa tiket PK luar yang ditolak | `app/penggilingan/gudang1/services/timbang_link.py:916` |
| PadiFlow → TeraFlow | Reset sandi, mengaktifkan akun, memutus sesi | `app/services/console_bantuan.py` |
| PadiFlow → TeraFlow | Tiket contoh untuk mode uji | `app/services/data_uji.py:190` |
| TeraFlow → PadiFlow | Mengubah tara kemasan | `app/timbangan/kemasan_tara.py` |
| TeraFlow → bersama | Membuat pengguna dan akun saat menautkan | `app/timbangan/identitas_tautan.py:156` |
| TeraFlow → bersama | Mengganti sandi dan versi sesi akun bersama dari "Akun saya" | `app/timbangan/service.py:4037` |
| TeraFlow → bersama | Indeks proses pada setiap tiket (`proses_terpadu`), dari Python dan Rust. Dibaca Kantor lewat `/internal/produksi/proses` | `app/timbangan/service.py:115`, `simpan_kedua_process.sql` |
| TeraFlow → bersama | Catatan pemakaian untuk pemantauan Console | `hmu_identitas/monitoring.py` |

### 2. Mengunci tiket lintas aplikasi

PadiFlow mengunci baris tiket saat mencatat pengiriman, siklus, koreksi, dan Transfer PK. Kunci ini mencegah stok tercatat dua kali. Sesudah dipisah, kunci seperti ini tidak ada lagi, jadi harus diganti nomor versi tiket dan kunci kiriman yang unik.

Penjaga di TeraFlow ikut terdampak. `tautan_produksi.py` memeriksa tabel penerimaan milik PadiFlow; bila tabel itu kosong karena databasenya berbeda, tiket yang stoknya sudah masuk dianggap bebas dan boleh dibatalkan. Sudah dibuktikan di database uji.

### 3. Membaca langsung

- **PadiFlow → TeraFlow:** daftar tiket masuk, rekonsiliasi, stok, retur, laporan, riwayat, portal pelanggan.
- **TeraFlow → PadiFlow:** penjaga "tiket sudah dicatat produksi" (`tautan_produksi.py`), muatan pengiriman, retur, status perjalanan PK, pesanan jasa, gudang dan silo, katalog hasil samping. Sebagian besar sudah punya pagar bila tabelnya tidak ada.
- **Pembaca Rust TeraFlow:** pengiriman, supplier, pelanggan, dan setelan pabrik.

### 4. Ikatan di database

- 5 ikatan dari tabel PadiFlow ke TeraFlow: 3 ke tiket, 2 ke kendaraan.
- 14 ikatan dari tabel TeraFlow: 9 ke master, 2 ke akun, 1 ke jasa, 2 ke penerimaan.
- Satu fungsi bukti retur (`check_local_return_proof`) menyebut tabel timbang.
- Setiap transaksi memeriksa identitas perusahaan di `setelan_pabrik`, jadi database TeraFlow yang baru perlu baris identitas yang sama.

## Urutan yang aman

Setiap langkah bisa dirilis sendiri dan tidak mengubah kerja harian.

1. **PadiFlow berjalan mandiri di database sendiri.** Dikerjakan; lihat celah yang ditutup di atas.
2. **Satu pintu baca tiket di PadiFlow.** Tidak lagi menjadi syarat pemisahan, karena pembaca yang ada tetap membaca tabel tiket milik PadiFlow. Dikerjakan hanya bila bentuk salinannya nanti berbeda.
3. **Penulisan silang diganti perintah API** dengan kunci kiriman unik.
4. **Salinan tiket di PadiFlow diisi lewat API** ke tabel tiket yang sudah ada, dan salinan master serta akun di TeraFlow. Nomor ID tetap sama. Database PadiFlow yang baru sama sekali masih kekurangan beberapa kolom tiket yang ditambahkan migrasi TeraFlow (antara lain `kunci_kiriman`, `pengiriman_snapshot`, `pengiriman_pk_id`, dan lebar kolom `arah`); database yang sekarang sudah memilikinya.
5. **Kunci lintas aplikasi diganti** nomor versi dan kunci unik, lalu ikatan database dilepas.
6. **Pindahan.** Selesaikan tiket terbuka, matikan integrasi, cadangkan, salin tabel TeraFlow ke database baru, cocokkan jumlah baris dan total berat, lalu arahkan TeraFlow ke sana. PadiFlow tetap di database sekarang bersama tabel tiketnya.
7. **Sambungkan kembali lewat API**, satu alur dalam satu waktu: Barang Masuk, Pengiriman, Retur, Transfer PK.

## Keputusan pemilik, 25 Desember 2026

- Akun dan sandi tetap dikelola di Console; TeraFlow menerima salinan supaya bisa login sendiri.
- Tara kemasan dan daftar kendaraan menjadi milik TeraFlow.
- Aturan 14 November 2026 "satu pasangan aplikasi berbagi satu database" diganti sebelum langkah 6. Sampai saat itu `ruang-data-perusahaan.md` masih berlaku.

## Risiko utama

- **Stok ganda** kalau langkah 5 dilewati.
- **Riwayat lama kosong** kalau salinan tiket belum terisi sebelum pindahan.
- **Operator tidak bisa login di TeraFlow** kalau salinan akun belum jalan.
- **Tiket tertinggal** kalau pindahan dilakukan saat masih ada tiket terbuka.

## Cara percobaan

Database uji dibuat dengan `alembic upgrade head` PadiFlow saja, integrasi dimatikan, enam jenis barang diterima secara manual, dan tiga tiket masuk dibiarkan terbuka. Semua alamat baca dibuka sebagai Admin; alamat bernomor dicoba dengan nomor 1 dan 2. Uji mode mandiri untuk barang masuk, pengiriman, retur, dan Transfer PK dijalankan di database yang sama. Percobaan yang sama untuk sisi TeraFlow ada di dokumen rencana.
