# Pembaca Detail QC Sosoh v1

Paket setelah #178 memindahkan pengambilan data detail internal ke Laravel for Rust: proses yang telah diizinkan, katalog beras (termasuk nonaktif), konteks hasil samping, seluruh sampel aktif/batal, seluruh delta hasil, jeda yang tidak dibatalkan, dan nama pengambil/pemeriksa. Aturan cakupan lokasi identik dengan pembaca daftar QC yang sudah aktif. Urutan identitas, jumlah menunggu, dan status sementara diperiksa Rust dan decoder. Semuanya satu transaksi PostgreSQL REPEATABLE READ, READ ONLY, pada pool pembaca existing (maksimal dua koneksi); tidak ada pool, schema, atau penulis baru.

Pintu masuk tetap Riwayat QC beras hasil sosoh → detail dan QC pada proses sosoh aktif. Detail kosong tetap 404. Daftar/filter/paginasi memakai pembaca Rust existing. Portal serta pemakai layanan lama yang tidak melewati dua pintu ini tetap Native. Template, CSS, JavaScript/React dan URL tidak berubah.

**Batas migrasi:** kalkulasi estimasi tetap Native: Fraction/pembagian sen, delta hasil menurut jendela waktu, gabungan jeda bertumpang tindih, titik tengah mikrodetik, rata-rata dan format lab. Fungsi-fungsi tersebut dan semua penulis QC dipagar sidik AST exact #178. Hanya loader Native diekstrak menjadi proyeksi murni yang dipakai kedua jalur. Tidak ada klaim estimasi sudah dimigrasikan, atau peningkatan latensi tanpa pengukuran yang sesuai.

Identitas/izin tetap diperiksa pada pintu Native. Server menurunkan gudang yang diizinkan dan menerbitkan proof pendek terikat perusahaan/ruang/aktor, tujuan, serta sidik parameter. Tenant/aktor bukan parameter browser. Reader memeriksa ruang database lagi dalam transaksi. Respons harus lengkap dan cocok source/tipe/relasi/urutan; hasil sebagian tidak pernah digabung dengan Native.

`PADIFLOW_RUST_QC_DETAIL=0` memulihkan seluruh pembacaan Native sebelum render; nilai default `1` memanfaatkan pembaca existing. Tidak tersedia, timeout, source mismatch, respons rusak/terlalu besar, reader lama 404 → seluruh pembacaan Native. Ini fallback **baca**, bukan mekanisme replay/fallback penulisan. `PADIFLOW_RUST_PELANGGAN=0` mematikan proses pembaca existing dan seluruh konsumennya; gunakan flag detail untuk rollback sempit. Tidak ada downgrade schema atau mutasi ketika rollback flag.

Metadata pemasok/KS-KL tetap berasal dari relasi catatan sumber yang sudah ada (#166), bukan ditebak dari sampel. Detail QC tetap menelusuri tautan proses; supplier/KS-KL tidak ditambahkan ke lokasi UI baru. Bobot, hasil fisik, stok, audit/riwayat produksi, penulis QC #178, finalisasi siklus dan aturan tiket #177 tidak berubah.

Gerbang: oracle Native snapshot, kosong/aktif/batal/tutup/master historis, sumber input estimasi lengkap, izin/cakupan/perusahaan/proof, fallback, alur UI WebKit HP/desktop, startup/shutdown/pool dan image resmi. Bukti penulis dan UI/aset yang exact dipakai ulang; tanpa CI penuh atau transaksi produksi. Log/receipt hanya data sintetis dan identitas sumber/image, bukan rahasia.

Koneksi detail Native dilepas setelah seluruh data/konteks dimaterialisasi, sebelum renderer navigasi membuka sesi baca sendiri. Ini mencegah kehabisan pool saat GET bersamaan tanpa mengubah ukuran pool, cache global, hasil tampilan, izin atau fallback. Regresi menguji tidak ada koneksi detail tertahan pada saat renderer dipanggil, baik Rust aktif maupun Native fallback. Batas request/shutdown tidak dinaikkan.

Predicate izin Native `boleh_jenis(..., "penyosohan")` dan pembacaan cakupan gudang memakai sesi detail yang sudah dipegang pemanggil. Jalur tanpa sesi pemanggil tetap memakai pembuka sesi lama. Tidak mengubah isi predicate, identitas, otorisasi atau pooling; regresi Operator membuktikan pembacaan lengkap berhasil walau hanya satu slot koneksi tersedia.
