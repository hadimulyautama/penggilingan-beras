# Rencana langkah 3: memisahkan database PadiFlow dan TeraFlow

25 Desember 2026. Dibaca dari kode live PadiFlow `9fbcb02c` dan TeraFlow `70a8e272`.
Data produksi tidak dibaca dan tidak diubah. Status: **keempat saran disetujui pemilik pada 25 Desember 2026**; tahap 1 live di TeraFlow (`c8fcc8ce`); tahap 2 live di TeraFlow (`100903f6`), masih diamati; tahap 3 siap diperiksa di cabang `claude/terima-pakai-klaim` (PadiFlow) dan `claude/klaim-segarkan` (TeraFlow), belum dirilis.

Daftar lengkap ketergantungannya ada di [peta-pemisahan-database.md](peta-pemisahan-database.md).

## Kesimpulan

1. **TeraFlow sanggup berjalan di database sendiri.** Sudah dicoba, lihat [Bukti](#bukti).
2. **Pindahan belum aman hari ini.** Penjaga "tiket sudah dipakai PadiFlow" akan menjawab "belum dipakai" begitu database berbeda, sehingga tiket yang stoknya sudah masuk bisa dibatalkan atau dihapus.
3. **PadiFlow tetap di database sekarang; TeraFlow yang pindah.** Tabel tiket di PadiFlow tidak dihapus, tetapi berubah menjadi salinan dengan nama tabel dan nomor ID yang sama. Laporan, rekonsiliasi, dan riwayat di PadiFlow tidak perlu ditulis ulang.
4. **API disiapkan dan dipakai dulu selagi database masih satu, baru dipindah.** Selama itu hasil API bisa dibandingkan dengan pembacaan langsung, dan setiap alur bisa dikembalikan lewat sakelar.

## Keputusan pemilik

| No. | Pertanyaan | Keputusan |
|---|---|---|
| 1 | Urutan: API dulu lalu pindah, atau pindah dulu dengan integrasi mati lalu API | **API dulu.** Kalau pindah dulu, setiap truk dicatat dua kali (timbang di TeraFlow, manual di PadiFlow) sampai semua API selesai |
| 2 | Saat TeraFlow tidak bisa dihubungi, bolehkah PadiFlow menerima barang bertiket? | **Tidak.** Tampilkan "coba lagi". Menerima manual truk yang punya tiket adalah jalan menuju stok ganda |
| 3 | Saat PadiFlow tidak bisa dihubungi, bolehkah tiket yang sudah dipakai dikoreksi di TeraFlow? | **Bobot boleh pada gabah dan PK, seperti sekarang.** Batal, hapus, tutup paksa, dan ganti pihak tetap ditolak |
| 4 | Akun yang dinonaktifkan saat sambungan putus | **TeraFlow memakai salinan terakhir** dan memutus sesinya begitu tersambung. Memblokir semua login akan menghentikan timbangan |

Keputusan 1 mengubah urutan kerja awal (pisah dulu, sambungkan kemudian).

## Aturan stok tidak boleh ganda

Sekarang satu kunci baris di database bersama menjaga dua hal sekaligus: tiket tidak diterima dua kali, dan tiket tidak berubah saat diterima. Sesudah dipisah, kunci itu diganti **klaim tiket**:

1. PadiFlow meminta klaim ke TeraFlow: nomor tiket, versi yang dilihat petugas, dan kunci kiriman.
2. TeraFlow mengunci tiketnya sendiri, memastikan tiket sah, versinya sama, dan belum diklaim. Klaim disimpan, lalu isi tiket dikirim sebagai jawaban.
3. PadiFlow menyimpan salinan tiket dan stok dalam **satu transaksi**. Indeks unik per tiket yang sudah ada tetap menjadi penjaga terakhir.
4. PadiFlow memberi tahu bahwa stoknya sudah tercatat.

| Yang terjadi | Akibat | Pemulihan |
|---|---|---|
| Klaim ditolak atau TeraFlow mati | Tidak ada stok tercatat | Petugas mencoba lagi |
| Jawaban klaim hilang di jalan | Tiket terklaim, stok belum masuk | Kunci kiriman yang sama mendapat jawaban yang sama |
| PadiFlow gagal sesudah klaim | Tiket tertahan, stok belum masuk | Pencocokan berkala menanyakan ke PadiFlow, lalu melepas klaim bila memang tidak tercatat |
| Penerimaan dibatalkan di PadiFlow | Tiket masih terklaim | Pelepasan klaim masuk antrean dan diulang sampai berhasil |

Kemungkinan terburuknya tiket tertahan, bukan stok ganda. Klaim **tidak pernah** dilepas hanya karena waktu habis: PadiFlow harus menjawab "tidak tercatat" lebih dulu.

Klaim juga menggantikan penjaga di TeraFlow (`tautan_produksi.py`), sehingga TeraFlow tidak perlu bertanya ke PadiFlow saat tiket akan dibatalkan. Klaim untuk semua tiket lama yang sudah dipakai wajib diisi sebelum penjaga lama dilepas.

### Dua keputusan sebelum penjaga baru dipakai

Pengaduan kedua penjaga di tahap 2 menemukan dua beda di aturan yang sekarang. Keduanya hanya dicatat; tombol petugas belum berubah.

| Keadaan | Sekarang | Usulan |
|---|---|---|
| Penerimaan sudah dibatalkan di PadiFlow, lalu tiketnya hendak dibatalkan di TeraFlow | Ditolak, dan tidak ada cara melepasnya | Boleh dibatalkan; menghapus permanen tetap ditolak |
| Barang retur supplier sudah tercatat keluar gudang, lalu tiketnya hendak dibatalkan | Boleh, padahal stoknya sudah berkurang | Ditolak sampai barang keluarnya dikoreksi di PadiFlow |

## Versi tiket

`jumlah_revisi` tidak cukup: angkanya hanya naik saat koreksi (`service.py:3139`), tidak saat timbang kedua, batal, atau tutup paksa. TeraFlow memerlukan:

- `versi` yang naik setiap tiket atau muatannya berubah;
- catatan perubahan berurutan sebagai sumber salinan.

Keduanya diisi pemicu database, bukan kode aplikasi, karena tiket ditulis dari tiga tempat: Python, Rust, dan (sampai tahap 4) PadiFlow. Pembaca catatan harus menunggu transaksi yang lebih lama selesai supaya perubahan yang terlambat commit tidak terlewat. Penghapusan tiket juga harus tercatat.

## API yang diperlukan

Saat ini API antaraplikasi hanya searah: TeraFlow memanggil PadiFlow. **TeraFlow belum punya satu pun alamat internal**, jadi bagian ini baru. Token layanan, identitas perusahaan dan ruang data, serta sakelar integrasi mengikuti pola `/internal` PadiFlow yang sudah ada.

| Pemilik | Alamat | Menggantikan |
|---|---|---|
| TeraFlow | `GET /internal/v1/tiket/perubahan?sesudah=` | Pembacaan langsung tabel tiket |
| TeraFlow | `GET /internal/v1/tiket/{id}` | Baca satu tiket terbaru |
| TeraFlow | `POST /internal/v1/tiket/{id}/klaim`, `/internal/v1/klaim/{kunci}/tercatat`, dan `/internal/v1/klaim/{kunci}/lepas` | Kunci `FOR UPDATE` atas tiket di 15 tempat, 9 berkas |
| TeraFlow | `POST /internal/v1/tiket/{id}/pelanggan` | `barang_keluar.py:741` |
| TeraFlow | `POST /internal/v1/tiket/{id}/tutup-pk-ditolak` | `timbang_link.py:916` |
| TeraFlow | `GET /internal/v1/salinan/perubahan` (tara, kendaraan) | Tabel tara dan kendaraan bersama |
| PadiFlow | `GET /internal/v1/salinan/perubahan` (master, akun, akses, setelan perusahaan) | Tabel master dan akun bersama |
| PadiFlow | `POST /internal/v1/akun/{id}/sandi` | TeraFlow mengganti sandi langsung di akun bersama |
| PadiFlow | `POST /internal/v1/pemakaian` | Catatan pemakaian TeraFlow untuk pemantauan Console |
| PadiFlow | `GET /internal/v1/tiket/{id}/pemakaian` | Pencocokan klaim |

Alamat yang sudah ada (muatan pengiriman, siklus v2, retur, perjalanan PK, Kledo) tetap dipakai. Bagian dalamnya yang masih mengunci atau membaca tiket langsung diganti memakai klaim dan salinan.

Penerima yang menjemput perubahan dengan penanda terakhir, bukan pengirim yang mendorong. Sesudah gangguan, penerima tinggal melanjutkan dari penandanya.

## Tahap kerja

Setiap tahap satu rilis kecil atau lebih, masing-masing meminta persetujuan rilis. Tahap 1 sampai 6 berjalan di database yang sekarang.

| Tahap | Isi | Yang dirasakan petugas | Selesai bila |
|---|---|---|---|
| 1 | TeraFlow: versi tiket, catatan perubahan, tabel klaim, API tiket. Belum dipakai | Tidak ada | API menjawab, penulis Python dan Rust menaikkan versi |
| 2 | Isi klaim tiket lama; penjaga baru jalan **berdampingan** dengan penjaga lama, selisihnya dicatat | Tidak ada | Tidak ada selisih selama masa pengamatan |
| 3 | Barang Masuk memakai klaim: gabah, PK luar, beras, broken, hasil samping, titipan, dan penolakan PK | Pesan jelas bila TeraFlow tidak terhubung | Uji dua petugas bersamaan dan putus jaringan lulus |
| 4 | Pengiriman, lalu Retur, lalu Transfer PK, satu per satu | Sama | Tidak ada lagi SQL yang menulis atau mengunci tabel aplikasi lain |
| 5 | Salinan master, akun, akses, dan setelan ke TeraFlow; tara dan kendaraan ke PadiFlow. Mula-mula hanya dibandingkan | Tidak ada | Salinan sama persis; login TeraFlow lulus tanpa tabel bersama |
| 6 | Gladi bersih di luar produksi dengan dua database | Tidak ada | Seluruh daftar periksa pindahan lulus, waktunya terukur, cara kembali terbukti |
| 7 | Pindahan pada jam sepi | TeraFlow berhenti sebentar | Jumlah baris dan total berat cocok |
| 8 | Integrasi dinyalakan per alur dan diamati; ikatan lama dibersihkan | Tidak ada | Masa pengamatan bersih |

Setiap alur di tahap 3 dan 4 punya sakelar per perusahaan (langsung, berdampingan, API) sehingga bisa dikembalikan tanpa merilis ulang. Sesudah tahap 7, pilihan "langsung" tidak berlaku lagi.

### Ikatan database

Dari 19 ikatan silang, hanya **3 yang harus dilepas**: tiket TeraFlow ke `purchase_batches`, `pk_purchase_batches`, dan `jasa`.

- 5 ikatan PadiFlow ke tiket dan kendaraan tetap sah karena salinannya ada di database yang sama. Syaratnya, salinan tiket ditulis sebelum atau bersama penerimaan.
- 11 ikatan TeraFlow ke master dan akun tetap sah karena TeraFlow memegang salinannya dengan nomor ID yang sama.
- Pemeriksa bukti retur (`check_local_return_proof`) tetap bekerja pada salinan di PadiFlow.

## Pindahan (tahap 7)

**Sebelum hari pindahan**
- Tidak ada tiket terbuka, siklus pengiriman menggantung, atau perjalanan PK yang belum disinkronkan.
- Antrean luring di semua HP petugas sudah terkirim.
- Cadangan penuh dibuat dan **sudah dicoba dipulihkan**.
- Aturan 14 November di `ruang-data-perusahaan.md` sudah diganti (usulan di bawah).

**Urutannya**
1. Matikan integrasi, lalu hentikan TeraFlow.
2. Salin tabel TeraFlow dan salinan masternya ke database baru dari cadangan, termasuk `alembic_version_timbangan` dan baris identitas ruang data.
3. Setel ulang penghitung nomor ID.
4. Cocokkan jumlah baris per tabel, total berat per bulan dan jenis, jumlah foto, dan nomor ID terbesar.
5. Arahkan TeraFlow ke database baru, nyalakan, periksa login, daftar tiket, dan cetak.
6. Cabut hak tulis TeraFlow di database lama supaya salah sambung langsung ketahuan.
7. Nyalakan integrasi per alur.

**Jangan** membuat database baru dengan menjalankan migrasi TeraFlow dari nol. Sudah dicoba dan gagal: migrasi pertamanya mengharuskan tabel `suppliers` milik PadiFlow, dan TeraFlow memang berhenti menyala bila migrasinya gagal.

**Cara kembali**
- Sebelum langkah 5: nyalakan lagi TeraFlow di database lama. Tidak ada data yang berubah.
- Sesudah langkah 5: tiket baru sudah ada di database baru. Salinan di PadiFlow **tidak lengkap** untuk kembali karena foto, cetakan, dan audit tidak ikut disalin. Skrip pengembali yang memindahkan selisih semua tabel TeraFlow wajib dibuat dan diuji pada tahap 6.

## Bukti

Dicoba di database lokal dengan skema gabungan kedua aplikasi (163 tabel), integrasi mati.

**TeraFlow sendirian.** Timbang pertama masuk, titipan, dan keluar; timbang kedua masuk dan keluar; batal; tutup paksa; hapus; lalu 202 pembukaan halaman dan API baca, termasuk cetak.

| Database TeraFlow | Hasil |
|---|---|
| Lengkap, 163 tabel | Semua tindakan berhasil, tidak ada galat server |
| Tabel TeraFlow dan salinan saja, 54 tabel | Semua tindakan berhasil, tidak ada galat server, dan jumlah tiap kode jawaban sama |
| Juga tanpa dua tabel penerimaan, 52 tabel | Batal, tutup paksa, dan hapus **gagal** |

**Penjaga tiket.** Tiket yang sudah diterima dicoba dibatalkan:

| Letak data penerimaan | Hasil |
|---|---|
| Database yang sama | Ditolak, dengan kode batch |
| Database lain, tabelnya ada tetapi kosong | **Dibolehkan** |

Yang belum dicoba: program Rust TeraFlow, layar di HP, antrean luring, dan pencetakan ke printer. Semuanya masuk tahap 6. Dari 202 pembukaan itu, 120 dijawab halaman atau pengalihan. Sisanya ditolak wajar, misalnya karena dibuka tanpa parameter; jadi isi halaman itu belum terbukti.

## Usulan pengganti aturan 14 November 2026

> Satu perusahaan memakai satu ruang data (`HMU_RUANG_DATA`) yang sama di PadiFlow dan TeraFlow, tetapi masing-masing aplikasi memakai databasenya sendiri. Aplikasi hanya menulis ke databasenya sendiri. Data milik aplikasi lain dibaca dari salinan yang diisi lewat API. Perusahaan berbeda tetap memakai database, layanan, dan kredensial terpisah.

Berlaku saat pindahan, bukan sekarang.
