# Pencarian pengguna Peta akses Console

Kandidat ini hanya mengganti predikat perusahaan pada pencarian staf dengan CTE ID yang dievaluasi langsung dalam setiap SQL COUNT/halaman. Batas identitas titik, diagnosis, pemulihan, hak produk dan auth endpoint tidak berubah. Anggota nonaktif tetap dapat didiagnosis; ini bukan pemberian akses. Akun platform dan akun tanpa anggota mengikuti kebijakan warisan lama yang sama.

Basis: PadiFlow #132 `01dd8d779d7ad95616e38b6ca5745941bb423788`. TeraFlow #28 tetap `ac674ed3707646bcd2336f3a4af49da53e9cc4cc`, tanpa perubahan provider TF. Endpoint GET `/internal/console/peta-akses` dan consumer `/console/peta-akses` mempertahankan parameter, hasil, urutan, pagination serta pemeriksaan sesi aktual. Tidak ada cache otorisasi, indeks, migrasi atau writer baru.

Perubahan ini terpisah dari daftar identitas gabungan, pemilih anggota, polling health dan bootstrap bersama. Tidak memerlukan perubahan consumer atau kontrak antaraplikasi. Rollout cukup provider PF melalui slot resmi; rollback dengan membalik commit kandidat saja tanpa downgrade schema atau pembalikan data; jangan membatalkan rilis Flow lain. Jangan sertakan patch lain saat mempromosikannya.

Bukti kinerja exact, oracle kesetaraan, izin/isolasi, heartbeat, pemulihan dan batas perangkat berada di checkpoint audit `access-search-132-20261201`. Gunakan data sintetis terisolasi; tidak ada transaksi produksi yang dibaca/diubah oleh benchmark. CI penuh, push dan deploy belum diizinkan pada irisan ini.

## Hasil fixture terisolasi

Melalui consumer Console ea10 yang sebenarnya ke provider PF132, dengan otorisasi aktual pada setiap endpoint: 320 pengukuran pada 100 ribu/satu juta akun serta 40 pengukuran tambahan kebijakan warisan. Per rute/varian ada 20 sampel terukur pada urutan ABBA/BAAB yang ditetapkan sebelumnya. JSON lengkap, HTML lengkap dan total oracle independen sama.

| Cakupan satu juta akun | p95 awal → kandidat |
| --- | --- |
| Pencarian lokal luas | 5.564 → 833 ms |
| Pencarian ID lokal | 2.702 → 686 ms |
| Diagnosis perusahaan lain | 2.644 → 560 ms |
| Lokal dengan kebijakan warisan | 2.955 → 1.250 ms |

Kueri tetap 14 dan HTTP native tetap 2 pada rute berscope. Kontrol tanpa perusahaan memiliki SQL/parameter identik: p95 218→221 ms pada 100 ribu dan 1.900→1.840 ms pada satu juta. Tidak mengklaim seluruh waktu bebas variasi atau SLA produksi. Target200ms belum tercapai pada satu juta; pemindaian role platform dan pencarian global masih menjadi batas. Tidak menambah indeks, cache izin atau tuning database untuk mengejar angka.

PG fixture dibatasi 2CPU/2GiB pada host bersama; satu namespace operasional, bukan1000database perusahaan. p99 dengan20sampel adalah maksimum teramati, bukan estimasi populasi yang stabil. SQLms mencakup driver/jaringan/event-loop, bukanCPUserver murni. Telemetri CPU/RAM/I/O/koneksi/lock disimpan; waktu antrean pool serta konkurensi penulis produksi belum dipisahkan.

49 skenario terarah lulus. Browser Chromium pada390/1440px memverifikasi hasil, perubahan anggota langsung terlihat, anggota nonaktif tidak mendapat hak produk, dan pencabutan peran memberi401 dengan form login serta cookie dihapus. Keanggotaan perusahaan lain tetap. Tes awal diperbaiki pemanggilannya (fixture harus dikelompokkan dan cookie lama tidak diberi environment benchmark); aplikasi tidak diubah untuk melewati pemeriksaan. Tidak ada CI penuh, push atau deploy pada bukti ini.
