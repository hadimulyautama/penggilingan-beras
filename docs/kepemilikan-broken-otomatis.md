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
