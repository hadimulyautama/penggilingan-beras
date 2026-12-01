# Pindah kepemilikan broken kemas otomatis

Stok Produk → Broken → **Pindah kepemilikan broken kemas otomatis**. Pilih
proses asal, cari pelanggan/pesanan tujuan atau pilih Pabrik, isi kg, periksa
dampak, lalu konfirmasikan. 800,00 kg setara 16 karung otomatis berukuran
50,00 kg. Karung tetap dihitung otomatis; jangan mencatat packing lagi.

Hak akses tetap mengikuti fitur kepemilikan yang ada. Pelanggan tujuan harus
aktif dan pesanannya berjalan. Saldo terikat, lokasi berbeda, data berubah,
dan jumlah di luar saldo bebas menolak penyimpanan. Preview serta kembali ke
detail tidak menyimpan. Kegagalan baca mempertahankan isian.

Simpan mengunci saldo dan proses, mengikat hasil yang sudah ada ke baris
sumber, lalu menggunakan penulis kepemilikan native dalam satu transaksi.
Tidak ada hasil produksi, penerimaan, packing, atau karung kosong baru.
Peristiwa native menyimpan audit dan sumber asal, serta memakai kunci retry
lama. Koreksi/pembatalan tetap melalui detail transaksi yang sama. Pecahan
sumber yang dikembalikan oleh koreksi tetap terikat ke transaksi asal;
penambahan berikutnya tidak boleh mengambil stok lain.

Jika respons Simpan terputus, gunakan **Periksa status simpan**. Jangan membuat
permintaan baru. Reload mempertahankan kunci yang sama. Pembaca status native
dan detail sumber tersimpan pada baseline sebelum perbaikan tetap dapat
membaca transaksi yang sudah committed bila kode di-rollback. Halaman sumber
hasil otomatis sendiri tidak tersedia di baseline tersebut: pertahankan draf
pending dan gunakan pembacaan status native untuk rekonsiliasi, bukan retry
buta. Rollback hanya kode; tidak menghapus/mengubah transaksi.

Cakupan rilis ini: hasil broken otomatis dan akses ke tombol sumber tersimpan.
Produk biasa, produk manufaktur, jenis hasil lain, serta aturan bisnisnya
mengikuti jalur existing; tidak digabung atau diubah menjadi kategori baru.

## Cakupan pesanan dan sisa kecil

Alokasi pesanan yang sudah ada tetap dilindungi. Bila masih ditopang hasil
otomatis, Simpan mengikat bagian itu dahulu ke sumber asal yang sama/gudang
yang berwenang, lalu mengalihkan hanya jumlah bebas yang disepakati. Keduanya
berada dalam satu savepoint dan satu commit. Preview tidak membukukan bagian
ini, dan menampilkan jumlah yang tetap dicadangkan. Audit tambahan menunjuk
peristiwa kepemilikan serta baris cakupan; jurnal peristiwa tidak diubah.

Ketersediaan sumber mengurangi pengeluaran aktual menurut FIFO pada gudang
yang sama sebelum alokasi tertunda. Angka pembaca dikembalikan ke presisi
penyimpanan dua desimal agar residu binary float tidak menahan satu perseratus
kg. Saldo positif 0,01 sampai 0,50 kg tetap bisa dialihkan; batas toleransi
operasi Isi Silo tidak digunakan untuk kepemilikan dan tidak diubah. Cakupan
yang belum terbukti pada gudang lain ditolak, bukan didanai dari sumber ini.

Tes browser memakai direktori sementara dan profil Chromium bawaan bila
pengaturan runner privat tidak tersedia; konfigurasi `UJI_BROWSER` tetap
dihormati. Ini tidak memicu atau menggantikan CI lengkap.
