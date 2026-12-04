# Pagination QC PK hasil giling

Baseline v610 c7bad16906285013b47fe3eae17dc581a2d0a6cd. Probe exact sintetis
205 proses ×5 log membuktikan hanya 200 proses tersedia, tanpa pilihan ukuran.
Kadar air 15,0%, broken 18,0% dan nilai kualitas 91,67 tetap dari seluruh log.
Probe historis dan probe khusus urutan tie berada di luar suite aktif.

Irisan hanya daftar internal PK hasil giling. COUNT dan pemilihan ID proses
memakai cakupan native sebelum LIMIT 10/20/50/100 (bawaan20). Seluruh log proses
terpilih, asal supplier/langsung/lot, plat, pemilik dan penilaian enam komponen
kemudian dibaca oleh reader lama tanpa salinan rumus atau perubahan sumber.
Komponen belum terisi tetap Belum dinilai dan tidak masuk pembagi. Proses tanpa
log QC tidak menambah total. Tidak ada filter status/cancellation baru.

Adaptor paging gabah diekstrak menjadi pemilih induk bersama; predicate bisnis
masing-masing tetap di cabang native. Snapshot REPEATABLE READ mencakup count,
ID dan log/asalan. Pool kembali ke default, tidak ada cache antarpermintaan.
Header/sidebar, kontrol kerangka, fokus/draf, pencarian kode literal, URL
ukuran/halaman, Kembali/posisi dan retry memakai komponen bersama tanpa JS baru.
Satu proses tetap satu item walau mempunyai banyak putaran atau asal bahan.

Urutan utama tetap waktu QC terakhir menurun. Untuk waktu sama, native lama
menyusun putaran menaik lalu stable-sort proses; kandidat menjaga waktu log
tertua dan ID log pertama sebagai pemecah tie, bukan menggantinya dengan ID
proses terbaru. Probe baseline31proses membuktikan urutan ini. Subquery log
pertama memakai relasi proses yang sama; key DOM memakai ordinal mikrodetik
UTC integer dan pembalikan segmen naik agar penjaga append tetap ketat tanpa
pembulatan float. Tidak menjanjikan snapshot beku lintas GET; perubahan total,
konteks, ID ganda atau urutan menolak append secara aman.

Baseline tidak menyediakan filter periode atau picker gudang lewat query pada
kategori ini. Konteks awal/akhir/gudang tetap dibawa, bukan filter baru. Gudang
berasal dari lokasi efektif akun. Portal dan PK luar tetap reader lama. Detail
PK tidak dibatasi ukuran halaman dan ekspor/PDF tidak diubah.

Uji PostgreSQL loopback SCRAM kecil dan browser Chromium/WebKit320/390/1440:
ukuran/batas, seluruh putaran dan angka native, komponen kosong, banyak sumber,
pemilik, ties lintas halaman, commit sesudah count, batas gudang/perusahaan,
HTML tertahan, pencarian, retry/response lama tanpa duplikasi, Back/Forward,
refresh, fokus/draf dan regresi QC gabah/beras/detail. Tanpa CI penuh, benchmark
besar, writer, skema, izin, transaksi produksi atau perangkat. COUNT dan sorting
log pertama tetap perlu membaca cakupan filter; performa arsip besar belum
dibuktikan dan tidak diklaim p95 membaik.

Paket611 disinkron dari source terisolasi. Worker tidak berubah; pemasangan
PWA diuji. Rollback resmi v610 Railway d09ee6b5-db75-4ecd-bf5b-5ead89e4ef1a,
tanpa downgrade schema/data. Bukan klaim rehearsal image produksi exact. GUI
produksi authenticated belum diuji. Enam dampak Website ID/EN dicatat terpisah,
tanpa penugasan/publikasi otomatis. Kandidat berat G1/sidebar tetap HOLD.
