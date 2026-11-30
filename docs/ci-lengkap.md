# CI lengkap PadiFlow

Workflow `.github/workflows/uji.yml` hanya dijalankan atas instruksi manual pengguna. Gunakan `cakupan=semua` pada commit kandidat yang akan diterbitkan; hasil commit lama tidak menggantikan bukti kandidat akhir.

Cakupan penuh memiliki20 profil aktif di dua run:18 pada PadiFlow (1 satuan,8 shard PostgreSQL,1 integrasi pengiriman/master/penerimaan sementara beserta audit transfer historis,1 retur pelanggan,1 retur pemasok beserta koreksi,3 shard audit browser opt-in,1 audit peran,2 Safari/iPhone operasional), serta2 consumer Console/perusahaan/pemulihan akses pada repo privat (Chromium dan WebKit). Profil fokus `koreksi-bahan` adalah pilihan lain; file regresinya sudah termasuk shard penuh, sehingga profil fokus dilewati ketika cakupan semua dipilih.

Delapan shard mempertahankan seluruh berkas PostgreSQL, dengan marker `dua_aplikasi` dijalankan terpisah. Seluruh14 berkas yang mendeklarasikan marker tersebut harus terjadwal dalam profil integrasi:9 pengiriman/master/organisasi/monitoring/penerimaan,1 retur pelanggan,2 retur pemasok,2 Console di consumer privat. Tinjau ulang inventaris marker ketika menambahkan tes; jangan hanya mengecualikan marker dari shard tanpa menambahkan profil penggantinya.

Retur pelanggan mempertahankan guard port/nama `uji_tf_retur_*`. Retur pemasok memiliki database sendiri `uji_rsp_*` dan opt-in `UJI_RSP_DUA_APP=1`. Jangan menyatukan keduanya dengan melonggarkan guard. Seluruh database CI loopback, sementara, dan dibuat oleh service runner, tanpa rahasia atau akses Railway.

Integrasi memakai source TeraFlow dan Website/Console yang dipin ke commit rilis terverifikasi. Dua interpreter dipisahkan; browser Playwright dipasang untuk setiap versi interpreter yang benar-benar meluncurkannya. Kontrak autentikasi, pencabutan akses, tenant, stok dan idempotensi tetap diperiksa.

Seluruh 19 modul regresi/audit browser opt-in dijadwalkan eksplisit. Seed visual dan dua modul benchmark besar tetap terpisah; status dilewati harus dilaporkan secara eksplisit, bukan dihitung lulus. CI lengkap tidak berarti load test atau pembuktian GUI produksi dengan akun nyata.

Jika ada kegagalan, simpan JUnit/log, bedakan masalah aplikasi, fixture, dan kapasitas runner, kemudian uji ulang kandidat akhir. Promosi memeriksa SHA dan semua profil wajib SUCCESS. Perubahan CI saja tidak memerlukan migrasi atau koreksi transaksi. Rollback konfigurasi harus patch terarah dari main terkini, tanpa membatalkan perubahan Flow atau data produksi.

Laporan assertion memakai verbosity ringkas, sedangkan nama dan status setiap tes tetap dicatat. Ini mencegah perbandingan diff HTML registry besar mendominasi runner ketika assertion gagal; kondisi dan hasil tes tidak diubah.

## Gerbang consumer privat

Repo `hadimulya-website` bersifat privat. Jangan menyalin source privat ke repo PadiFlow atau memasang PAT ke workflow publik untuk membuat checkout berhasil. Workflow Console yang sudah ada menguji dua berkas integrasi HTTP Console, browser perusahaan sendiri, dan pemulihan akses; ia juga menjalankan suite frontend dan otorisasi yang lebih luas.

Setelah SHA final kandidat PadiFlow dibekukan, pin checkout backend pada branch CI privat Console ke SHA penuh itu, kemudian jalankan workflow `console.yml` Chromium/WebKit. Perubahan branch tersebut hanya pin CI; source aplikasi Console tetap pada rilis yang diverifikasi. Branch CI privat tidak perlu dipromosikan atau dideploy untuk menguji PadiFlow.

Sebelum promosi PadiFlow, periksa ulang lewat API GitHub: run PadiFlow memakai SHA kandidat tepat, semua18profil wajib SUCCESS; run consumer memakai SHA branch CI privat tepat, backend yang dipin sama dengan kandidat, kedua browser SUCCESS. Kegagalan/tidak tersedia/belum selesai pada salah satu run menutup promosi. Catat dua URL run dan kedua SHA pada PR/receipt. Hasil consumer lama tidak menggantikan pin kandidat baru. Profil fokus kondisional adalah satu-satunya job yang diharapkan skipped dalam cakupan semua; benchmark/seed visual dicatat tersendiri.
