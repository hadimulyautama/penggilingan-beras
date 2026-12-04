# Pagination Riwayat QC Gabah Basah

Baseline v608 b9ad053f948ee39eaded699a6b4101a382512d42. Fixture exact dengan
205 batch ×5 putaran membuktikan hanya200 batch tersedia pada daftar lama;
setiap batch tetap memuat10 pembacaan. Probe historis berada di luar suite
aktif, dengan guard import harus berasal dari arsip source exact.

Irisan hanya daftar Gabah Basah internal. Pilihan10/20/50/100, bawaan20.
COUNT dan pemilihan identitas batch dilakukan setelah predikat lokasi, kondisi
basah, belum dibatalkan, dan pencarian kode literal yang sama. Pembaca hasil
native kemudian membaca seluruh putaran hanya untuk batch terpilih. Tidak
menyalin rumus QC: nilai kadar air tersimpan, total sak lamur, warna dan detail
putaran tetap dari pembaca asal. Detail tidak terkena batas halaman daftar.

Urutan memakai waktu sampel terbaru, ID sampel terbaru sebagai pemecah waktu
sama yang sesuai urutan tampilan native, lalu ID batch. Urutan keanggotaan
batas200 lama memakai ID batch untuk tie, sedangkan tampilan lama menyusun
putaran berdasarkan ID sampel. Paging menghilangkan batas200 dan memakai
satu urutan tampilan yang deterministik. Fixture waktu sama dengan pencatatan
putaran baru pada batch lebih lama menguji pemecah tersebut.

Satu permintaan memakai snapshot REPEATABLE READ untuk COUNT, identitas dan
putaran; koneksi kembali ke isolasi default setelah sesi ditutup. Tidak
mengubah konfigurasi global, penulis atau schema. Lintas permintaan tidak
menjanjikan snapshot beku: append menolak total/konteks/sesi/urutan yang berubah
atau ID ganda. Tidak ada cache hasil antarpermintaan/perusahaan.

Memakai controller/pemilih halaman dari QC beras; tambahan adaptor hanya
label batch dan penghitung batch/putaran yang ditampilkan. Ringkasan UI bukan
rekap bisnis baru. Kontrol kerangka, form/node, header/sidebar, filter dan posisi
Kembali dipertahankan. HP meminta satu kelompok server sesudah gulir, dengan
retry tanpa duplikasi. Empty/read-failure tetap dibedakan, draft pencarian dan
fokus keyboard dipertahankan. Header QC6kolom dan kartu native tidak dirombak.

Audit filter: daftar Gabah Basah baseline tidak menyediakan filter periode
atau pemilih gudang lewat query. Gudang mengikuti hak/lokasi efektif akun.
Parameter awal/akhir/gudang yang datang dari konteks tetap dibawa pada URL,
ukuran/halaman dan Kembali, tetapi tidak diklaim menjadi filter baru. Tidak
mengubah semantik filter yang sebelumnya tidak ada. Input periode perlu
irisan tersendiri bila diminta. Portal dan tiga daftar QC lain tetap reader
serta batas sebelumnya. Regresi QC beras tetap diuji.

Validasi memakai PostgreSQL SCRAM loopback dan browser320/390/1440, fixture
kecil, dengan output/receipt/JUnit/hash/cleanup di
output/padiflow-qc-gabah-pagination-20261205. Tidak ada CI penuh atau benchmark
besar. Sesi GUI produksi authenticated belum diuji. COUNT tetap membaca
seluruh cakupan; tidak mengklaim perbaikan p95 atas arsip besar.

Paket609 diambil dari source rilis608 terisolasi, naik versi dan disinkron
melalui script resmi; manifest diuji. Tidak mengubah sumber bersama kotor,
kandidat G1ad3a609/sidebar/lencana yang HOLD, transaksi produksi, izin, skema,
perangkat, TeraFlow atau Console. Jalur pemulihan resmi ke v608 deployment
9456f783-d788-4aea-a2b7-0a5e051501d9, tanpa downgrade data/schema. Smoke rilis
hanya GET publik dan hash aset setelah Railway exact SUCCESS.

Dampak Website Panduan/Pembaruan/contoh ID/EN dicatat terpisah; tidak ditugaskan
atau diterbitkan otomatis. Tidak mengklaim semua daftar QC selesai.
