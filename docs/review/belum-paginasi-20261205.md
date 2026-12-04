# Barang Masuk — Belum diterima, ukuran halaman dan gulir HP

Baseline produksi: v606, c07456ad0f4b7fc40d786548a44286a6187183ba.
Satu irisan presentasi/pembacaan: parameter batas tervalidasi 10/20/50/100,
bawaan 20 untuk antrean Belum diterima; Diterima mempertahankan kontraknya.
Filter dan izin diterapkan server sebelum LIMIT/OFFSET. COUNT dan pilihan nama
masih memakai pembaca native; ini bukan optimasi biaya pemindaian seluruh arsip.

Desktop memakai kontrol bawah daftar. HP meminta satu halaman berikutnya
setelah pengguna menggulir, menambahkan simpul kartu native tanpa mengganti
kartu lama, dan menyediakan Coba lagi serta penanda habis. Tidak ada prefetch
seluruh daftar. Struktur tabel/kartu dan tombol penerimaan tetap dari macro
native. Parameter opsional tiket_meta memberi identitas kartu hanya di daftar
ini; pemanggil macro lain tidak berubah.

Urutan antrean tetap tiket TERBUKA dahulu, lalu tanggal dan ID menurun.
Validasi append memakai tuple yang sama, bukan ID saja. Respons lama,
perubahan jumlah/konteks/sesi/versi, duplikasi dan urutan bertabrakan tidak
boleh dipasang. OFFSET antarpemintaan tetap mengikuti semantik existing;
tidak menjanjikan snapshot yang dibekukan selama pengguna menggulir.

Kembali dari detail membawa halaman/filter/ukuran dan identitas tiket.
Pemulihan posisi menggunakan pengamat layout yang sudah ada. Perubahan mode
HP ke desktop mengembalikan satu halaman native. JS tidak tersedia atau aset
opsional gagal: form GET, tautan halaman dan kontrol penerimaan native tetap
ada. Tidak ada perubahan writer, validasi aksi, status, audit, stok, skema,
hak akses, perangkat, sidebar, portal atau kandidat ad3a609 yang HOLD.

Pengujian menggunakan PostgreSQL SCRAM loopback milik task dan browser
Chromium/WebKit dengan data sintetis. Receipt, JUnit, hash sumber, screenshot
dan bukti cleanup berada di output/padiflow-belum-pagination-20261205.
CI penuh tidak dijalankan. Benchmark 100 ribu/1 juta tidak dijalankan.

Pemulihan kode: kembali ke deployment v606 c07456a melalui prosedur Railway
existing. Tidak ada migrasi atau format simpan baru yang perlu dibalik.
Paket tampilan 607 disinkronkan dari salinan sumber rilis 606 yang terisolasi
melalui scripts/sinkron.py; manifest wajib cocok. Checkout tampilan bersama
yang kotor tidak ditimpa. Sesi produksi terautentikasi belum diverifikasi;
smoke produksi hanya GET publik/penolakan tanpa login.

Dampak Website: Panduan/Pembaruan/contoh ID dan EN perlu direkonsiliasi oleh
pemiliknya setelah exact deployment SUCCESS; tidak ada penugasan atau
publikasi Website otomatis dari irisan ini. Enam pemeriksaan tersebut tidak
diklaim selesai oleh tes aplikasi.
