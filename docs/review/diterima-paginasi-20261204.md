# Pagination tab Diterima

Baseline PadiFlow v605 cb07e4f0cb975a6958411ab7f09e7cbcff5f29b8.
Fixture baseline 80 tiket membuktikan pembaca SQL bertahap sudah ada, tetapi
ukuran masih tetap25 dan HP belum memuat kelompok berikutnya setelah gulir.

Irisan ini hanya tab internal Barang Masuk → Diterima. Pilihan10/20/50/100,
bawaan20, diterapkan sebelum SELECT baris dan hidrasi tiket. Ukuran tidak sah
menjadi20. Default, sumber, filter dan jumlah tab Belum diterima tetap native25.
Ini bukan klaim seluruh daftar atau Portal sudah mengikuti standar baru.

SQL sumber/hitungan/pilihan nama, gudang efektif, kepemilikan, arsip, urutan
id DESC dan izin tetap. Total berdasarkan seluruh hasil filter berizin.
Pilihan ukuran mereset halaman; pencarian/filter diteruskan melalui URL.
Kerangka/footer siap sebelum data dan tidak menampilkan jumlah nol rekaan.
Belum ada optimasi COUNT atau pilihan nama maupun klaim percepatan histori.
Kandidat optimasi ad3a609 tidak dibawa dan tetap HOLD terpisah.

Desktop menggunakan halaman native. Di HP satu GET tambahan diminta setelah
gulir mendekati dasar; tidak ada unduhan seluruh arsip. Header, form/filter
dan sidebar dipertahankan. Retry jaringan tidak menambahkan duplikasi; sesi,
versi, total, urutan, ukuran, halaman dan tiket yang sudah ada divalidasi
sebelum pemasangan. Pergantian filter/ukuran membatalkan pembacaan sebelumnya.
Controller melepas observer/listener saat keluar. Saat menjadi desktop, isi
dikembalikan ke satu halaman sesuai ukuran, bukan mempertahankan semua batch.

OFFSET dan konsistensi native tetap; bukan snapshot lintas request. Perubahan
total/urutan yang terdeteksi meminta muat ulang, bukan mencampur hasil lama.
Posisi tiket pada kembali dari detail dibawa lewat posisi_tiket pada halaman
asal tiket tersebut. Tidak perlu memuat semua batch terdahulu untuk kembali.
Prototype detail tetap native; maksimal100 target tautan aktif. Target lain
tetap lewat GET native dan pemeriksaan izin server, bukan ID bebas.

Fixture PostgreSQL SCRAM loopback sekali pakai: ukuran, SQL LIMIT aktual,
halaman akhir/kosong, filter literal, nama, arsip, beberapa sumber satu tiket,
OperatorG1/G2, Admin dan fingerprint data baca. Browser320/390/1440 memeriksa
data ditahan, retry, respons lama, reload, service-worker ready dan Kembali.
Receipt exact dan hasil regresi disimpan di output tugas. Uji beban5000 sengaja
tidak dijalankan; tidak ada benchmark100 ribu/1 juta atau CI penuh.

Pemulihan: deploy kode v605 sebelumnya; tidak ada migrasi/format penyimpanan
baru. URL ukuran baru diabaikan oleh kode lama, yang memakai ukuran25 native.
Muatan lama tanpa footer baru menggunakan fallback GET, bukan menebak konteks.
Versi aset606 menghindari pencampuran normal aset605. Browser terpasang perlu
membuka ulang dokumen setelah rollback. Service-worker ready/reload bukan
bukti rehearsal image produksi exact; jangan menghapus cache pengguna.

Website: Panduan/Pembaruan/contoh ID dan EN perlu penilaian pemilik setelah
aplikasi exact SUCCESS; tidak ada penugasan atau publikasi Website di irisan ini.

Regresi Safari menemukan kegagalan baselinev605 pada fragmen QC legacy ketika target belum ada di shell. Pembanding baseline sintetis gagal sama. Hydration kini mencocokkan fragmen hanya terhadap ID/panel pada isi native yang sudah divalidasi, dan tetap mendahulukan tab_detail eksplisit. Tidak mengganti formulir/controller, draf, Simpan atau pengaman transaksi. Tes pemulihan opaque-commit yang asli dipertahankan tanpa melonggarkan assertion.
