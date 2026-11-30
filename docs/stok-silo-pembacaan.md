# Pembacaan saldo silo pada halaman

Halaman GET/HEAD mengelompokkan tujuh arus native menurut silo sebelum
menggabungkannya ke daftar silo. Ini menghindari pemindaian histori berulang
untuk setiap silo, tanpa tabel proyeksi, indeks atau migrasi tambahan.

Ekspresi bobot, pemilik, pembatalan dan pemakaian karung dinamis tetap berasal
dari `_kolom_saldo_silo`; penjumlahan dan clamp tetap memakai
`_jumlah_saldo_silo`. Saldo pabrik dan jasa tetap dihitung terpisah pada
`hitung_stok_silo`, sesuai kontrak toleransi per pemilik.

Yang disimpan lintas request hanya bentuk SELECT untuk tiga filter pemilik,
tanpa sesi, identitas perusahaan, parameter transaksi atau nilai saldo.
Hasil saldo tetap dibaca dari database dan hanya menggunakan memo GET
existing. Sesi dengan perubahan tertunda, POST dan pekerja tetap memakai
SELECT native lama. Simpan, koreksi, pembatalan, audit dan timbangan tidak
diubah.

Regresi terarah: `tests/pg/test_saldo_silo_berkelompok.py` membandingkan seluruh
arus dengan native, termasuk pemilik, lokasi, baris dibatalkan, silo kosong,
bobot karung yang berubah, pembacaan baru setelah commit dan fallback transaksi.
Benchmark memakai PostgreSQL loopback sekali pakai dan data sintetis; pisahkan
waktu request, eksekusi SQL dan render. Hasil lokal tidak menyatakan SLA atau
latensi produksi.

Rollback memakai kode rilis sebelumnya tanpa pemulihan database atau backfill.
Tidak ada struktur data baru yang perlu dibaca oleh versi sebelumnya.

## Saldo fisik semua pemilik pada koreksi

`_saldo_silo_halaman(..., "semua")` mengikuti saldo operasional native:
`max(0, saldo_pabrik) + max(0, saldo_jasa)`. Defisit historis kecil pada satu
kategori tidak mengurangi saldo kategori lain. Contoh: pabrik 40,25 kg dan
jasa −0,25 kg menghasilkan ketersediaan 40,25 kg; jumlah arus bertanda tetap
40,00 kg dan histori tidak ditulis ulang. Jasa tetap satu kategori native,
bukan clamp terpisah untuk setiap pesanan.

Konteks, sidik acuan, serta ringkasan peristiwa koreksi baru memakai pembaca
ini. Validasi sumber dan penulis transaksi tidak diganti. Replay kunci yang
sudah tercatat tetap mengembalikan hasil peristiwa aslinya, termasuk ringkasan
lama. Tidak ada backfill, perubahan skema, atau perubahan toleransi timbang.
Sesi transaksi atau GET dengan perubahan tertunda membaca dua kategori dalam
satu SELECT native sebelum autoflush; GET bersih memakai pembaca kategori
yang sudah ada. Rollback kode tidak memerlukan rollback data.
