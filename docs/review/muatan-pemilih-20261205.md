# Pemilih kiriman Muatan

Baseline v612, 40e9c9eef9c0820ef9fb0cb8aff9d38036af23ee. Audit sintetis
26 kiriman / 27 penerima menunjukkan GET /muatan tanpa ID membaca seluruh
lembar editor: 397 kueri pada sampel hangat, median HTTP 332,44 ms (n=3).
Jalur Pengiriman → detail → Catat muatan sudah mempunyai kerangka segera
serta hanya membaca kiriman terpilih; jalur itu tidak dioptimasi ulang.

Pemilih baru hanya membaca ID kelompok, pelat, kode, nama penerima dan status.
Tidak membaca item, saldo, token pemeriksaan atau audit penyelesaian; tidak
mengambil kunci pengeluaran. COUNT kelompok, ID halaman dan anggota memakai
satu snapshot PostgreSQL REPEATABLE READ, kemudian sesi ditutup sebelum
render. Pool kembali ke isolasi bawaan. Tidak ada cache lintas permintaan.

Satu kiriman tetap satu kartu, seluruh penerimanya disebutkan. Pencarian
kode/nama/pelat literal dilakukan sebelum pengelompokan dan LIMIT; kelompok
yang cocok tetap memuat penerima lain. Nama anggota selesai/batal juga dapat dicari bila kelompoknya masih aktif.
ID wakil mengikuti perintah aktif terbaru agar identitas kartu tetap stabil. Status kelompok dihitung dari seluruh anggota,
termasuk catatan batal; tidak membuat status bisnis baru. Hak G1/G2 tetap
saling menggantikan sesuai kontrak native, Admin membaca saja. Ruang data,
login/peran dan klaim perusahaan tetap lewat gerbang yang sama.

Desktop 10/20/50/100, bawaan 20, kontrol bawah; HP meminta kelompok server
berikutnya setelah gulir. Kerangka khusus, pencarian dan kontrol menunggu
tanpa angka rekaan; kontrol dipertahankan ketika isi dipasang. GET gagal dapat
diulang, respons lama diabaikan. Back dari kartu mobile kembali ke halaman
server dan posisi kartu terpilih, termasuk tombol Kembali editor. Alamat bingkai dan
history diperbarui bersama; bukan memuat semua kelompok sebelumnya.

Memilih kartu membuka /muatan?perintah=ID. Pembaca editor, dua API papan,
pratinjau, Simpan, validasi, stok, penyelesaian dan format pemulihan native tidak
berubah. Setelah GET pembanding sukses, penanda lastRequest dilepas bersama
uncertain; isian yang belum cocok tetap disimpan. GET gagal tidak melepas
penanda. Ini hanya metadata UI, tanpa Simpan ulang atau perubahan writer. Parameter editor lama tanpa ID (item/semua) tetap native. Draf sesi
lama tidak dipangkas menjadi data pemilih dan tidak ditulis oleh pemilih.
Isian yang sama dengan aktual tersimpan tetap dianggap bersih seperti editor.
Jika masih ada isian berubah/kosong/hilang, alasan, permintaan yang belum pasti, atau penyimpanan
tidak dapat dibaca, pemilihan kiriman lain diblokir dan tersedia pemulihan
GET eksplisit /muatan?pulihkan=1 melalui editor lama (batas lama 500 tetap).
Tidak ada Simpan, pratinjau, pembersihan draf, atau mutasi stok tersirat.

Paket tampilan 613 disinkron dari sumber terisolasi dengan script resmi.
Worker tidak berubah; cache HTML bisnis tidak ditambahkan. Rollback resmi
ke deployment v612 02910b9e-5e47-4672-aeda-c5d2b7dd1300 tidak membutuhkan
perubahan skema atau data. Ini bukan bukti rehearsal image produksi exact.
Jika rollback dilakukan, pemilih kembali memakai pembaca editor lama dan
draf tetap memakai kunci/format sesi native yang sama.

Uji terarah memakai PostgreSQL loopback dan data fiktif: ukuran/halaman,
lebih 100 kelompok, pencarian literal, multi-penerima, snapshot saat commit
konkuren, default isolasi setelah request, klaim perusahaan salah, editor/API
native, draf/keluar, retry dan respons lama, HP/desktop Chromium/WebKit.
Statistik fixture kecil bukan p95/p99 atau klaim produksi/arsip besar.
GUI produksi yang telah login belum diverifikasi. G1 optimasi berat/sidebar,
TeraFlow, Portal, writer, skema dan perangkat tidak termasuk perubahan.
Enam dampak Website ID/EN dicatat terpisah, tanpa publikasi atau penugasan.
