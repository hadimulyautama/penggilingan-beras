# Transfer peran dan sumber terpilih — 2 Desember 2026

Baseline aplikasi: 81da5457b99fb897f121d25ca49afa71f06e3cef.
Atas keputusan pemilik, Operator gudang tujuan dapat meminta barang jasa
pelanggan dalam perusahaan aktif yang sama. Pemilik tidak dialihkan ke pabrik;
persetujuan Admin dan pencatatan pelaksanaan oleh gudang asal tetap wajib.

Detail PK menawarkan Perintah transfer kepada Admin/Super Admin dan Minta lot
kepada Operator tujuan. Permintaan aktif ditelusuri melalui catatan yang sudah
ada. Detail sumber barang tersimpan juga membawa sumber langsung ke formulir
perintah Admin. Barang/pemilik/asal sudah terpilih; isi jumlah dan tujuan.
Kemasan memakai karung utuh, curah kg, karung kosong lembar. PK mempertahankan
pilihan karung bekas50kg +curah atau kg. Halaman Transfer memakai satuan sama.

Pembaca katalog/daftar memakai snapshot dalam satu panggilan baca saja, per
identitas, pemilik dan lokasi. Tidak ada cache lintas pengguna atau perubahan
algoritme saldo. Penulis selalu memeriksa ulang dan mengunci saldo. Dalam
fixture40sumber, respons kanonis tetap identik dengan kontrol tanpa snapshot;
SELECT untuk20pilihan turun1223→175(barang),1483→152(curah),483→98(karung kosong).
Angka ini bukan pengukuran latensi atau jaminan performa produksi.

Verifikasi:53kasus lokal terarah lulus, tanpa skip, PostgreSQL sekali pakai
dan Chromium390/1280. Mencakup peran, barang jasa, persetujuan/pelaksanaan,
pemilik, saldo, audit, retry/balapan serta jalur detail. Pemeriksaan akhir
paket604 dan smoke jalur detail dicatat terpisah di output tugas induk.
Tidak menjalankan CI, login/transaksi produksi, perangkat, migrasi atau
perubahan konfigurasi/role. Kegagalan Admin pada kejadian pengguna belum dapat
kita reproduksi dengan fixture valid; jalur Admin dan biaya pembaca diuji.

Paket tampilan603 diambil persis dari arsip baseline rilis, disunting pada
salinan sumber terisolasi lalu disinkronkan menjadi604; bukan dari checkout
bersama yang dirty. Bukti asal, runner dan hasil ada di
output/padiflow-transfer-peran-20261202 pada workspace induk.

Rollback: kembali ke deployment baseline81da545 jika aplikasi tidak sehat,
aset publik berbeda atau jalur transfer baru gagal. Tidak mengulang transaksi
produksi untuk verifikasi. Panduan dan contoh ID/EN mengikuti deployment SUCCESS.
