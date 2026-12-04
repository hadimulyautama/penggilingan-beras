# Riwayat QC Gabah Kering — pagination batch

Baseline v6099b571d8eb5e5f93d6fc1b14d9184c243343110cd. Probe sintetis
exact205batch ×5putaran membuktikan batas lama200 dan tidak ada pilihan ukuran.
Probe historis berada di luar suite aktif; kesalahan path koleksi awal tidak
dihitung sebagai hasil runtime. Source import dijaga dari arsip exact.

Perubahan hanya mengaktifkan adaptor batch gabah yang sudah ada untuk kategori
Gabah Kering dan membuat URL adaptor mengikuti jenis tujuan. COUNT, pemilihan
ID dan seluruh putaran batch terpilih memakai snapshot REPEATABLE READ yang
sama. Rumus QC, parent mean, lokasi efektif, penulis, izin, detail dan portal
memakai kontrak native. Tidak ada duplikasi logika bisnis. Gabah Kering tetap
tidak mempunyai tampilan lamur; nilai belum tersedia bukan nol buatan.

Desktop10/20/50/100, bawaan20; HP mengambil satu kelompok setelah gulir. Satu
batch tetap satu item meski banyak putaran. Pencarian kode literal, total
seluruh hasil berizin, ukuran/halaman/posisi, deep link dan Kembali dipertahankan.
Urutan waktu+ID sampel+ID batch mengikuti adaptor Gabah Basah. Kontrol kerangka
langsung siap, datanya menyusul tanpa mengganti header/sidebar/form. Retry dan
respons lama memakai pengatur bersama tanpa perubahan JS baru.

Baseline tidak menyediakan filter tanggal atau query pemilih gudang pada
kategori ini. Parameter konteks awal/akhir/gudang tetap dibawa tanpa diklaim
menjadi filter baru; batas gudang tetap dari akun/lokasi efektif. PK luar dan
PK hasil giling belum dipaginasi dan tetap di antrean audit. Ekspor/PDF tidak
diubah atau dibatasi diam-diam oleh ukuran daftar.

Uji terarah PostgreSQL sintetis loopback, Chromium dan WebKit320/390/1440:
batas200 lama, ukuran10/20/50/100, seluruh putaran, rata-rata native14,00%, tanpa
lamur, ties, pembatalan, sisipan sesudah count, gudang/kategori asing dan sesi
perusahaan asing, kerangka tertahan, pencarian, retry tanpa duplikasi, Back/
Forward/refresh, fokus dan draf. Regresi Gabah Basah, detail dan QC beras.
Tidak ada CI penuh, benchmark besar, data atau transaksi produksi yang diubah.

Paket610 disinkron dari source terisolasi melalui script resmi. Worker/schema
identik; pemasangan PWA diuji, bukan klaim rehearsal image produksi exact.
Pemulihan resmi v609 deployment8e743368-4090-4822-9218-85e65687d3fb tersedia tanpa
downgrade data/schema. GUI authenticated produksi dan p95 arsip besar belum
dibuktikan. Enam permukaan WebsiteID/EN dicatat terpisah tanpa penugasan atau
publikasi otomatis. G1ad3a609/sidebar HOLD tetap tidak disentuh.
