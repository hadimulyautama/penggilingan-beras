# Pengukuran dan optimasi Monitoring Console

Lingkup baca Monitoring terikat perusahaan layanan dan produk aktif. Keputusan sesi, peran, serta produk diperiksa pada setiap permintaan; hasil otorisasi tidak dicache. Perubahan pembacaan statistik tidak boleh mengubah transaksi produksi, keanggotaan, atau hak operator.

Statistik periode tetap digabung dalam satu SELECT. Hitungan empat jendela aktivitas memakai satu subquery yang mengelompokkan pasangan `(jenis_akun, akun_id)` dan waktu interaksi terakhir. Subquery hanya memerlukan jendela aktivitas terpanjang, sementara grafik dan metrik periode tetap membaca rentang pilihan pengguna. Ini mempertahankan deduplikasi akun lintas PadiFlow–TeraFlow dan membedakan ID staf dari ID pelanggan yang sama. Akun nol serta event masa depan tetap dikecualikan dari aktivitas.

Panel harian, aplikasi, dan fitur juga mengelompokkan pasangan akun terlebih dahulu, lalu menjumlahkan interaksi dan menghitung kelompok akun. Ini mempertahankan hitungan pengguna unik tiap dimensi tanpa menyortir seluruh event berulang untuk DISTINCT. Urutan fitur dengan jumlah sama diikat ke aplikasi dan nama layar agar pergantian rencana SQL tidak mengacak top15 saat polling. Jumlah interaksi dijumlahkan sebagai bigint; data tidak diambil ke Python atau dicache.

Pengelompokan menambah pembacaan event tetapi mengurangi pekerjaan DISTINCT berulang. Terima perubahan hanya setelah membandingkan latensi, CPU, memori, I/O, dan rencana SQL pada fixture yang sama; jumlah SELECT saja tidak membuktikan penghematan. Tidak ada indeks, tabel ringkasan, cache, atau worker baru untuk perubahan ini.

Pada BFF Console, GET polling dapat langsung memakai endpoint data yang sudah memeriksa sesi aktual. Ini tidak berlaku pada autentikasi global atau POST. Penolakan sesi401 dipertahankan langsung. Gangguan transport tidak memulai pemeriksaan kedua yang memperpanjang tunggu. Kegagalan HTTP lain tetap memeriksa sesi bila diperlukan untuk mempertahankan respons akses lama. Kegagalan tidak menampilkan data baru atau menghapus cookie kecuali sesi benar-benar ditolak.

## Bukti yang diperlukan

- Fixture PostgreSQL terisolasi dan berpagar, dengan100ribu,1juta,3juta event, beberapa perusahaan, distribusi produk serta waktu yang dinyatakan.
- Rentang7/30/90hari, semua aplikasi maupun filter per aplikasi, kasus kosong, serta beberapa klien sekaligus.
- SQL/request, perjalanan HTTP, p50/p95/p99, waktu koneksi, CPU/memori/I/O dan EXPLAIN ANALYZE BUFFERS hanya pada fixture. Nyatakan batas sampel, kondisi cache, dan metrik yang tidak terukur.
- Oracle terpisah untuk hitungan; tanggal/batas waktu, tipe akun dengan ID sama, interaksi lintas aplikasi, event lama/masa depan, dan tenant asing.
- Sesi palsu/dicabut, pengguna nonaktif/peran turun, produk nonaktif, serta respons konteks keliru tetap ditolak. Pembacaan regresi dijalankan dengan transaksi READ ONLY.
- Semua lonjakan dan kegagalan timeout disimpan. Ketidakpastian tail diperiksa dengan urutan pembanding bergantian; jangan memilih hanya hasil yang menguntungkan.
- Chromium dan WebKit memeriksa draf, filter, pemulihan akses, serta pemisahan heartbeat basi dan health belum diketahui.

CI consumer privat Console harus mem-pin SHA backend kandidat yang diuji. Hasil dari commit lain tidak menggantikan gerbang rilis. Laporan PR mencantumkan pasangan commit, run, hasil sebelum–sesudah, batas bukti, dan verifikasi rilis.

## Rollback

Tidak ada migrasi atau penulisan ulang data. Jika ada masalah hitungan, akses, atau respons, kembalikan hanya pembacaan Monitoring dan helper polling melalui patch dari main terkini. Pertahankan perubahan Flow lain, jalankan regresi relevan, dan jangan membuat transaksi pengganti atau menurunkan skema.
