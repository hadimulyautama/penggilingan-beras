# Riwayat QC PK luar — pagination lot

Baseline v611 73a6965f7b1b13cea8834485c3610d1dc40ac392. Probe exact205lot ×5log
membuktikan batas lama200 tanpa pemilih ukuran. Probe31lot dengan waktu sama
membuktikan pemecah urutan native. Dua probe historis berada di luar suite
aktif; tidak membuat pengujian baseline gagal pada implementasi baru.

Hanya daftar internal QC PK luar. Item utama adalah PkPurchaseBatch, bukan
log QC atau nama supplier. COUNT dan LIMIT 10/20/50/100 (bawaan20) mengikuti
batas gudang dan pencarian kode literal sebelum pemilihan ID. Seluruh log lot
terpilih tetap dibaca native: enam komponen, nilai kualitas, pencatat, catatan
lab dan asal catatan lama. input_by kosong tetap Tidak tercatat; komponen
kosong tetap Belum dinilai, tidak dianggap nol atau Bersih. Banyak lot dari
supplier sama tidak digabung. Pemilik jasa tetap dari pesanan yang sah.

Adaptor PK hasil giling dipakai untuk PK luar dengan model/log dan nama FK
berbeda. Urutan utama waktu QC terakhir menurun; tie mempertahankan stable-sort
native berdasarkan waktu log tertua lalu ID log pertama. Key DOM integer UTC
mempertahankan arah segmen tanpa float. Reader sumber, rumus dan penomoran
putaran tidak disalin. COUNT, ID dan semua log memakai satu snapshot
REPEATABLE READ, pool kembali ke default, tanpa cache lintas request.

Tidak ada predikat status baru. Pagar ORM bersama menyaring lot dibatalkan
pada list/count/detail, seperti baseline; log aslinya tidak dihapus. Lot tanpa
log QC tidak menambah total. Asumsi awal fixture bahwa lot batal masih terlihat
dikoreksi berdasarkan app/models/cermin.py dan probe baseline khusus. Batas perusahaan,
gudang dan peran tidak berubah. Portal tetap reader dan scope native. Filter
periode atau query pemilih gudang tidak tersedia pada baseline kategori ini;
parameter konteks tetap dibawa pada URL/Kembali, bukan fitur filter baru.

Desktop memakai kontrol bawah10/20/50/100. HP meminta satu kelompok setelah
gulir, tanpa prefetch kelompok yang belum diminta. Sidebar/header dan kontrol
kerangka tetap, data menyusul, fokus dan draf pencarian dijaga. Uji native dan
browser320/390/1440 mencakup batas, seluruh putaran/nilai, legacy/penulis kosong,
komponen kosong, snapshot commit sesudah count, lot tanpa QC, pemilik, scope,
retry, respons lama, Back/Forward/refresh dan regresi kategori QC lain. Tidak
ada CI penuh atau benchmark besar. COUNT/sort log pertama pada arsip besar dan
GUI produksi authenticated belum diverifikasi; tidak mengklaim p95.

Paket612 disinkron dari source terisolasi melalui script resmi. Worker tidak
berubah; pemasangan PWA diuji. Rollback resmi ke v611 Railway
b9b3dcc3-7781-4772-aab6-57bf719d0b42 tersedia tanpa downgrade schema/data;
bukan klaim rehearsal image produksi exact. Tidak ada writer/transaksi
produksi, skema, izin atau perangkat yang diubah. Enam dampak Website ID/EN
dicatat terpisah, tanpa penugasan/publikasi otomatis. G1/sidebar HOLD tetap.
