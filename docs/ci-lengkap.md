# CI lengkap PadiFlow

Workflow `.github/workflows/uji.yml` hanya dijalankan atas instruksi manual pengguna. Gunakan `cakupan=semua` pada commit kandidat yang akan diterbitkan; hasil commit lama tidak menggantikan bukti kandidat akhir.

Cakupan penuh memiliki16 profil aktif:1 satuan,8 shard PostgreSQL,1 integrasi pengiriman/master/penerimaan sementara,1 retur pelanggan,1 retur pemasok beserta koreksi,2 Console/perusahaan/pemulihan akses (Chromium dan WebKit), serta2 Safari/iPhone operasional. Profil fokus `koreksi-bahan` adalah pilihan lain; file regresinya sudah termasuk shard penuh, sehingga profil fokus dilewati ketika cakupan semua dipilih.

Delapan shard mempertahankan seluruh berkas PostgreSQL, dengan marker `dua_aplikasi` dijalankan terpisah. Seluruh14 berkas yang mendeklarasikan marker tersebut harus terjadwal dalam profil integrasi:9 pengiriman/master/organisasi/monitoring/penerimaan,1 retur pelanggan,2 retur pemasok,2 Console. Tinjau ulang inventaris marker ketika menambahkan tes; jangan hanya mengecualikan marker dari shard tanpa menambahkan profil penggantinya.

Retur pelanggan mempertahankan guard port/nama `uji_tf_retur_*`. Retur pemasok memiliki database sendiri `uji_rsp_*` dan opt-in `UJI_RSP_DUA_APP=1`. Jangan menyatukan keduanya dengan melonggarkan guard. Seluruh database CI loopback, sementara, dan dibuat oleh service runner, tanpa rahasia atau akses Railway.

Integrasi memakai source TeraFlow dan Website/Console yang dipin ke commit rilis terverifikasi. Dua interpreter dipisahkan; browser Playwright dipasang untuk setiap versi interpreter yang benar-benar meluncurkannya. Kontrak autentikasi, pencabutan akses, tenant, stok dan idempotensi tetap diperiksa.

Seluruh 19 modul regresi/audit browser opt-in dijadwalkan eksplisit. Seed visual dan dua modul benchmark besar tetap terpisah; status dilewati harus dilaporkan secara eksplisit, bukan dihitung lulus. CI lengkap tidak berarti load test atau pembuktian GUI produksi dengan akun nyata.

Jika ada kegagalan, simpan JUnit/log, bedakan masalah aplikasi, fixture, dan kapasitas runner, kemudian uji ulang kandidat akhir. Promosi memeriksa SHA dan semua profil wajib SUCCESS. Perubahan CI saja tidak memerlukan migrasi atau koreksi transaksi. Rollback konfigurasi harus patch terarah dari main terkini, tanpa membatalkan perubahan Flow atau data produksi.

Laporan assertion memakai verbosity ringkas, sedangkan nama dan status setiap tes tetap dicatat. Ini mencegah perbandingan diff HTML registry besar mendominasi runner ketika assertion gagal; kondisi dan hasil tes tidak diubah.
