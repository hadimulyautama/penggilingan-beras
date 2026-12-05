# Retensi Kabar 48 jam

Arahan langsung pemilik 5 Desember 2026: Kabar maksimal dua hari; selebihnya
hapus permanen dari database. Baseline v613 508d6d5436ade32d0db25e29e859edf248bab7a9.
Kebijakan ini menggantikan histori tanpa batas pada dokumen Kabar terdahulu.

Batas ditentukan dari created_at, 48 jam berjalan, bukan pergantian tanggal.
Tepat 48 jam masih ada; lebih tua dihapus. Semua status termasuk belum dibaca,
merah dan selesai mengikuti aturan sama. Membuka/menandai tidak memperpanjang
umur. Daftar, jumlah, badge merah, pilihan jenis, cursor, buka dan status baca
memakai batas yang sama. Portal Pelanggan memakai batas pada SQL scope yang
sama, tetap mempertahankan pemilik. Umur tidak dapat diperluas parameter hari.

Pekerja latar existing menjalankan pembersihan sejak startup dan setiap60detik,
tanpa layanan baru. Pembaca menyembunyikan kabar lewat48jam segera, terlepas
pembersih. Penghapusan fisik mengikuti siklus, backlog dan kunci aktif; bukan
janji timer database presisi mikrodetik. Batch maksimal500, transaksi terpisah,
cursor ID per siklus, timeoutlock1detik/statement5detik. Setelah batch koneksi
dilepas sebelum jeda. SKIP LOCKED melewati penandaan yang masih aktif dan
mengulang dari nol pada siklus berikutnya. Gagal/cancel rollback batch; loop
melanjutkan siklus setelah gagal, tanpa memperpanjang umur pesan.

Parent dikunci sebelum DELETE notification_reads dan portal_notification_reads,
kemudian notifications, satu transaksi. Penandaan baca mengambil KEY SHARE
untuk menghindari race FK. Guard pg_catalog menolak relasi incoming selain dua
status baca yang dikenal sebelum DELETE; tidak mengandalkan cascade tak dikenal.
Tidak mengubah skema, izin, stok, writer transaksi, peristiwa atau activity_logs.
Tidak menyalin pesan ke arsip baru. Log hanya angka, tidak isi pelanggan.
Peringatan baru untuk kondisi proses yang masih aktif tetap boleh dibuat oleh
pemicu native, bukan menghidupkan pesan lama dari histori.

Uji PostgreSQL mencakup48jam±mikrodetik, semua status, batasbatch/retry,
FK internal+portal, seluruh tabel lain identik, rollback setelah child DELETE,
penandaan aktif melewati batas umur, dua pekerja, FK asing fail-closed,
startup segera/pulih dan peran/pemilik. Browser memeriksa HP/desktop, caption,
filter, retry, respons lama dan navigasi Kabar existing. CI penuh tidak dipicu.

READ ONLY produksi sebelum:244Kabar,231lewat48jam, exact508d6d5/skema0135.
Ini angka agregat, tanpa mengambil isi pesan. Penghapusan produksi hanya melalui
worker versi rilis setelah gerbang resmi lulus; verifikasi agregat sesudahnya.
Rollback kode ke v613 menghentikan kebijakan baru; pesan yang sudah dihapus
permanen tidak dikembalikan oleh rollback kode. Tidak menghapus backup/WAL
atau melakukan VACUUM produksi. Skema tetap, source transaksi/audit tidak hilang.

Paket614 disinkron dari source terisolasi. Caption internal, kerangka dan portal
menjelaskan dua hari. Dampak Panduan/Pembaruan/contoh ID/EN dicatat terpisah;
Website tidak ditugaskan atau diterbitkan otomatis.

Tautan pagination dengan anchor kedaluwarsa/terhapus/tidak tersedia menghasilkan
halaman kosong dan jalan Kembali ke kabar terbaru, bukan404. Cakupan SQL tetap
sama, tidak membaca anchor melewati izin. Membuka satu Kabar secara langsung
tetap404. Gulir HP yang kehilangan anchor berhenti, melepas kartu lama, memperbarui
jumlah dan menyediakan tautan terbaru; tidak menyisipkan halaman pertama ke
kelompok lama atau menandai pesan dibaca.
