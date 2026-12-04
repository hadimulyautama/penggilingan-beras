# Riwayat QC beras — satu proses per kelompok server

Baseline v607: 0abae5781c8c1778a7d5d21ad9b218da3a52e225. Native
/riwayat-qc/beras-hasil-sosoh membatasi daftar menjadi200 proses tanpa pilihan
ukuran atau jalan ke proses setelahnya. Pembanding pada205 proses sintetis,
dengan sample ties dan beberapa sampel per proses, mengembalikan200. Pembanding
valid memakai arsip baseline; guard fixture mewajibkan lokasi import app berada
di arsip exact. Percobaan awal yang mengimpor worktree kandidat dibuang.

Irisan terpilih: daftar QC beras internal, tersedia bagi operator Penyosohan
sesuai predicate lama. Retur Supplier tetap dicatat sebagai ukuran tetap20;
filter dinamisnya masih membutuhkan pembacaan luas sehingga tidak dipilih
untuk patch LIMIT sederhana. Riwayat giling/pengeringan dan daftar lain belum
diklaim mengikuti standar baru.

Ukuran valid10/20/50/100, bawaan20. Cakupan lokasi existing serta pencarian kode
literal diterapkan di SQL sebelum COUNT, LIMIT dan OFFSET. Satu item adalah
satu proses; semua sampel pembentuk hitungan tetap diperhitungkan. Urutan tetap
MAX(waktu_sampel) turun lalu ID turun. Detail tidak memotong sampel/putaran.
COUNT memindai seluruh cakupan, bukan jumlah di halaman; ini bukan klaim
percepatan agregasi pada histori besar. Tidak ada benchmark100k/1juta.

Kontrol berada di bawah daftar; pencarian, ukuran dan tab/kerangka tersedia
sebelum data, ukuran menunggu dinonaktifkan dan total belum tersedia tidak
menjadi0. Hidrasi mempertahankan simpul pencarian/pemilih ukuran. Komponen GET
mengikuti pola Barang Masuk: satu pemilik baca, abort/generation, stamp sesi,
peran/gudang/cap/version, sidebar/header tetap, error/retry serta fallback GET.
HP menambah satu kelompok sesudah gulir; tidak ada prefetch seluruh arsip.
Konteks/filter/ukuran/halaman dibawa ke detail dan posisi Kembali. Native modal
terbuka menahan perpindahan agar isian tidak ditimpa. Respons lama, duplikasi,
perubahan total/sesi dan urutan bertabrakan tidak dipasang. OFFSET tetap tidak
menjanjikan snapshot beku lintas permintaan saat QC baru masuk. Total dan
baris dalam satu permintaan memakai REPEATABLE READ hanya pada sesi daftar;
tidak mengubah konfigurasi global atau penulis. Fixture menyisipkan proses dan
sampel setelah COUNT: respons pertama tetap21 proses, respons berikut22; opsi
koneksi kembali READ COMMITTED saat sesi selesai.

Portal tetap pembaca legacy dengan batas dan scope sebelumnya; komponen baru
internal saja. Tidak mengubah skema, izin, sample identity, hitungan mutu,
penulis QC/transaksi/stok, perangkat, sidebar atau kandidat G1 yang HOLD.
Source paket608 disinkronkan dari salinan rilis607 terisolasi memakai script
resmi; sumber bersama yang kotor tidak ditimpa.

Bukti test/JUnit, source hashes, screenshot dan cleanup berada di
output/padiflow-qc-list-pagination-20261205. Tes terarah Chromium/WebKit dan
PostgreSQL sintetis, bukan CI penuh. Setiap fixture dihentikan/dihapus. Read
parity menguji proses/sampel/audit tidak berubah; regresi writer hanya sintetis.
Sesi produksi terautentikasi belum diverifikasi. Smoke produksi hanya GET
publik/asset/penolakan anonim setelah exact Railway SUCCESS.

Rollback kode resmi ke v607 deployment5a7beae1-6475-4058-a181-6e51f1a93be4,
tanpa downgrade skema/data. Kontrak URL lama tetap valid dan baca detail lama
tetap native. Dampak Panduan/Pembaruan/contoh ID/EN dicatat terpisah untuk
rekonsiliasi pemilik Website setelah rilis; tidak ditugaskan atau diterbitkan
otomatis dan tidak diklaim enam pemeriksaannya selesai.
