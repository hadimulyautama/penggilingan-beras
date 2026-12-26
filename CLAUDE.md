# Pos Produksi — PT Hadi Mulya Utama

Sistem pencatatan penggilingan beras. Dipakai operator sambil berdiri di
gudang, memegang telepon dengan satu tangan, kadang kena matahari. Itu bukan
warna latar cerita — ia yang menentukan hampir semua keputusan rancangan di
sini.

> `README.md` sudah USANG: ia masih menyebut tiga bot Telegram. Bot produksi
> dibubarkan 8 September 2026; pencatatan seluruhnya lewat webapp ini. Yang
> tersisa satu bot, milik Kantor, untuk Direksi & pengawas — baca saja.

## Pengemasan beras (26 Oktober 2026)

`catat_packing` tetap empat field (`sumber`, `kemasan`, `merk`,
`jumlah_karung`) dan satu proses sumber. Ringkasan baca saja
`/api/actions/rincian-packing-beras` memakai `finished_goods.saldo_packing`,
yaitu pembacaan saldo yang diekstrak tanpa perubahan dari writer lama.
Saldo ini berbeda dari seluruh stok curah: hasil dikurangi yang sudah
dikemas/dicatat curah dan dipindahkan ke silo. Akun karung jasa mengikuti
kontak pelanggan. Saldo karung kurang tetap informasi, bukan penolakan baru.
Izin ringkasan sama dengan POST packing (termasuk Admin); jangan menyalin
pembatasan khusus Masukkan ke silo. Hasil samping mempertahankan jalur lama.
Uji domain/HTTP: `tests/pg/test_form_pengemasan_beras.py`.

## Beras kemasan ke silo: berat nyata (27 Oktober 2026)

Ukuran SKU adalah label nominal, bukan pengganti bobot tersimpan. Pembelian
998 kg yang dicatat sebagai 20 karung nominal 50 kg tetap hanya boleh
dipindahkan sebanyak 998 kg. Picker, pratinjau, writer, audit, dan cuplikan
pembatalan memakai alokasi yang sama dari `rencana_beras`: karung utuh FIFO
dengan bobot proporsional `berat_total_kg / jumlah_karung`, dibulatkan dua
desimal; sisa pembulatan tetap di batch sampai karung terakhir diambil.
Pengeluaran yang sudah sah tetap mengurangi batas saldo kg dan karung.
Payload langsung atau jalur proses lama juga tidak boleh menambah kg.

Tidak ada backfill atau koreksi transaksi historis. Jika pengeluaran lama
memiliki bobot berbeda dari rasio batch, batas saldo nyata tetap menang;
permintaan yang tidak cocok dengan karung utuh ditolak, bukan dibulatkan
atau diberi bobot tambahan. Uji: `tests/pg/test_beras_silo_berat_nyata.py`.

## Tiket produk masuk hanya diterima sekali (27 Oktober 2026)

Habisnya stok beras/broken tidak membebaskan tiket untuk penerimaan baru.
`timbang_link._SQL_PRODUK_DITERIMA` dipakai daftar tiket DAN penjaga simpan
yang mengunci tiket: stok aktif/nol, pemindahan beras, serta audit penerimaan
menjadi bukti yang sama. Audit baru bertag `produk_timbang_masuk` menyimpan
`field_name=timbangan_transaksi_id` dan ID tiket pada `old_value`; teks
`new_value` tetap kalimat penerimaan. Identitas itu tidak bergantung pada
saldo, ID baris stok, atau kode tiket yang mungkin dikoreksi kemudian.

Audit lama dibaca memakai kode tiket utuh sebelum pemisah ` · `, bukan ID
record yang dapat dipakai ulang. Koreksi/pembatalan tidak dianggap truk datang
lagi. Pencatatan ulang ditolak HTTP 409 sebelum membuat stok atau pesanan
jasa baru. Tidak ada migrasi, backfill, atau penulisan ulang transaksi lama.
Uji PostgreSQL/HTTP: `tests/pg/test_tiket_produk_sekali.py`.

## Tempat kerja

**Stok PK dan kepemilikan, 5 November 2026:** Stok → Bahan & PK secara
default menampilkan semua kepemilikan, pabrik maupun jasa. Filter eksplisit
tetap tersedia dan cakupan gudang tidak berubah. Hasil PK yang sudah dicatat
boleh dialihkan pabrik ↔ jasa walau penggilingan masih berjalan; tidak perlu
menutup penggilingan. Yang dialihkan hanya hasil bebas, bukan bahan silo atau
bagian yang sudah terpakai/dialokasikan. Tambahan hasil tetap milik pemilik
asal. Koreksi hasil, penyelesaian, dan verifikasi pertama wajib menjaga hak
yang sudah dialihkan; verifikasi ulang atas sumber berpengalihan tetap
ditahan seperti sebelumnya. Lokasi catatan lama dibaca melalui cakupan
fasilitas, tanpa menulis ulang gudangnya.

**Estimasi nota PK, keputusan pemilik 5 November 2026:** untuk PK berkarung,
sebelum timbang kedua gunakan total nota atau jumlah karung × ukuran nominal
sebagai `sumber_berat='perkiraan'`. Ini belum bobot aktual total/per karung.
Setelah bobot barang/netto tersedia, angka tersebut menggantikan estimasi;
bobot aktual per karung = bobot aktual total / jumlah karung. Nota tidak
menimpa hasil timbang. Jalur tanpa nota tetap tara/menunggu. Sinkronisasi
normal boleh melengkapi batch sementara yang telah diterima/dipindah ke silo,
tanpa membuat penerimaan atau pemindahan pengganti. Detail Barang Masuk dan
API Pos Timbang tetap bisa dibaca saat kg belum diketahui. Uji:
`test_penerimaan_pk_belum_bobot.py`, `test_pk_estimasi_nota.py`.

Repo BERSEBELAHAN di satu folder induk (`Hadi Mulya Systems/`): `produksi/`
(ini), `core/`, `tampilan/`, `kantor/`, `timbangan/`, `website/`. App Gudang 2
dan app Meja pernah ada di sini; keduanya dihapus 24 September 2026.

**Basis datanya SATU** — Postgres yang sama dipakai produksi, timbangan, dan
Kantor. Menghapus baris "milik sendiri" bisa merobohkan layanan sebelah.
Sebelum menghapus massal, periksa siapa lagi yang membaca tabelnya.

## Bahasa

Kode, komentar, nama fungsi, dan teks layar berbahasa **Indonesia**. Bukan
selera: yang membaca layarnya orang Indonesia, dan istilah yang diterjemahkan
bolak-balik akan berbeda arti di dua tempat.

Komentarnya panjang dan menjelaskan **kenapa**, bukan apa — sering menyebut
kesalahan yang pernah terjadi dan kenapa jalan lain ditolak. Itu disengaja.
Ikuti gayanya: komentar yang cuma mengulang isi baris di bawahnya lebih baik
tak ada.

## Bentuk

FastAPI · SQLAlchemy 2 async (asyncpg) · Alembic · Jinja2 dirender server ·
CSS & JS biasa, **tanpa langkah build**. Python 3.11.

- `app/web/` — layar & rute webapp. `app/web/api.py` menyajikan katalog
  AKSI per peran; kliennya `static/aksi.js` yang generik.
- `app/services/` — logika lintas gudang. `berjalan.py` menyusun isi layar
  antrean/berjalan; `stok.py` isi layar Stok.
- `app/penggilingan/gudang1/` (selepan: gabah → PK) dan `gudang2/`
  (penyosohan: PK → beras putih).
- `app/peran.py` — aturan peran. `app/web/layar.py` — VIEW.

**Perpindahan halaman instan** (`static/pindah.js`): isi `.bingkai` ditukar
dan skrip di dalamnya dijalankan ulang. Konsekuensinya: pendengar yang
dipasang pada `document` menumpuk tiap perpindahan — pakai `PINDAH.pasang`.

**CSS, JS, ikon, `base.html`, dan `_benda.html` BUKAN milik repo ini** sejak
13 September 2026 (Tahap 1 rancang ulang, temuan QA X-22): sumbernya repo
`tampilan/` (paket `hmu_tampilan`), di-vendor ke `hmu_tampilan/` di sini oleh
`tampilan/scripts/sinkron.py`. Jangan sunting folder vendored itu — ubah di
repo tampilan, naikkan `VERSI` di sana, sinkronkan. Uji
`tests/test_tampilan_paket.py` menolak salinan dan vendored yang basi.
`app/web/tampilan.py` hanya mengekspor ulang `VERSI` dari paket.

## Identitas, peran & empat view

**Identitas adalah paket bersama `hmu_identitas`** (repo `core/`, di-vendor
ke `hmu_identitas/` di sini oleh `core/scripts/sinkron.py`; Tahap 2 rancang
ulang, 13 Sep 2026). Sandi, token sesi, model akun (`Akun` = tabel
`produksi_akun`, nama tabel tak diganti), "boleh masuk?" (`masuk.akun_aktif`,
`masuk.periksa_kredensial`), satu saklar nonaktif (`masuk.nonaktifkan`), dan
pintu per aplikasi (`pintu.boleh_masuk`) ada di sana — dipakai timbangan,
Meja, Gudang 2, dan Kantor juga. Jangan sunting folder vendored; ubah di
`core/`, sinkronkan. `app/web/security.py` tinggal kunci, cookie, view.

Tangga: `operator` · `admin` · `superadmin`. `staff`/`staf` nama LAMA yang
masih sah dibaca. Pintu per aplikasi (keputusan pemilik): operator → app
operator, admin → Meja, timbangan → operator & admin, superadmin → semua;
Pos Produksi masih menerima admin sampai Meja dipakai sungguhan.
**Operator tidak terikat satu gudang** (pemilik 13 Sep, ditegaskan 5 Nov):
tidak ada gudang utama; berpindah lewat "Kerja di gudang" di Pengaturan
(`/lihat-sebagai` dengan `operator:g1|g2`, ditetapkan per permintaan di
`akun_opsional`). Aplikasi Gudang 2 mengirim `X-Meja-Lihat: operator:g2`
di tiap panggilan. `_is_g1_operator`/`_is_g2_operator` memeriksa gudang yang
SEDANG dikerjakan, bukan gudang utama.

**Jangan pernah menyebut peran harfiah** (`role == "admin"`,
`in ("admin","staff")`, `u.role = "admin"`). Pakai `hmu_identitas.peran`
(`admin_keatas`, `staf_keatas`, `operator_saja`, `PERAN_*`, `TINGKAT`,
`terlalu_tinggi`). Uji AST `tests/test_identitas_paket.py` menolak seluruh
`app/`. Peran baru di puncak sudah SEMBILAN KALI tertinggal di gerbang yang
menyebut nama — sekali di antaranya mematikan bot Kantor sepenuhnya.

Empat VIEW, ditetapkan sekali per permintaan di `akun_opsional` dan dibaca
`app/web/layar.py`: `super` · `admin` · `selepan` (operator Gudang 1) ·
`polesan` (operator Gudang 2). Layar TIDAK menghitung sendiri "ini operator
gudang mana".

Mengelola orang, akun, dan alat: **Super Admin saja**, dengan jaring pengaman
— selama tak ada satu pun Super Admin aktif, Direksi diterima, supaya pabrik
tak pernah terkunci dari dalam. Setelan KERJA (target kadar air, sebab
berhenti, sakelar mutu) tetap milik Direksi.

## Transfer barang dan pabrik (15 November 2026)

Satu halaman **Transfer** (`/transfer-bertahap`) memuat permintaan,
persetujuan, pencatatan, riwayat dan koreksi. Permintaan dibuka pada **Aktif**
(`diminta`, `disetujui`, `dikirim`); terminal `selesai`, `ditolak`, `gugur`
tersedia melalui **Selesai & ditutup** atau **Semua**. Kelompok mengikuti
status mentah, bukan stok bebas, sisa kirim atau tombol peran: alokasi lama
yang belum selesai tetap aktif meski sisa kirim nol. Jumlah kelompok memakai
seluruh payload permintaan dalam cakupan akses, sebelum pencarian/filter;
payload ini tidak dipaginasi seperti katalog sumber. Arsip PK nonbertahap
lama tetap mengikuti pembaca Riwayat. Pilihan eksplisit pada URL dipertahankan.
Riwayat tetap default semua status dan
memakai tampilan Riwayat Proses, satu baris per lot; catatan InternalTransfer
lama digabung tanpa menghitung ulang item yang sudah terhubung. **Asal satu
kolom**: pabrik dan gudang. **Tujuan satu kolom**: pabrik, gudang dan lokasi.
Nama/lintasan berasal dari PenempatanGudang → LokasiPabrik → Perusahaan.
Transfer boleh antar pabrik dalam perusahaan yang sama; pemilik tetap.

`transfer_barang` memakai stok sumber tercatat: produk berkarung (karung dan
bobot nyata), curah (kg), karung kosong (lembar), gabah/gabah kering dan
PK tumpukan bebas (lot utuh). PK hasil giling memakai PermintaanPk dan
penulis/koreksi lama, termasuk karung bekas 50 kg + curah dan silo yang
menerima PK. Permintaan lama serta riwayat timbang tetap dapat dibaca.
Permintaan/persetujuan tidak memindahkan stok. Operator gudang asal mencatat
jumlah aktual; Admin menyetujui, menutup sisa dan mengoreksi. Persetujuan
barang umum menetapkan batas; saldo aktual diperiksa lagi di bawah kunci
inventory saat simpan. Jangan menjanjikan reservasi lintas seluruh writer.

Transfer tidak membuat pembelian, hasil produksi atau alih milik baru.
Karung kosong memakai delta lokasi atas pembelian asal; karung berisi tetap
membebankan kemasan pada gudang pengemas semula. `waktu_penempatan` menjaga
FIFO gudang penerima tanpa mengganti waktu penerimaan/pengemasan asal.
Koreksi barang umum menolak bagian yang sudah dipakai/berpindah lagi sampai
catatan lanjutan diperbaiki. Koreksi PK tetap mengikuti tumpukan → silo →
bahan proses dan menyelaraskan dokumen transfer lokasi lot utuh terkait;
hasil ukur produksi tetap. Pratinjau HMAC, nonce dan satu transaksi menjaga
koreksi/retry. Migrasi0134–0135 hanya menambah struktur, tanpa backfill.
Uji: `test_transfer_barang.py`, `test_transfer_pk_multilokasi.py`.

## PK sebagai stok dan bahan proses (keputusan pemilik 18 Oktober 2026)

PK yang masih di tumpukan adalah stok: boleh dijual bila milik pabrik,
atau diambil pemiliknya bila jasa, baik di Gudang 1 maupun Gudang 2.
Setelah masuk silo, statusnya bahan proses, bukan stok yang tersedia untuk
pengeluaran langsung. Jangan melarang seluruh PK Gudang 2 berdasarkan
lokasi gudangnya; batasi berdasarkan tumpukan versus silo dan kepemilikan.
Perintah, muatan aktual, serta sisa harus tetap dibedakan. Perubahan perintah
bukan bukti barang sudah dimuat.

## PK giling sendiri: karung 50 kg dan curah (25 Oktober 2026)

**Koreksi Transfer PK generik, 13 November 2026:** `koreksi_transfer_pk`
menyediakan periksa/simpan khusus Admin dari halaman Transfer PK. Koreksi
permintaan sebelum transfer dapat mengubah jumlah, persetujuan/tujuan,
mengembalikan ke diminta, atau membatalkan; sisa yang ditutup dapat dibuka
jika stok bebas masih cukup. Koreksi fakta transfer memakai sisa tumpukan
terlebih dahulu, lalu sisa silo dan bahan proses terkait (termasuk siklus
berikutnya). Permintaan yang sudah ditutup tidak dibuka otomatis. Jika
transfer benar tetapi bahan kurang tercatat, aksi `bahan` mengubah jumlah
pemindahan dari tumpukan ke silo tanpa mengubah transfer asal. Kekurangannya
harus tersedia dalam tumpukan sumber yang sama, bukan saldo lot lain.
Hasil ukur tetap; bahan, susut, rendemen dan ProsesTerpadu mengikuti angka
efektif. Proses aktif dengan hasil berlebih belum boleh ditutup. Koreksi
yang membuat proses selesai mempunyai hasil melebihi bahan ditolak sampai
catatan bahan/hasil yang sebenarnya diperbaiki. Pratinjau tidak menulis;
HMAC, nonce, kunci stok/proses/silo, audit dan replay menjaga satu transaksi.
Migrasi 0129 mengizinkan item efektif nol untuk pembatalan tanpa menghapus
muatan asal dari peristiwa. Koreksi AM-PK dan perjalanan timbang historis
tetap lewat mekanisme asalnya. Uji: `tests/pg/test_koreksi_transfer_pk.py`.

Keputusan pemilik: "otomatis packing ukuran 50kg. sisanya jadi curah".
Penegasan pemilik 13 November 2026: memakai karung bekas 50 kg.
Rincian stok Gudang 1 menampilkan karung penuh dan sisa curah otomatis;
isian transfer mengikuti sisa persetujuan dan dapat dikurangi untuk transfer sebagian.
Transfer PK sendiri mencatat karung penuh dan sisa curah sebagai rincian dari
bobot transfer yang sama; tidak membuat stok hasil atau transaksi packing
produk jadi. `services.pk_50` menjadi satu sumber pemecahan unit. Transfer
lama tetap NULL pada dua kolom unit, tanpa backfill angka historis.

Pemindahan tumpukan G2 menerima jumlah karung 50 kg dan/atau curah untuk
PK sendiri. Kosong keduanya berarti seluruh saldo; jalur kg manual tetap
ada untuk sebagian karung. Kolom `jumlah_karung_50` sengaja terpisah dari
`jumlah_karung` milik PK luar: PK luar memakai rasio bobot partai dinamis,
sedangkan PK sendiri tetap mempunyai kg tetap. Jangan memasukkan PK sendiri
ke sinkronisasi bobot karung pembelian luar. Permintaan Gudang 2 dan pengiriman Gudang 1 kini menerima jumlah karung
50 kg dan curah, atau bobot kg hasil timbang. `pk_50.bobot_isian` mengubah
satu isian menjadi bobot kg sebelum memanggil layanan empat langkah lama.
Permintaan/persetujuan belum memindahkan stok; kirim tetap satu perpindahan.
Persetujuan dan penutupan Admin tetap kg. Payload lama `berat`, termasuk
kirim tanpa berat yang memakai persetujuan, tetap didukung. Rincian satuan
yang dihitung dari bobot diberi label setara, bukan jumlah karung historis
yang direka. Tidak ada migrasi atau perubahan rumus saldo untuk input ini.

## Masukkan ke silo: satuan mengikuti sumber (26 Oktober 2026)

Formulir web memakai identitas `intake:bentuk` (karung/curah/lama). Pembaca
`services.masukkan_silo` memakai saldo lama; ia tidak membuat ledger baru.
PK sendiri yang SUDAH memiliki metadata packing50 menawarkan karung dan
curah sebagai bagian saldo yang sama. Baris transfer lama tanpa metadata
unit tetap data lama, bukan diberi jumlah karung rekaan.

PK luar berkarung memakai rasio W/N lama. Bagian karung akibat pengeluaran
kg tetap disebut dan tidak ikut jumlah karung utuh. Setelah tak ada karung
utuh, jalur kg lama tetap tersedia. Batch tanpa N tidak dinyatakan curah:
operator boleh melengkapi surat jalan pada pemindahan pertama sesuai aturan
lama, atau memakai kg pada jalur data lama. Ukuran nominal dari nota tidak
perlu diketik ulang.

Web baru mewajibkan jumlah eksplisit. “Isi seluruh” hanya mengisi angka,
tidak menyimpan. Klien lama dengan intake numerik tetap memiliki kontrak
kosong=seluruh sisa. Sumber/bentuk diperiksa ulang setelah intake dikunci.
Muatan `isian_sumber` pada peristiwa baru mengikat kunci kiriman pada isian
asli, sehingga respons koneksi yang hilang dapat diperiksa/diulang dengan
kunci yang sama tanpa menggandakan pemindahan. Proyeksi lama tetap membaca
kg/K yang sama; kolom karung PK luar dan metadata50 PK sendiri tidak dicampur.

## Saldo pemilik dan transaksi silo (7 November 2026)

Jalur kg PK memakai `pemilik_id` yang sama sejak picker sampai writer dan
respons saldo sisa. Melengkapi N surat jalan tidak mengembalikan bagian yang
sudah dialihkan, dikeluarkan atau direservasi menjadi saldo bebas. Jika acuan
bobot berubah, hanya selisih bobot sumber yang mengikuti pemilik asal;
bagian pemilik penerima tetap sesuai hak yang telah dialihkan.

Pemindahan broken dari beberapa sumber memakai satu transaksi/savepoint.
`pindah_broken_ke_silo` dan `masukkan_broken_ke_silo` menerima `commit=False`
untuk pemanggil multisumber; pemanggil mandiri tetap commit secara bawaan.
Kunci saldo pengeluaran diambil sebelum rencana FIFO, lalu sumber/silo,
sehingga operator bersamaan tidak memakai saldo yang sama. Retur supplier
yang sudah keluar memakai `_sisa_broken_row`, sedangkan pengajuan aktif
mengurangi bagian bebas secara terpisah. Gagal satu sumber membatalkan
pemindahan, tambahan bahan proses, pembongkaran dan audit dalam permintaan
itu. Tidak ada migrasi, backfill atau penulisan ulang transaksi lama.
Uji: `test_rantai_bahan_silo.py`, `test_broken_silo_transaksi_utuh.py`, dan
`test_form_broken_silo.py` pada profil PostgreSQL loopback terisolasi.

## Peristiwa — tulang punggung baru (Tahap 3, sejak 13 September 2026)

`peristiwa` = apa yang terjadi, TAMBAH-SAJA (trigger Postgres menolak UPDATE
dan DELETE). `proyeksi_*` = turunan dari peristiwa, ditulis di transaksi yang
sama, bisa dibangun ulang dari nol: `python -m scripts.bangun_ulang_proyeksi`.
Pembatalan = peristiwa LAWAN (`membatalkan_id`), bukan penghapusan.
**Cermin bertanda, bukan dihapus** (sejak migrasi 0052): baris cermin di
`purchase_batches`, `pk_purchase_batches`, `pk_gudang2_intakes`,
`pk_tumpukan_to_silo` yang dibatalkan mendapat `dibatalkan_pada`, dan SEMUA
pembaca ORM menyaringnya otomatis lewat saringan sesi di
`app/models/cermin.py` (`internal_transfers` memakai `status`). SQL mentah
(`text(...)`) harus menyaring sendiri `dibatalkan_pada IS NULL` — beri
komentar "cermin bertanda". Jalur yang memang perlu melihat baris batal
memakai `execution_options(termasuk_dibatalkan=True)`. Constraint unik tiket
timbang kini indeks parsial `uq_<tabel>_timbangan_hidup`.

Aksi yang sudah di jalur ini: **Gabah masuk dari tiket timbang**
(`purchase.create_purchase_batch_dari_timbang`, undo `_undo_purchase`) dan
**PK luar masuk dari tiket timbang** (`gudang2.service.
create_pk_purchase_dari_timbang`, undo `_undo_pk_purchase`, proyeksi
`proyeksi_pk_luar_masuk`, migrasi 0048), dan **PK masuk Gudang 2** ke
silo/tumpukan (`gudang2.service._add_intake` — satu titik tulis untuk PK
luar DAN transfer G1; undo `_undo_pk_intake` DITOLAK bila silonya sudah
dipoles sesudah PK masuk atau tumpukannya sudah dipindah — P-K-10; proyeksi
`proyeksi_pk_masuk_g2`, migrasi 0049), dan **Pemindahan PK G1 → G2**
(`services.transfer.create_internal_transfer`: dua peristiwa satu transaksi,
`pk_dipindah_g1g2` lalu `pk_masuk_g2`; undo `_undo_transfer` membatalkan
keduanya lewat penjaga hilir; cermin `internal_transfers` TIDAK dihapus,
statusnya `dibatalkan`; proyeksi `proyeksi_transfer_pk`, migrasi 0050).
Pemasukan yang lahir dari transfer tak bisa dibatalkan sendiri — dialihkan
ke pembatalan transfernya. Kelima: **Pindah tumpukan ke silo**
(`gudang2.service._catat_pindah` dipakai `pindah_tumpukan_ke_silo` (baris
tumpukan dikunci FOR UPDATE) dan `pindah_tumpukan`; undo baru
`_undo_pindah_tumpukan` dengan penjaga silo yang sama; proyeksi
`proyeksi_pindah_tumpukan_silo`, migrasi 0051). Urutan satu transaksi: kunci tiket → nomor atomik →
`services.peristiwa.catat` (kunci kiriman idempoten) → proyeksi → CERMIN
`purchase_batches` (layar lama membacanya; saat dibatalkan ditandai, tidak dihapus) → jejak & notifikasi →
commit. Aksi lain masih jalur lama; memindahkannya satu per satu, dengan
persetujuan pemilik, dan tiap aksi wajib punya uji Postgres dua sesi
(`tests/pg/test_peristiwa.py` contohnya: r06, r13). Muatan JSON hanya lewat
`peristiwa.bersih()`.

## Satu lot giling, beberapa silo (sejak 24 September 2026)

Keputusan pemilik: menggiling dari beberapa silo sekaligus "sering", dan
"hasilnya 1 lot" — satu rendemen dan satu HPP atas seluruh bahannya.

`MillingProcess.silo_id`, `silo_storage_id`, `drying_lot_id`,
`purchase_batch_id` adalah **PENINGGALAN**: masing-masing menyebut SALAH SATU
sumber, dan tak boleh lagi menentukan perilaku apa pun. Yang berwenang
`milling_process_sources` — satu baris per sumber. Dua jawaban bersama:

  · `silo.giling_berjalan_untuk_silo(db, silo_id)` → "silo ini sedang
    digiling?" (dipakai kartu antrean, borang, dan gabah yang datang saat
    giling berjalan — ketiganya);
  · `silo.silo_ids_proses(db, proc)` → himpunan silo sebuah proses.

Keduanya punya kaki kedua lewat `silo_id` untuk proses LAMA yang lahir sebelum
tabel sumber ada. Jangan tambah tabel anak seperti `polishing_silo_usage`:
Gudang 2 memerlukannya karena punya SISA PER SILO, Gudang 1 tidak — `selesai`
mengosongkan seluruh sumbernya sekaligus.

"Satu giling berjalan per silo" dijaga `silo_storage.milling_process_id`
(migrasi 0056), direbut dengan `UPDATE … WHERE milling_process_id IS NULL` —
bukan indeks unik (syaratnya ada di baris tabel lain) dan bukan pemeriksaan di
depan (dua penekan bersamaan sama-sama lolos).

## Tempat PK di Gudang 2 = rujukan silo (sejak 24 September 2026)

`silo_a`/`silo_b` DIPENSIUNKAN sebagai kosakata. Yang disimpan kini JENIS
tempatnya — `silo` atau `ditumpuk` — dan silo MANA jadi `silo_id`:
`pk_gudang2_intakes`, `internal_transfers`, serta dua tabel proyeksinya
(migrasi 0057 menambahkan kolomnya ke dua tabel yang belum punya, dan
mengisinya dari kata lama).

Sebabnya: kosakata yang memuat nama silo tak bisa tumbuh. Silo ketiga ada di
master, tampil di borang, dan tak bisa menerima satu kilogram pun — temuan QA.

Aturannya sekarang:

  · nama silo TIDAK pernah diketik di kode. Tujuan dinormalisasi
    `gudang2.service._tujuan_and_silo` (menerima "C", "Silo C", dan bentuk lama
    `silo_a`), labelnya `label_tujuan` — keduanya membaca master;
  · stok & HPP silo disaring dengan `silo_id` SAJA. Menambah syarat atas kata
    tujuannya membuang baris silo baru DIAM-DIAM: silonya berisi, stoknya
    terbaca 0, lalu ia hilang dari borang tanpa satu pun galat;
  · kata lama tetap SAH di baris lama dan di muatan peristiwa (tambah-saja),
    dan tetap diterima saat membaca masukan — halaman di ponsel berumur
    panjang. Yang berhenti cuma MENULISNYA.

## Jasa (toll milling) — satu-satunya batasannya KEPEMILIKAN (sejak 1 Okt 2026)

Barang pelanggan yang digiling di sini **tidak dibeli**. `jasa.id` menjawab
"milik siapa", dan **`jasa_id` NULL = milik pabrik** — seluruh perilaku sebelum
migrasi 0064 tak bergeser satu baris pun, tanpa backfill.

`purchase_batches.supplier_id` kini BOLEH NULL, dengan
`CHECK ck_purchase_batches_beli_atau_jasa`: tepat satu dari `supplier_id` /
`jasa_id` terisi — dibeli, ATAU dititipkan. ⚠ Jangan pernah mengakalinya dengan
memasukkan pelanggan ke `suppliers`: pemasok palsu ikut ke skor pemasok, laporan
pembelian, dan HPP.

**SEBELAS tabel** membawa `jasa_id` — enam dari migrasi 0064 (`purchase_batches`
· `drying_lots` · `silo_storage` · `milling_process` · `internal_transfers` ·
`pk_gudang2_intakes`) dan lima dari **0065** (`pk_purchase_batches` ·
`polishing_process` · `finished_goods_stock` · `byproduct_stock` ·
`outgoing_records`). Dengan 0065, jasa hidup untuk **KETIGA komoditasnya** —
gabah basah, gabah kering, beras PK — keputusan pemilik nomor 1.

`pk_tumpukan_to_silo` SENGAJA tidak ikut: pemindahan tumpukan→silo tak
memperkenalkan pemilik baru, dan pemiliknya sudah ada di intake asalnya
(`jasa.pemilik_silo_g2`). Kolom kedua yang berarti hal sama adalah kolom yang
suatu hari berselisih dengan yang pertama.

**Gabah basah JASA wajib ke pengering** (`tumpukan.tujuan_sah`,
`masuk_tumpukan` menolak): basah yang menumpuk akan rusak, dan rusaknya jadi
perselisihan dengan yang menitipkannya. Gabah basah PABRIK tetap boleh
menumpuk — yang dibatasi hanya barang orang lain.

⚠⚠ **BEKATUL: SATU KOLOM MEMIKUL DUA ARTI, DAN KEDUANYA HARUS HIDUP.**
Keputusan pemilik 12: bekatul BERALIH milik ke pabrik, tetapi pemilik barang
tetap berhak tahu hasil bekatul dari tiap prosesnya.

    MILIK = pabrik         → `byproduct_stock.jasa_id` NULL, dan itu BENAR
    ASAL  = JAS-2610-012   → `source_id` → `polishing_process.jasa_id`

Keputusannya ditaruh SEKALI di hulu (`jasa.pemilik_hasil()`), dan itu yang
membuat saringan `WHERE jasa_id IS NULL` di hilir tak butuh satu pun cabang
khusus: bekatul jasa memang HARUS muncul di perintah penjualan biasa. ⚠ Naluri
pertama saat menulis saringan adalah "sembunyikan segala yang berbau jasa" —
bekatul justru pengecualiannya, dan ia lolos sendiri.

⚠ `packaging.py` juga SENGAJA tak disaring: karung jasa memang dari stok
kemasan PABRIK (keputusan pemilik), jadi karungnya sungguh terpakai.

`app/services/jasa.py` memegang aturannya:

  · `pastikan_satu_jasa()` — bukan larangan mencampur, **larangan mencampur
    PEMILIK**. Keputusan pemilik: *"yang tidak memungkinkan adalah menggabungkan
    barang jika kepemilikan berbeda. itu saja batasannya."* Barang sepemilik
    boleh satu silo, dua silo, digiling bersama — sebebas barang pabrik. Dan
    pencabutan larangan campur untuk gabah PABRIK (migrasi 0031) TETAP berlaku;
    jangan dipasang ulang "sekalian".
  · pembandingnya **`jasa_id`, bukan `pelanggan_id`**: dua pesanan satu
    pelanggan tetap terpisah, bobot kembalinya berbeda. ⚠ KARUNG
    (`packaging_purchases`/`packaging_losses`, sejak migrasi 0075)
    PENGECUALIANNYA — bukan kelalaian, melainkan keputusan pemilik 7
    Oktober 2026: karung bukan barang yang "dikembalikan" per pesanan,
    jadi pemiliknya `pelanggan_id` langsung, tanpa `Jasa` sama sekali.
    Lihat catatan panjang di `packaging.pindah_kepemilikan_karung`.
  · DITOLAK, bukan diperingatkan — dan **berkunci basis data** (`kunci_silo`,
    `kunci_dryer`): dua operator bisa menuang ke silo yang sama pada detik yang
    sama.

**Setiap pembaca stok PABRIK menyaring `jasa_id IS NULL`.** Tanpa itu Stok
menghitung barang pelanggan sebagai persediaan pabrik, lalu pabrik menjualnya —
dan itu tak melempar satu pun galat. Yang sudah disaring: `stok_pk_g1`,
`dashboard._stok_pk`, `tumpukan.jumlah_kg`, `beranda.angka_gudang`,
`gudang2.hitung_stok_silo`/`hitung_stok_tumpukan`, seluruh laporan pembelian
(`report.py`, `analytics.py`), dan daftar barang yang bisa keluar
(`aksi_inventory`) berikut penjaganya di `barang_keluar.tersedia`.

⚠⚠ **TETAPI MENYARING BUKAN MENYEMBUNYIKAN — ATURANNYA PUNYA DUA SISI.**
Laporan pemilik 2 Oktober 2026: *"pk yang selesai digiling tidak terlihat di
stock oleh admin dan operator gudang 2."* Bukan masalah izin: `/stok`
mendaftarnya, dan rantai permintaan→setujui→kirim menerimanya utuh. Yang rusak
ANGKA KEPALANYA — Beranda, baris gudang, dan papan Direksi menyebut "PK 0 kg"
sementara tujuh ton barang pelanggan berdiri di lantai, karena ketiganya
disaring jadi milik-pabrik **tanpa menyebut titipannya di sebelahnya**. Operator
lalu menyimpulkan tak ada apa-apa untuk dipindahkan.

    jangan pernah MENGHITUNG barang pelanggan sebagai milik pabrik
    jangan pernah MENGHILANGKANNYA dari layar

Saringan tanpa penyebutan sama berbahayanya dengan penjumlahan: yang pertama
membuat pabrik menjual barang orang lain, yang kedua membuat pabrik
membiarkannya menunggu di lantai sambil mengira gudangnya kosong. Pola
penyebutannya SATU: angka pabrik apa adanya, titipannya di sebelahnya dengan
kata **"titipan"** — `angka_gudang` → `g1/g2.jasa_pk`, `_stok_pk` →
`jasa_total`/`jasa_proses` (berikut kode `JAS-` supaya bisa ditindaklanjuti),
`gabah_hari_ini` → `jasa_kg`/`jasa_batch`.

Dan kartunya **menggambar** pemiliknya: `LotPk.pemilik` & `TempatPk.pemilik`
sempat dihitung lalu tak pernah disebut templatnya, jadi silo penuh barang
pelanggan tampak persis seperti silo pabrik. Markup-nya di
`hmu_tampilan/templates/stok.html` (repo `tampilan`) — penjaganya MERENDER
layarnya lewat HTTP, sebab penjaga versi hitung-teks lulus saat markup-nya
dimatikan dengan `{% if false %}`.

⚠ `hitung_stok_silo` menerima **tiga** nilai `pemilik` ("semua"/"pabrik"/
"jasa"), dan saringannya wajib menempel pada KETIGA bagian hitungannya: masuk
langsung, masuk lewat tumpukan, dan **`terpakai` penyosohan**. Yang ketiga
sempat tak disaring sama sekali — satu sosoh barang pelanggan lalu mengurangi
stok PABRIK silo itu sampai −1.000 kg, tanpa satu pun galat. Bentuk yang
menjaganya: `pabrik + jasa == semua` **sesudah ada sosoh berjalan** — tanpa
sosohnya invarian itu lulus dengan sendirinya.

⚠ Picker `/actions/pk-g1-tersedia` (permintaan Gudang 2) adalah **kebalikan**
dari dua picker PENJUALAN (`barang-bisa-keluar`, `pk-siap-keluar`): ia
MENAWARKAN lot jasa, sebab menyosoh barang pelanggan adalah pekerjaan yang
dipesan — yang dilarang menjualnya, bukan memindahkannya. Labelnya menyebut
`TITIPAN <pemilik>`.

Pesanan lahir di **app produksi** saat operator menerima tiketnya
(`purchase.pesanan_jasa_dari_tiket`), bukan di Pos Timbang: tiket bisa
dibatalkan, dan tiket batal yang sudah melahirkan pesanan meninggalkan pesanan
yatim. `timbangan_transaksi.jasa_id` adalah penunjuk ke pesanan BERJALAN —
itulah yang membuat dua truk jadi satu pesanan.

**Sisa & "SELESAI"** — `jasa.sisa_jasa()` adalah SATU sumber, dipakai kartu
maupun pemeriksaan penutupan. ⚠ Ia mengembalikan RINCIAN PER FASE dan tak pernah
satu angka: gabah yang sudah jadi PK tak lagi ada sebagai gabah, jadi
menjumlahkannya menghitung beras yang sama dua-tiga kali — dan angka itu dipakai
memutuskan berapa yang diserahkan. Aturannya satu kalimat:

    SELESAI = pernah ada barang masuk DAN tak ada lagi barang ber-`jasa_id` ini.

Syarat pertama bukan hiasan: pesanan yang baru lahir juga bersisa NOL, dan tanpa
`pernah_ada_barang()` ia terbaca selesai pada detik ia dibuat.

**Pengambilan** menumpang rantai barang keluar apa adanya (perintah · muat ·
verifikasi, satu truk satu perintah) — "boleh ambil bertahap" karena itu tak
butuh perubahan apa pun di sana. Yang ditambahkan: daftar barang yang
tersaring pemilik, dan `hitung_stok_finished_goods(..., jasa_id=)` — satu
rumus, dua pertanyaan, bawaannya PABRIK.

⚠⚠ **SATU TRUK BOLEH MENGGABUNG BEBERAPA PESANAN SATU PELANGGAN** (migrasi
0080, koreksi lapangan 12 Oktober 2026: *"pak pras punya pk di gudang 1 dan
gudang 2... sekali kiriman saya mau kirim semuanya"* — dua pesanan yang tak
pernah bertemu fisik jadi tak tergabung otomatis lewat `pastikan_satu_
pemilik`). Kepemilikan pindah ke `outgoing_items.jasa_id` (PER BARIS) —
`outgoing_records.jasa_id` sejak itu NULL kalau transaksinya menggabung lebih
dari satu pesanan, satu nilai tak lagi cukup. `pelanggan_id` TETAP satu nilai
selalu (pagar yang tetap keras: barang dua PELANGGAN tak boleh naik satu
truk, cuma pemisahnya kini pelanggan — bukan lagi nomor pesanan).
`jasa.sisa_jasa()` membaca kolom baris ini, bukan lagi kolom perintah.
Medan "Pesanan" di borang "Pengambilan barang jasa" DIHAPUS — picker
"Pelanggan" (`/actions/pelanggan-ada-barang-jasa`) langsung diikuti picker
"Barang yang diambil" (`/actions/barang-jasa?induk=<pelanggan>`), yang
menggabung SELURUH pesanan berjalan pelanggan itu; tiap nilainya membawa
akhiran `@<jasa_id>` asalnya sendiri, dibongkar `aksi_inventory._satu_baris`.

⚠ `barang_keluar.baris_dari_item()` wajib dipakai untuk menyusun ulang baris
perintah — SELALU membaca `jasa_id` dari `OutgoingItem` sumbernya sendiri
(sejak migrasi 0080; dulu dari `jasa_id` PERINTAHNYA, parameter eksternal
yang sudah dicabut dari tanda tangannya), dan tiga tempat pernah
melewatkannya — `tersedia()` lalu membaca stok pabrik untuk barang
pelanggan dan menolak pengambilan yang sah.

**Layar Jasa** (`/jasa`, pintu ke-14, ikon `◇` — Geometric Shapes, bukan emoji)
tempat MENAMPILKAN: pesanan lahir di Pos Timbang, jadi tak ada tombol "buat
pesanan". Ia ada justru karena saringan stok membuang barang pelanggan dari
setiap layar stok — tanpa halaman ini barang orang lain memakan silo tanpa
terbaca di mana pun. **Nota** `jasa.nota_jasa()`: bobot & milik saja, bekatul di
LUAR "Total kembali" dan per proses sosoh, selisihnya SATU baris yang mengaku
tidak diukur terpisah.

Uji ketaatannya `tests/pg/test_jasa_ketaatan.py` (29 uji, 8 bagian).

⚠⚠ **"JASA?" DITENTUKAN `timbangan_transaksi.jasa` (migrasi 0066/0041 di repo
`timbangan`), BUKAN `pelanggan_id IS NOT NULL`.** Cacat lapangan 2 Oktober
2026 — pemilik melihat langsung di layar Stok: lot PK titipan pelanggan
tercatat sebagai pembelian pabrik, pemasok PALSU ("MARNOOO") ikut lahir.

Akarnya: borang jasa Pos Timbang SENGAJA punya pintu ketik-bebas untuk
pelanggan baru yang belum sampai ke cermin Kledo (`_wajib_pihak`: "boleh dari
daftar ATAU diketik bebas"). Saat nama diketik bebas, `pelanggan_id` yang
terkirim TETAP KOSONG — `_pasang_pihak(trx, arah, pihak_id=None, jasa=True)`
mengosongkan KEDUA kolom FK, sebab `pihak_id`-nya memang belum ada id sampai
`purchase.find_or_create_pelanggan` membuatnya DI PRODUKSI. Baris tiket
"jasa-pelanggan-baru" jadi IDENTIK bentuknya dengan "pembelian-pemasok-baru":
tak ada apa pun yang membedakan keduanya tanpa penanda tersendiri.

`adalah_jasa()` kini membaca `t.jasa` sebagai PENENTU UTAMA, dengan
`pelanggan_id`/`jasa_id` sebagai kaki kedua (untuk tiket LAMA dari sebelum
kolomnya ada — migrasinya membackfill dari situ). `nama_pihak()` punya cacat
KEMBAR yang terpisah: ia memeriksa `nama_pelanggan`/`pelanggan_id` sendiri,
jadi kartu antrean untuk pelanggan-baru-ketik-bebas menampilkan nama telanjang
TANPA tanda "JASA" walau `adalah_jasa()` sudah benar — keduanya dibetulkan
dan diuji terpisah, sebab satu bisa benar tanpa yang lain.

⚠ KOLOM `jasa` MILIK RANTAI REPO `timbangan` (migrasi 0041 di sana), dan 0066
di repo ini cuma menambahkannya IDEMPOTEN — pola yang sama persis dengan
`pelanggan_id` di 0064. Downgrade 0066 TIDAK menjatuhkannya: menjatuhkan dari
sini akan merobohkan Pos Timbang di repo sebelah.

Satu pelajaran metodologis: `tests/timbangan/test_jasa_masuk.py` SUDAH punya
`test_pemilik_boleh_diketik_bebas` sebelum cacat ini ditemukan, dan ia sudah
membuktikan `(supplier_id, pelanggan_id) == (None, None)` sebagai perilaku
yang BENAR — tetapi tak pernah memeriksa apakah jejak itu masih bisa dibaca
BENAR oleh pembaca lain (produksi, basis data yang sama). Menguji bahwa
sebuah pintu bekerja tidak sama dengan menguji bahwa akibatnya di seberang
pintu itu benar.


## Sub-menu Antrian tunggu — grup, dan jaring yang menangkap sisanya

Keputusan pemilik 2 Oktober 2026: *"antrian tunggu bisa banyak sekali"* →
*"bisa tidak antrian tunggu jika di klik muncul dropdown sub menu?"* → *"sub
menu pertama bahan baku, kedua tunggu packing. tunggu dipindah."*

Pintu "Antrian tunggu" di laci berubah jadi `<details>` saat ada **≥2 grup
berisi**: kliknya membuka sub-menu, bukan menuju halamannya. Sub-menu hanya
menampilkan kategori yang berisi pekerjaan; **"Lainnya"** adalah pelengkap
yang menampung kartu yang tidak masuk kategori lain. Pilihan "Semua" tidak
ditampilkan karena mengulang daftar lengkap, yang tetap tersedia lewat akses
cepat Beranda dan pil di halaman. Dengan satu grup, pintunya kembali jadi
tautan biasa: dropdown tanpa pilihan merampas satu ketukan. Syaratnya SAMA
dengan syarat pil di halaman, supaya laci berdropdown tak pernah berdiri di
atas halaman tanpa pil.

Di dalam halaman, grupnya jadi pil `?grup=` (alamat, bukan jangkar: yang
dibutuhkan MENGURANGI apa yang terlihat, bukan menggulir). `?grup=` ngawur →
tampilkan semuanya, bukan 422. Grup yang kosong berkata **"Grup ini kosong"**
berikut jalan keluarnya — BUKAN "Tidak ada yang menunggu Anda", kalimat yang
menyuruh orang pulang padahal tiga grup lain berisi.

⚠ **`grup_baris()` berkunci pada `aksi`, BUKAN `kelompok`.** `kelompok` sudah
dipakai untuk tiga blok DI DALAM halaman, dan ia RANCU untuk ini:
`kelompok="tumpukan"` berarti "gabah menunggu giliran giling" di Gudang 1
(bahan baku) dan "PK menunggu dipindah ke silo" di Gudang 2 (tunggu dipindah).
Satu nilai, dua grup. `aksi` tidak rancu — ia memang menyebut apa yang
DITUNGGU. Kartu DIAM (tanpa `aksi`) jatuh ke `kelompok` sebagai kaki kedua.

⚠ **GRUP TERAKHIR ("Lainnya") KOMPLEMEN, bukan daftar.** Apa pun yang tak
terpetakan jatuh ke sana — termasuk jenis kartu yang lahir besok. Perintah
muat dan silo menunggu penyosohan sudah punya grup sendiri sejak 18 Oktober
2026. Daftar yang harus lengkap adalah daftar yang suatu hari tidak, dan
kartu yang tak masuk grup mana pun akan HILANG dari layar yang menagihnya.
Invarian yang menjaganya:
**Σ grup == panjang antrean** (`tests/test_grup_antrean.py`).

⚠ Nama `aksi` yang salah tulis jatuh DIAM-DIAM ke "Lainnya" — tiga sempat
salah tulis saat petanya ditulis. Dijaga dengan membandingkan peta terhadap
`aksi=` yang sungguh ada di `berjalan.py`.

`SUBMENU` disusun `Berjalan.submenu()` dan ikut `lencana()` — satu benda untuk
seluruh laci, sebab laci yang berbeda antar-layar dibaca sebagai "pekerjaannya
sudah habis". Di `base.html` ia DIGERAKKAN DATA (`SUBMENU.get(kunci)`), bukan
`if kunci == 'aksi'`: berkas itu milik bersama beberapa aplikasi.

Keputusan pemilik 18 Oktober 2026: **Packing pabrik dan jasa digabung menjadi
satu submenu "Packing"** (`packing`). Pemilik titipan tetap disebut di kartu
(`· TITIPAN <nama>`); `jasa_id` dan aturan kepemilikan tidak berubah. Tautan
lama `?grup=packing_jasa` dibaca sebagai `packing`, supaya bookmark lama tetap
membuka pekerjaan packing.

**Muat Barang Keluar** (`muat`) menampung perintah pemuatan, baik barang pabrik
maupun jasa. **Tunggu Penyosohan** (`penyosohan`) menampung silo Gudang 2 yang
menunggu, termasuk silo siap mulai dan sisa isian yang sudah ditutup selagi
mesin masih memakai silo lain. Kartu silo mendapat `kelompok="penyosohan"`
karena saat mesin sibuk ia tidak punya `aksi`; grupnya tidak boleh berubah
ketika tombol mulai hilang. Silo yang masih dipakai proses tetap hanya di
Sedang berjalan. Lencana dan filter mengikuti `grup_baris()` yang sama.

Uji: `tests/test_grup_antrean.py`, `tests/pg/test_grup_packing_jasa.py`,
`tests/pg/test_gudang2_operator_pg.py`, `tests/pg/test_barang_keluar.py`.

## Detail proses aktif (18 Oktober 2026)

Setiap proses di `/berjalan` menuju `/proses-aktif/{jenis}/{kode}`:
`pengeringan`, `pendinginan`, `giling`, atau `sosoh`. Keempatnya memakai
`proses_aktif_detail.html`, `static/proses_aktif.css`, dan penyusun rincian
`services/proses_aktif.py`. Tabel memakai standar riwayat, dengan daftar
ringkas mengikuti lebar layar ponsel. Tautan lama `/proses-sosoh/{kode}`
tetap diterima melalui penyusun yang sama.

Tindakan berasal dari kartu proses yang sudah ada, termasuk gerbang QC.
Operator hanya dapat membuka gudang kerjanya; admin ke atas kedua gudang.
Proses dijeda tetap aktif dan menampilkan sebab serta durasinya. Riwayat
hasil, pengukuran, QC, dan jeda dipaginasi 20 catatan per bagian; total hasil
dan rata-rata enam komponen QC tetap membaca seluruh catatan, bukan halaman
yang sedang dibuka. Giling memakai hasil kumulatif terbaru, sosoh menjumlah
setiap entri. Tidak ada perhitungan susut pengeringan tanpa berat kering.

Detail sosoh membaca seluruh asal PK (`batas_baris=None`), sementara kartu
ringkas tetap dibatasi `BATAS_ASAL`. Untuk silo yang sudah dilepas, asalnya
dibatasi waktu pelepasan agar pengisian baru tidak masuk rincian proses lama.
Proses yang selesai menuju riwayat; pengeringan yang menjadi pendinginan
menuju fase baru. Penyegaran `X-Pindah` memakai halaman peralihan karena
`PINDAH` mengabaikan respons fetch yang dialihkan; kunjungan biasa tetap 303.

Uji: `tests/pg/test_proses_aktif_detail.py`, `test_saring_gudang_berjalan.py`,
dan `test_isian_silo_berjalan.py`. Tidak ada perubahan skema atau data lama.

## Sub-menu "Menunggu keputusan" — PER KATEGORI (sejak 2 Okt 2026)

Permintaan pemilik: *"lakukan yang sama ke menunggu keputusan"* — diperjelas
*"maksud saya buat sub menu juga sesuai kategori."* Mekanisme lacinya sama
persis dengan Antrian tunggu — `<summary>` tanpa navigasi, ≥2 kategori
berisi untuk menawarkan dropdown, pil `?kategori=` di dalam halaman, kalimat
"Kategori ini kosong" yang dibedakan dari "Tak ada yang menunggu keputusan".

⚠ **"Kategori" di sini PER JENIS, bukan golongan kasar.** Percobaan pertama
mengelompokkan lewat `services/keputusan.GOLONGAN` ("permintaan" menggabung
DUA jenis: `acc_permintaan_pk` dan `tutup_permintaan_pk`) — dan itu bukan
yang diminta. `GRUP_KEPUTUSAN`/`grup_keputusan()` sekarang **diturunkan dari
`keputusan.blok(mutu=False)`**, sumber yang SAMA yang menggambar blok
halaman `/keputusan` sendiri (`JENIS_KEPUTUSAN`) — jadi kategori sub-menu
dan blok halaman menunjuk hal yang persis sama, satu per satu, dengan nama
yang sama (tak ditulis ulang tangan; peta `_GRUP_AKSI` di Antrian tunggu
sempat salah ketik TIGA nama aksi sebelum ketahuan).

⚠⚠ **KATEGORI MUTU TAK PERNAH MASUK `GRUP_KEPUTUSAN`.** Mutu punya
layarnya sendiri (`/mutu`, keputusan pemilik 24 September 2026); kategori
mutu di sub-menu ini akan menjanjikan pekerjaan yang tak pernah digambar
di halaman ini. `jumlah_grup_keputusan()` melompati baris mutu secara
eksplisit sebelum menghitung — `self.meja` membawa KEDUANYA bercampur,
pemisahannya baru terjadi saat render `/keputusan` vs `/mutu`.

Alamatnya `?kategori=`, bukan `?grup=` (nama mengikuti kata pemilik) dan
bukan `?golongan=` (percobaan pertama yang dicabut). Jaring "Keputusan lain"
di `keputusan.html` tetap bekerja sama seperti sebelumnya saat kategori
dipilih "lain" atau tak dipilih; memilih kategori lain mengosongkannya
dengan sendirinya (item yang dikenal selalu ADA di `AKSI_DIKENAL`).

Uji: `tests/test_grup_keputusan.py` (13 — grouping dibandingkan LANGSUNG
terhadap `K.blok(mutu=False)`, render pil, render laci) dan
`tests/pg/test_grup_keputusan_http.py` (3 — jalur HTTP sungguhan lewat
fixture `permintaan_pk` naik sampai `kirim()`, membuktikan `?kategori=` dan
laci terhubung ke agregasi `svc.untuk()` yang sesungguhnya, dan membuktikan
"Permintaan lot PK dari Gudang 2" vs "Kiriman PK menunggu ditutup" memang
dua kategori terpisah begitu satu permintaan berjalan sampai tahap kirim).

⚠ Pelajaran selector uji: `'<a class="pil'` longgar — kartu SUNGGUHAN
("Setujui/Tolak permintaan") merender `class="pilihan__satu"` sebagai
`<a>`, diawali huruf sama. Penanda yang aman untuk `keputusan.html`:
`'<div class="saring">'` (halaman ini tak punya fitur lain berkelas itu —
beda dari `aksi.html`, yang memakainya untuk kotak cari).

⚠⚠ **`verifikasi_keluar` TERDAFTAR di `K.JENIS` sejak 2 Oktober 2026** —
sebelumnya TIDAK, dan itu laporan lapangan kedua: pemilik melihat dua blok
("1. Verifikasi Muatan", "2. Pemindahan PK") tetapi sub-menunya tak muncul.
Akarnya: muatan barang keluar yang menunggu diverifikasi Admin (lahir
`_kartu_barang_keluar`, fitur Barang Keluar 28 September 2026) tak pernah
didaftarkan ke taksonomi `services.keputusan.JENIS` — persis pola yang
dokumen modul itu sendiri peringatkan di kepalanya untuk TIGA jenis pertama
("ada di data tetapi tak digambar di layar mana pun"). Kartunya jatuh ke
jaring "Keputusan lain" DAN ke keranjang "lain" sub-menu — dan kalau item
lain yang menunggu KEBETULAN juga tak dikenal, dua jenis pekerjaan berbeda
bercampur jadi SATU kategori, sehingga syarat ≥2 tak pernah terpenuhi walau
layarnya sudah menampilkan dua blok terpisah. Golongannya "output".

Ikut terungkap: `tests/test_keputusan_lengkap.py` — yang DIRANCANG khusus
menjaga celah persis ini — PUNYA TITIK BUTA yang sama. Pemindaiannya dulu
hanya mencari teks harfiah `b.meja.append(` di seluruh modul; kartu
`verifikasi_keluar` lahir di fungsi pembantu (`_kartu_barang_keluar`) lewat
variabel LOKAL (`keluar.append(Baris(...))`, bukan `b.meja.append(...)`),
baru digabung ke `b.meja` di titik panggilnya (`b.meja += await
_kartu_barang_keluar(..., untuk_admin=True)`). Pola yang memindai teks
persis berhenti bekerja tepat pada bentuk yang sedikit berbeda. Diperbaiki:
`_aksi_yang_dikirim_ke_meja()` kini MENGIKUTI setiap `b.meja += await
<fungsi>(`, membaca sumber fungsi itu sendiri lewat `inspect`, dan memindai
accumulator APA PUN namanya — dengan satu penyempitan penting: fungsi yang
melayani DUA TUJUAN lewat satu bendera (`untuk_admin`) hanya dipindai pada
CABANG yang sesuai (lewat indentasi), supaya aksi milik cabang lain
(`muat_semua`, yang berakhir di `b.menunggu`) tak ikut tertagih salah arah.

Uji mutasi: `verifikasi_keluar` dicabut sementara dari `K.JENIS` — penjaga
yang diperbaiki menangkapnya dengan pesan galat yang sama persis seperti
seharusnya muncul sejak 28 September. Reproduksi lapangan langsung:
`test_verifikasi_muatan_dan_permintaan_pk_dua_kategori_terpisah` di
`tests/pg/test_grup_keputusan_http.py` — barang keluar sungguhan (packing →
perintah → muat) berdampingan dengan permintaan PK sungguhan, lewat HTTP.

## ⚠ Kelas CSS karangan: tidak melempar galat, cuma tak menggambar

Dalam dua hari ENAM kelas karangan lolos ke layar Jasa — `pil--aktif`
(`pil--on`), `btn--halus` (`btn--kecil`), `kartu__judul`, `lencana--netral`
(`.lencana` tanpa pengubah memang yang netral), `redup` (`bantu`), `blok`.
Tak satu pun melempar apa pun. Dan satu tombol MATI: "Tutup pesanan" memakai
`data-post` tanpa `data-kirim`, sementara `aksi.js` mengikat
`closest("[data-kirim]")` — ia diam total saat ditekan, tanpa galat, tanpa
kabar.

Dijaga `tests/test_grup_antrean.py`: setiap `class="…"` murni di
`app/web/templates/` wajib ada di `app.css`, dan setiap `<button data-post>`
wajib ber-`data-kirim`. Keduanya membuang komentar Jinja dulu — komentar repo
ini sering mengutip markup yang salah berikut sebabnya, dan penjaga yang
memerah karena kutipan akan dilonggarkan orang yang tergesa.

**Sebelum memakai nama kelas, cari dulu di `hmu_tampilan/static/app.css`.**

## Riwayat sosoh — neraca bobot, 100% tanpa sisa (sejak 2 Oktober 2026)

Pintu ke-15 (`/riwayat-sosoh`, ikon `◭`). Keputusan pemilik: kartu tiap
penyosohan **yang selesai**, dan *"terkhusus berapa persen yang jadi beras,
berapa persen broken, berapa persen menir, berapa persen bekatul, lalu berapa
persen susut debu/bobot."*

    bahan  = PK TERPAKAI seluruh silo (awal + ditambah − sisa)
    keluar = beras + SELURUH hasil samping
    susut  = bahan − keluar
    persen = bagian / bahan × 100

Contoh pemilik sendiri: bahan 10.000 kg, keluar 9.900 kg → susut 1%.

⚠ **Penyebutnya `berat_terpakai_kg`, bukan `berat_awal_kg`** — "termasuk
campurannya". Silo yang dipoles boleh diisi lagi (keputusan 12 Sep 2026), dan
PK yang masuk di tengah proses ikut jadi bahan baku. Memakai berat awal membuat
susut terbaca jauh lebih besar daripada sebenarnya, dan susut dipakai menilai
mesin dan orang.

⚠ **SELURUH persen berpenyebut SAMA, dan itu yang membuat jumlahnya tepat
100%.** Baris "Jumlah" di kaki kartu bukan hiasan: satu entri hasil yang salah
ketik langsung menggeser susutnya, dan di sanalah ia terbaca tanpa seseorang
perlu mencurigainya lebih dulu. `reject` tak pemilik sebut tetapi tetap
DIJUMLAH — membuangnya memindahkan beratnya ke susut, dan susut adalah angka
yang dipakai menuduh mesin bocor. Jenis samping baru pun ikut terjumlah
sendiri: daftar sisanya dibaca dari `BYPRODUCTS`, tak ditulis tangan.

Rumusnya **murni** di `polishing.neraca_sosoh(pk_terpakai, outputs)` — tanpa
basis data, supaya kasus tepinya bisa diuji atas angka telanjang
(`tests/test_neraca_sosoh.py`). Dan `rendemen()` dipisah jadi rumus murni juga;
`rendemen_proses()` serta `KartuSosoh.rendemen` dua-duanya memanggilnya. Dua
jalan yang kebetulan sepakat akan berselisih begitu salah satunya disentuh —
dan yang berselisih di sini angka yang menilai pekerjaan orang.

Dua keadaan yang **dilaporkan, bukan disembunyikan**:

  · **susut negatif** (hasil melebihi bahan) = mustahil secara fisik, jadi
    selalu salah catat. TIDAK dipangkas jadi 0%: yang dipangkas tak pernah
    terbaca, dan yang tak terbaca tak pernah dibetulkan. Batang neracanya pun
    tak digambar;
  · **bahan nol** → persennya `None`, bukan 0%. Nol persen adalah pernyataan
    bahwa tak ada yang jadi; yang benar "tak bisa dihitung".

⚠ **Tak ada ambang "susut terlalu besar".** Pemilik belum menetapkannya, dan
pagar yang ditebak sendiri menuduh mesin yang sehat — aturan yang sama dengan
batas ton di layar Jasa.

**HANYA yang selesai.** `status="selesai"` dijamin seluruh silonya sudah
ditandai (`selesai_penyosohan`), jadi penyebutnya pasti. Proses berjalan punya
pintunya di `/berjalan`, dan persen dari hasil yang masih bertambah akan dibaca
sebagai hasil akhir.

**Pintunya Super Admin, Admin, operator Gudang 2** (keputusan pemilik) —
ditulis sebagai `(SUPER, ADMIN, POLESAN)` di `nav.TAB`, bukan `None` +
`PINTU_MATI`: daftar yang BOLEH tak perlu disunting tiap kali view baru lahir.
⚠ Rutenya menjaga sendiri lewat `_is_g2_operator`; menyembunyikan pintu bukan
penjagaan.

ENAM kueri, berapa pun banyak kartunya (tujuh bila ada kartu jasa). Dijaga
sebagai PERBANDINGAN satu-kartu vs enam-kartu, bukan langit-langit: N+1 yang
kebetulan kecil tetap lolos dari langit-langit. Halamannya memakai KURSOR
(`?sebelum=<id>`), bukan nomor halaman — riwayat bertambah di ujung yang sama
dengan arah bacanya.

## Bobot bahan: nota vs timbangan (sejak 25 September 2026)

    real = berat BARANG menurut Pos Timbang (netto − tara karung)
    kurang = nota − real
    kurang <= toleransi  → NOTA   ·  toleransi = 0,2% nota untuk GABAH BASAH
    kurang >  toleransi  → REAL   ·              0      untuk selainnya

Sebelumnya nota menang begitu ada, sejauh apa pun timbangan di bawahnya.
Arah kesalahannya selalu sama: gabah tercatat LEBIH BANYAK daripada yang turun
dari truk — stok menggelembung, dan rendemen lot itu terbaca lebih rendah
daripada yang sebenarnya.

Toleransinya PERSEN, bukan kilogram tetap: susut perjalanan tumbuh bersama
muatan (0,2% = tepat 20 kg pada 10 ton, angka yang pemilik sebut). Angkanya di
`setelan_pabrik` → `setelan.toleransi_nota_persen`; JENIS mana yang mendapatnya
di kode → `timbang_link.JENIS_BERTOLERANSI`. Yang tak disebut mendapat 0.

SATU aturan, DUA bentuk yang wajib sepakat — `timbang_link.bobot_efektif`
(Python, dipakai layar) dan `SQL_BERAT_TIKET` + `SQL_SUMBER_BERAT` (dipakai
poller & rekonsiliasi, keduanya butuh bind `:tol_persen`).
`tests/pg/test_bobot_nota.py` mengadu keduanya atas 15 kasus — jangan menyalin
rumusnya ke kueri ketiga.

`sumber_berat` dihitung dari ATURAN, bukan dari "ada nota": sesudah hari ini
ada nota tak lagi berarti nota yang dipakai. Saat nota kalah, kartunya
menyebut sebabnya ("nota 10.000 kg, kurang 300 kg > batas 20 kg") — itu angka
yang dipakai orang menelepon pemasoknya.

Data lama TIDAK dihitung ulang: aturan ini untuk pencatatan baru.

## Silo broken — satu wadah, dua arah, satu pemilik (sejak 6 Oktober 2026)

Keputusan pemilik: broken (PK yang sudah disosoh, patah) bisa disosoh ULANG
sebagai bahan baku — dan jalan paling murah untuk itu bukan mencatat "jenis
bahan" per pemakaian silo, melainkan memberi broken SILONYA SENDIRI.
`Silo.jenis_isi` ('pk' default / 'broken') kini di master (`hmu_core`,
migrasinya DI PRODUKSI — lihat catatan di `migrations/versions/
0071_silo_jenis_isi.py` untuk kenapa, bukan di chain core yang belum jadi
pelari sungguhan). Dari sinilah campuran bahan sebuah proses sosoh
DITURUNKAN dari silo sumbernya — `PolishingSiloUsage` sendiri SILO-AGNOSTIK,
jadi `mulai_penyosohan`/`selesai_penyosohan`/`rendemen_proses` memakai silo
broken tanpa satu baris kode pun berubah di sana.

**Segregasi WAJIB, dua arah.** PK tak boleh masuk silo broken
(`_tujuan_and_silo`, `pindah_tumpukan_ke_silo` menolak), broken tak boleh
masuk silo PK (`pindah_broken_ke_silo` menolak) — wadahnya yang membedakan,
bukan catatannya. `hitung_stok_silo` bercabang menurut `jenis_isi`:
silo PK memakai rumus lama (masuk langsung + tumpukan − terpakai); silo
broken memakai `_hitung_stok_silo_broken` (masuk dari `broken_ke_silo` −
terpakai) — tak punya jalan "langsung" sama sekali.

**Broken jadi baris sebelum bisa dipindah.** `catat_broken` (sebangun
`catat_bekatul`) menulis `byproduct_stock` (jenis_produk='broken') — langkah
WAJIB sebelum `pindah_broken_ke_silo` (tabel `broken_ke_silo`, sebangun
`pk_tumpukan_to_silo`) bisa memindahkannya ke silo broken. ⚠ BEDA dari
bekatul: `jasa_id` DIISI di sini (broken KEMBALI ke pelanggan — keputusan
pemilik 12; hanya sekam & bekatul yang ditahan), dan DISALIN ke
`broken_ke_silo` dari baris sumbernya — pola yang sama dengan
`masukkan_pk_luar`, supaya broken pelanggan tak diam-diam berubah jadi
broken pabrik tepat saat dituang. `pemilik_silo_g2` ikut membaca
`broken_ke_silo` sebagai jalan masuk KETIGA (selain intake langsung & lewat
tumpukan) — tanpanya silo broken selalu terbaca "milik pabrik".

⚠ Keduanya (`pindah_broken_silo` & `catat_broken`) TIDAK lewat jalur
peristiwa (Tahap 3) — owner tak memintanya di jalur itu, sama seperti
`tutup_silo_giling`. Belum bisa di-undo; label-nya tetap ada di
`undo._TABLE_LABEL` untuk List Audit.

⚠⚠ **STOK CURAH BROKEN TIGA SUKU, BUKAN DUA.** `hitung_stok_broken_curah` =
masuk (`byproduct_stock`) − keluar (`OutgoingItem` byproduct_curah) −
TERPAKAI (dipindah ke silo, `broken_ke_silo`). Tanpa suku ketiga, broken
yang sudah dipindah ke silo (dan mungkin sudah disosoh ulang) tetap
terhitung sebagai stok curah yang bisa dijual. Pola yang sama berlaku di
`beras_curah()` (kartu Stok Produk): `_broken_dibukukan` (sebangun
`_bekatul_dibukukan`) menggabung yang dikarungi DAN yang dicatat curah
supaya broken yang sudah punya rumah tak tampil lagi sebagai "belum
dikemas" selamanya.

⚠ **Pagar: proses tak boleh memakan broken yang ia hasilkan sendiri**
(`pindah_broken_ke_silo`) — fisiknya mustahil (broken keluar di ujung mesin),
tetapi data tak mencegahnya begitu jalur masuk broken ada: operator bisa
mencatat hasil lalu memindahkannya ke silo yang SEDANG dipakai proses yang
sama, sebelum prosesnya ditutup. Ditolak dengan membandingkan `source_id`
baris broken terhadap `PolishingSiloUsage` yang masih terbuka pada silo
tujuan.

⚠ **Pagar yang SAMA, arah TERBALIK** — `tambah_silo_penyosohan` (11 Oktober
2026, laporan lapangan: operator ingin menambah broken yang sudah ada di
silo sebagai CAMPURAN BAHAN ke proses sosoh yang berjalan, bukan menyimpan
hasil broken). Pagar di atas tak menghadang urutan ini: broken proses P
dipindah ke Silo X SEBELUM X jadi bahan P (saat itu X belum jadi sumber,
jadi pagar `pindah_broken_ke_silo` diam), lalu P mencoba memakai X sebagai
bahan BARU lewat "Tambah silo (mix bahan)". `tambah_silo_penyosohan`
menolak begitu Silo X punya SATU baris `broken_ke_silo` pun yang menunjuk
balik ke `proc.id` — diperiksa lewat riwayat pemindahan, bukan "stok silo
saat ini", dan menolak silonya UTUH (bukan mencoba memisah bagian yang
"aman", sama konservatifnya dengan `pastikan_satu_pemilik`). Picker
`/actions/silo-bahan-g2` sendiri SENGAJA tak menyaring `jenis_isi` (PK,
broken, Beras semua bisa jadi bahan — `PolishingSiloUsage` silo-agnostik)
dan juga TAK memeriksa pagar ini: ia tak tahu proses mana yang akan
ditambahi (field `kode` di atasnya tak terhubung sebagai `induk` — borang
`remote_banyak` belum mendukungnya), jadi picker boleh menawarkan silo yang
kemudian ditolak layanannya — pola yang sama yang sudah diterima untuk
`mulai_penyosohan`.

**Rendemen atas SELURUH bahan**, bukan PK saja — sama dengan lot KS/MIX
Gudang 1. Karena `PolishingSiloUsage` tak peduli isi silonya, penyebut
`rendemen_proses` (sum `berat_terpakai_kg` seluruh usage) SUDAH otomatis
menjumlah PK + broken begitu kedua jenis silo ikut dalam satu proses — tak
ada kode tambahan yang perlu menjaga ini secara eksplisit, tetapi jangan
sampai ada pembaca baru yang menjumlah "PK terpakai saja" untuk penyebut
rendemen proses campuran: angkanya akan terbaca lebih bagus daripada yang
sebenarnya, sebab sebagian bahannya sudah pernah disosoh.

⚠⚠ **`sisa_jasa()` dan "terhitung dua kali".** Broken milik pesanan jasa
yang sudah dicatat curah ATAU sudah dipindah ke silo broken (belum disosoh
ulang) dihitung SisaJasa.`broken_kg` = masuk `byproduct_stock` − terpakai
(`PolishingSiloUsage` pada silo ber-`jenis_isi='broken'`). Suku `broken_ke_
silo` itu sendiri SENGAJA tak dikurangkan langsung — ia menelusup
("telescoping"): dikurangkan di satu sisi (jalan masuk silo), ditambahkan
balik di sisi lain (jalan keluar curah), sehingga totalnya tetap benar
selama barangnya baru BERPINDAH TEMPAT, dan baru berkurang betul-betul saat
sungguh disosoh ulang (`berat_akhir_kg` terisi). Tanpa ini broken yang sudah
dipindah ke silo terhitung dua kali: sekali di sini, sekali lagi sebagai
hasil barunya begitu disosoh ulang.

**Silo Gudang 2 kini bisa ditambah dari UI** (`Pengaturan → Alat`) —
sebelumnya TIDAK bisa walau beberapa kalimat di kode sudah menjanjikannya
("Belum ada silo Gudang 2. Tambahkan di Pengaturan → Alat"); borangnya cuma
pernah dibangun untuk silo gabah kering Gudang 1. `jenis_isi` ditetapkan
SEKALI saat silo dibuat — tak ada borang untuk menggantinya, sebab campur
PK/broken dalam satu silo tak boleh terjadi sama sekali.

Uji: `tests/pg/test_silo_broken.py`.

## Stok Produk — barang jasa, dan saringan yang ada di tempat yang salah (6 Oktober 2026)

Sebelum perbaikan: PK Gudang 1 & Gudang 2 sudah menampilkan barang jasa
(`LotPk`/`LotPkG2`, berikut `pemilik`) di kartu stoknya; Stok Produk
membuangnya di SUMBERNYA — `FinishedGoodsStock.jasa_id.is_(None)` di
`stok.barang_jadi_g2()`. Akibatnya operator yang memandang 40 karung beras
pelanggan di gudang membuka Stok Produk dan melihat kosong — padahal
komentar di sisi PK, di berkas yang SAMA, sudah menetapkan aturannya:
daftar stok yang menyembunyikan barang titipan berselisih dengan yang
dilihat orang di gudang, dan yang TIDAK boleh cuma satu hal — ia ikut ke
borang yang MENJUAL. Itu disaring di TEMPAT PEMAKAIANNYA, bukan di sumber
datanya.

**`barang_jadi_g2()` kini mendaftar PABRIK *dan* TITIPAN**, kuncinya ikut
`jasa_id` (bukan cuma SKU × mutu — 40 karung Bu Sri tak boleh menyatu
dengan karung pabrik jadi satu baris), tiap kartu membawa `jasa_id` dan
`pemilik`, sebangun `LotPk`. ⚠ KECUALI BEKATUL: `jasa_id`-nya NULL sejak
dibukukan (beralih milik, keputusan pemilik 12) — itu TETAP, blok bekatul
curahnya tak disentuh.

⚠⚠ **EMPAT PEMAKAI, DUA JENIS GERBANG — dan keduanya wajib benar bersamaan.**
Yang memberi makan borang PENJUALAN wajib menyaring `jasa_id is None`
sendiri, persis pola PK (`aksi_inventory.barang_bisa_keluar` membuang
`l.jasa_id is not None` untuk PK; sekarang begitu juga untuk SKU barang
jadi):

  · `aksi_inventory.stok_barang_jadi` — JUAL, disaring.
  · `aksi_inventory.barang_bisa_keluar` — JUAL, disaring.
  · `layar_produk.halaman_stok_produk` (`/stok-produk`) — TAMPIL, tetap
    PABRIK saja (disaring KELUAR dari `kemasan`, sebab kepala kartunya dari
    `stok_produk()` yang juga pabrik-saja; mencampur keduanya akan membuat
    rincian kemasan menjumlah lebih besar daripada kepala kartunya).
  · `layar_produk.halaman_stok_produk_jasa` (`/stok-produk-jasa`, BARU) —
    TAMPIL, titipan SAJA, dikelompokkan per `jasa_id` ("pisahkan per
    pelanggan pemilik barang" — permintaan pemilik).

Melewatkan satu pemakai JUAL saja berarti beras pelanggan muncul di borang
penjualan pabrik — kerusakan yang tak terlihat sampai ada yang menjualnya.

**Halaman baru `/stok-produk-jasa`** masuk sub-menu "Stok" sebagai tujuan
ketiga (`nav.TAB` + `Berjalan.submenu()`/`lencana()`, mengikuti pola
`stok_produk` persis: selalu `PINTU_MATI`, berdiri sendiri di laci). Satu
seksi per pesanan jasa; angkanya 0 di sub-menu (murni informasi, sama
dengan "Stok PK").

⚠⚠ **KARTUNYA WAJIB RUPA YANG SAMA DENGAN `/stok-produk`** — permintaan
pemilik susulan: *"tampilannya juga harus konsisten seperti kartu stock
milik kami sendiri."* Kartu sederhana (nama + kg saja) DICABUT; halaman ini
sekarang memanggil `stok.stok_produk(db, jasa_id=...)` — fungsi yang SAMA
yang memberi makan `/stok-produk`, bukan cuma `barang_jadi_g2()` — sehingga
kartunya punya empat suku (`Hasil sosoh`/`Keluar`/`Dikemas`/`Curah`) dan
laci FIFO yang sama persis. Makronya sendiri (`blok`) pindah dari
`stok_produk.html` ke `_stok.html` supaya kedua halaman menggambar dari SATU
definisi, bukan dua salinan yang akan berselisih pada perubahan berikutnya.

⚠ **`stok_produk()` kini menerima `jasa_id`** (bawaan `None` = PABRIK,
`PolishingProcess.jasa_id IS NULL`) — dan ini MEMBETULKAN cacat yang
sebelumnya tersembunyi: fungsinya dulu TIDAK menyaring proses sama sekali,
jadi "hasil sosoh" dan "curah" pabrik diam-diam memuat output proses jasa.
Begitu juga kueri "keluar" (`OutgoingItem`/`OutgoingRecord`) kini ikut
disaring `OutgoingRecord.jasa_id` — pengambilan jasa lewat rantai yang sama
dulu ikut mengurangi "keluar" pabrik. Bekatul TETAP dikecualikan dari jalur
`jasa_id` terisi (lihat docstring fungsinya): ia tak pernah "milik satu
pesanan".

Uji: `tests/pg/test_stok_produk_jasa.py` (termasuk pagar isolasi pabrik vs
jasa di `stok_produk()`, dan satu uji HTTP penuh yang menggambar halamannya
sungguhan — pelajaran `TempatPk.pemilik`: penjaga yang cuma memanggil
fungsinya lulus pada hari templatnya berhenti menggambar angkanya).

⚠⚠ **DIKELOMPOKKAN PER PELANGGAN (`Jasa.pelanggan_id`), BUKAN PER PESANAN
(`Jasa.id`)** — koreksi lapangan: *"pemisahannya bukan per proses. tapi per
pelanggan."* "SATU PESANAN, BEBERAPA KEDATANGAN" (docstring `Jasa`) berarti
kedatangan ULANG dari pelanggan yang sama melahirkan `Jasa` BARU — jadi
mengelompokkan per `jasa_id` memecah barang SATU pelanggan jadi beberapa
seksi, persis kebalikan dari yang diminta. `stok_produk()` karena itu
menerima `jasa_id` sebagai DAFTAR (`int | list[int] | None`) — seluruh
pesanan pelanggan yang sama disatukan dalam SATU panggilan (`k.jasa_id.in_
(...)`), bukan digabung belakangan dari beberapa `KartuProduk` terpisah.
Judul seksinya pun `Pelanggan.nama_pelanggan` apa adanya ("Bu Sri"), BUKAN
`jasa.nama_pemilik()` yang menyebut kode pesanan ("JAS-2610-001 Bu Sri") —
kode pesanan tunggal akan salah begitu seksinya mewakili dua pesanan atau
lebih.

## Kartu Penyosohan gabungan silo — potongan ganda yang didiamkan (6 Oktober 2026)

Laporan lapangan: *"silo ditambahkan lagi beberapa, tetapi tidak tercatat,
yang tercatat hanya 5 kali awal masukan pk."* BUKAN kegagalan mencatat —
PK-nya tetap masuk basis data dan tetap terhitung di fakta "Ditambah"
(`PolishingSiloUsage.berat_masuk_kg`, dijumlah dari SELURUH baris, tak
pernah dipotong). Yang rusak murni TAMPILAN daftar asalnya, dan rusaknya
dua lapis sekaligus.

`_isian_silo()` (dipakai kartu silo TUNGGAL, `_kartu_silo_g2`) sudah benar
sejak awal: ia membatasi `BATAS_ASAL` (6) baris PER SILO tetapi menghitung
sisanya di `IsianSilo.lebih`, disebut lewat `_nota_isian()` ("+N asal lagi
tak ditampilkan"). `_kartu_penyosohan_g2` — kartu GABUNGAN, dipakai saat
satu proses sosoh memakan lebih dari satu silo sekaligus ("Silo B + Silo
A") — memanggil `_isian_silo()` per silo lalu MEMBUANG `.lebih`-nya, lalu
memotong LAGI daftar gabungannya (`asal_pr[:6]`) tanpa `_nota_isian`
maupun padanannya sama sekali. Dua silo × enam baris tiap isian yang
sudah dipotong sendiri-sendiri, dipotong SEKALI LAGI jadi enam — dan
operator yang menuang lebih dari lima-enam kali membaca kartunya seolah
berhenti mencatat.

Perbaikannya: `asal_lebih` menjumlah `.lebih` dari setiap `asal_silo()`
yang dipanggil; `rinci_hasil` (entri hasil) tak lagi dipotong duluan
(`entri[:8]` dicabut); SATU potongan akhir (`_anak_batas = 10`) atas
`rinci_hasil + asal_pr` gabungan, dan sisanya (`asal_lebih` + sisa potongan
akhir) disebut di `nota` kartu — kalimat bentuk yang sama dengan
`_nota_isian`, supaya tak ada dua cara menyebut hal yang sama. `nota`
dijeda tetap menang bila proses sedang berhenti: mesin mati lebih penting
diketahui daripada daftar yang terpotong.

Uji: `tests/pg/test_isian_silo_berjalan.py::
test_kartu_sosoh_gabungan_menyebut_baris_yang_terpotong` (dua silo, delapan
masukan tiap silo — melewati `BATAS_ASAL` DAN batas gabungan sekaligus;
membuktikan "Ditambah" tetap benar dan potongannya tersebut persis).

## Pindah kepemilikan produk jasa — bekatul disebut, sisanya bisa dipindah (6 Oktober 2026)

Keluhan pemilik tentang `/stok-produk-jasa`: *"bekatulnya kenapa tidak ada di
halaman produk jasa? tetap harus ada. tetapi nanti bisa berpindah
kepemilikan menjadi milik kita ... harus ada tombol pindah kepemilikan di
seluruh kartunya. karna bisa jadi produk ataupun hasil samping jadi milik
kita ataupun kita beli."* Lalu koreksi tegas yang membatalkan jawaban
"recommended" semula (pindah penuh): *"admin should typr a kg/karung amount
for a partial transter"* — HARUS sebagian, admin mengetik sendiri jumlahnya.

**Bekatul: disebut, tak pernah kartu.** Ia sudah beralih milik ke pabrik
tepat saat dibukukan (keputusan pemilik 12) — jadi ia tak pernah jadi baris
`stok_produk()` atas nama pelanggan, dan tak pernah dapat tombol (tak ada
kepemilikan untuk dipindah). Ia tetap tampil sebagai baris INFORMASI biasa
(`.kartu`/`.baris`) di tiap seksi pelanggan — pola yang sama dengan "Barang
titipan di gudang" di `/jasa`.

**Pindah kepemilikan: sebagian, FIFO, baris dipecah.** `pindah_kepemilikan_
barang_jadi` (karung, `FinishedGoodsStock`) dan `pindah_kepemilikan_broken_
curah` (kg, `ByproductStock`) ada di `app/penggilingan/inventory/
finished_goods.py`. Admin mengetik jumlahnya; baris TERTUA dipilih dulu
(`ORDER BY waktu, id`, `FOR UPDATE` — dua admin tak bisa memecah baris yang
sama pada detik yang sama), dan baris yang jumlahnya jatuh di TENGAH
dipecah: baris asal dikurangi, baris baru ditulis untuk bagian yang
berpindah (`jasa_id=None`).

⚠⚠ **AMAN walau sebagian sisa pesanan sudah diambil pelanggan atau sudah
dipindah ke silo broken.** Buktinya aritmetika, bukan kebetulan: diberi
`tersedia = masuk − keluar [− terpakai]`, memindahkan TEPAT `jumlah` baris
`masuk` dari `jasa_id=X` ke `jasa_id=None` membuat `tersedia_baru =
tersedia_lama − jumlah` PERSIS — tak peduli baris MANA yang kebetulan
dipilih FIFO, sebab `keluar`/`terpakai` sama sekali tak tersentuh oleh
pemindahan ini. Satu-satunya pagar yang perlu ditegakkan karena itu cuma
`jumlah <= tersedia` SEBELUM memindah — bukan "baris mana yang aman
disentuh".

**Hanya yang SUDAH TERCATAT.** Sebangun `catat_broken` wajib sebelum
`pindah_broken_ke_silo`: hasil mesin yang masih mentah (kolom "curah" di
kartu `stok_produk`, belum dikemas MAUPUN belum dicatat curah) tak punya
baris untuk dipindah — catat dulu lewat "Catat packing" atau "Catat broken
(curah)". Tombolnya karena itu cuma muncul pada baris `kemasan` (sudah
dikemas, `_stok.html`) dan pada baris broken curah yang sudah `catat_broken`
— tak pernah pada kolom "belum dikemas"/"belum dicatat".

⚠⚠ **BROKEN CURAH DIJAWAB & DIPINDAH PER PELANGGAN, BUKAN PER PESANAN** —
pola yang sama dengan koreksi lapangan `stok_produk()` ("pemisahannya bukan
per proses, tapi per pelanggan"). `hitung_stok_broken_curah` kini menerima
`jasa_id: int | list[int] | None`; `pindah_kepemilikan_broken_curah` juga.
Satu pelanggan dengan dua pesanan yang MASING-MASING punya broken curah
wajib menjawab SATU angka gabungan di kartunya — dan tombolnya di
`/stok-produk-jasa` membawa SELURUH `jasa_ids` pelanggan itu
(`nilai=cr:broken|id1,id2`, dipisah koma), bukan cuma pesanan pertama.
Barang jadi berkarung (`bj:`) TAK PERLU ini: `barang_jadi_g2()` sudah
mengunci kartunya per `(sku, std, jasa_id)`, jadi dua pesanan satu pelanggan
selalu tampil sebagai dua baris kemasan terpisah, masing-masing dengan
tombolnya sendiri yang menunjuk SATU `jasa_id` saja.

`jasa_ids_per_pelanggan_dengan_hasil()` (`app/services/jasa.py`) adalah
SATU sumber dipakai BERSAMA oleh `/stok-produk-jasa` (`layar_produk.
halaman_stok_produk_jasa`) dan picker katalog umum (`aksi_inventory.
produk_jasa_tersedia`) — keduanya wajib mengelompokkan pesanan→pelanggan
dengan cara yang SAMA. Tanpa ini, nilai tombol per-kartu (`cr:broken|1,2`)
tak akan pernah cocok dengan satu pun pilihan picker, dan medan "item" di
borang gagal terisi otomatis TANPA SATU PUN GALAT — `aksi.js`
(`isiDariBaris`) mencocokkan nilainya APA ADANYA, bukan menguraikan isinya.

Gerbangnya `can_see_financials` (Admin & Super Admin) — sama untuk tombol,
picker, maupun rute POST-nya (`/api/actions/pindah-kepemilikan-produk`).
Dicatat dengan `aksi="pindah_kepemilikan_produk"` di `log_activity`; belum
lewat jalur peristiwa (Tahap 3) dan belum bisa di-undo lewat List Audit —
label fallback generik yang menanganinya.

Uji: `tests/pg/test_pindah_kepemilikan_produk.py` (FIFO & pemecahan baris
untuk kedua jenis, pagar "aman walau sebagian sudah diambil", pagar
menolak memindahkan lebih dari sisa, picker & tombol yang nilainya cocok
untuk pelanggan dua pesanan, gerbang peran lewat HTTP, dan tampilan bekatul
read-only + broken bertombol di `/stok-produk-jasa`).

## Stok Karung & Karung Jasa — milik KONTAK, bukan pesanan (7 Oktober 2026)

Keputusan pemilik: *"di stok harus punya sub-menu stok karung dan stok
karung jasa"* → *"ubah jadi stok terpisah per pemilik."* Blok "Stok karung"
yang dulu menempel di `/stok` (23 September 2026) pindah jadi dua halaman
sendiri — `/stok-karung` (pabrik) dan `/stok-karung-jasa` (per pelanggan)
— pola "X"/"X Jasa" yang sama dengan Stok Produk/Produk Jasa.

⚠⚠ **ARAHNYA DIBALIK DARI "Pindah kepemilikan produk", DAN PEMILIKNYA
`pelanggan_id` — BUKAN `jasa_id`.** Dua penyimpangan sekaligus dari pola
jasa biasa, keduanya sengaja:

  1. **Arah**: di "Pindah kepemilikan produk", barang MULAI milik jasa
     (diturunkan dari tiket timbang) dan admin mengambil sisa balik ke
     pabrik. Karung TAK PUNYA tiket — `beli_kemasan()` selalu menulis
     pemiliknya `NULL` (pabrik) — jadi satu-satunya arah yang berarti di
     sini KEBALIKANNYA: admin memindahkan sebagian stok pabrik yang sudah
     dibeli MENJADI milik pelanggan, lewat aksi "Pindah kepemilikan
     karung" (`packaging.pindah_kepemilikan_karung`, FIFO baris tertua,
     dipecah bila jatuh di tengah satu baris — mekanismenya sama, cuma
     arahnya dibalik).
  2. **Pemilik**: koreksi pemilik hari yang sama, sesudah jawaban pertama
     (tujuannya pesanan jasa) — *"jalur masuk karung untuk jasa bukan
     berdasarkan proses jasa. tetapi berdasarkan kontak pelanggan."*
     `packaging_purchases.pelanggan_id`/`packaging_losses.pelanggan_id`
     (migrasi 0075, menggantikan `jasa_id` dari migrasi 0074 SEBELUM satu
     baris pun dipakai di produksi) menunjuk `Pelanggan` LANGSUNG, tanpa
     `Jasa` sama sekali — berlawanan dengan aturan "pembandingnya
     `jasa_id`, bukan `pelanggan_id`" di atas (bagian Jasa), dan itu
     disengaja: karung bukan barang yang "dikembalikan" per pesanan
     seperti gabah/PK/beras/broken/bekatul — yang dilacak rekening per
     KONTAK, supaya pelanggan yang datang berulang (`Jasa` baru tiap
     kedatangan) tetap SATU rekening karung.

`hitung_stok_kemasan(pelanggan_id=...)` menyaring KETIGA suku rumus
(beli, hilang, terpakai) — `beli`/`hilang` langsung lewat kolom
`pelanggan_id` yang baru; suku `terpakai` TETAP membaca
`FinishedGoodsStock.jasa_id` (kolom itu tak berubah) dan menerjemahkan
`pelanggan_id` jadi SELURUH `jasa_id` milik kontak itu lewat sub-kueri
`Jasa.pelanggan_id` — satu-satunya titik di mana `Jasa` masih disentuh,
murni untuk mencocokkan konsumsi lintas pesanan pelanggan yang sama.

Picker tujuan tombol "Pindah kepemilikan" adalah `/api/actions/pelanggan-
kledo` (picker KONTAK yang sudah ada, dipakai juga "Buat perintah barang
keluar") — BUKAN `/api/actions/jasa-berjalan`. Picker karungnya sendiri
(`/api/actions/karung-pabrik-tersedia`) berisi KODE/ukuran/merk (sama pola
`kemasan-jenis`), bukan id mentah, supaya tombol per-baris di `_stok.html`
bisa membangun `nilai=` langsung dari field yang sudah ada di
`stok_kemasan_rinci`. ⚠ Merk BOLEH berspasi ("Gunung Mas") — `nilai=`
WAJIB `|urlencode` pada suku merk (pola sama `dasar_borang()`), kalau
tidak nilai mentah di query string memutus pasangan "|" yang dibaca balik
borangnya.

Uji: `tests/pg/test_stok_karung_jasa.py` (rumus tiga suku, FIFO & pemecahan
baris, pagar menolak melebihi stok pabrik, dua pindahan satu pelanggan
digabung, suku `terpakai` lintas seluruh pesanan jasa milik satu
pelanggan) dan `tests/pg/test_stok_karung_http.py` (gerbang peran &
`can_see_financials` lewat HTTP, picker karung & pelanggan cocok dengan
nilai tombol).

## Kode barang

Otoritasnya `app/services/codegen.py`, bukan ingatan:
`GB` pembelian gabah · `PGR` pengeringan · `LOT` giling · `TRF` transfer PK ·
`PKB` beli PK luar · `POL` penyosohan · `PTS` pindah tumpukan · `REJ` PK
ditolak · `OUT` barang keluar · `PKP` beli kemasan · `JAS` pesanan jasa.

`JAS` satu-satunya yang BULANAN (`JAS-YYMM-NNN`, tiga angka): ia menghitung
PEKERJAAN, bukan muatan. Daftar artinya dijaga `tests/test_awalan_kode.py`;
awalan baru wajib didaftarkan di sana.

Awalan yang salah pernah membuat lapisan AI mengarahkan perintah ke proses
yang keliru. Kalau menyentuh teks yang memuat awalan, periksa konteksnya satu
per satu — jangan sapu dengan `sed` global.

## Uji

```
.venv/bin/python -m pytest -q
```

### Uji ber-Postgres (`tests/pg/`)

Dilewati secara bawaan. Satu kelas kesalahan hanya muncul di basis data
sungguhan — BALAPAN: dua operator menekan simpan pada detik yang sama, atau
satu pembatalan menggeser hitungan. SQLite tak menirukannya, dan sampai 11
September 2026 suite ini tak punya satu pun uji ber-Postgres. Akibatnya
tabrakan kode harian (P-K-01) berjalan berbulan-bulan tanpa terlihat.

```
createdb -E UTF8 -T template0 uji_produksi
UJI_PG_URL=postgresql+asyncpg://postgres:pw@127.0.0.1:5432/uji_produksi \
    .venv/bin/python -m pytest -q tests/pg -m 'not dua_aplikasi'
```

Profil dua aplikasi dijalankan terpisah, seperti pemisahan di
`.github/workflows/uji.yml`. Retur memakai database baru UTF-8 bernama
`uji_tf_retur_*`, port lokal khusus (bawaan 56639; `UJI_RETUR_PORT` bila
berbeda), dan `UJI_TF_ROOT` menuju source/interpreter TeraFlow terpin yang
sesuai manifest CI. Jalankan `tests/pg/test_retur_dua_app.py` dengan profil
itu. Jangan mengarahkan profil retur ke database umum atau melonggarkan
pagar URL agar lolos. Head TeraFlow dibaca dari source terpin, bukan nomor
migrasi lama yang ditanam dalam tes. Draf source lokal dapat tertinggal
dari produksi; cocokkan commit/manifest sebelum menyimpulkan integrasi rusak.

UTF-8 wajib: cluster lokal SQL_ASCII dapat membuat tes JSONB gagal ketika
menyimpan teks Unicode, walaupun query dan skema aplikasi benar.

Skemanya dibangun lewat `alembic upgrade head`, bukan dari metadata —
migrasinya sendiri ikut diuji, dan membangun dari metadata akan melewatkannya
lalu lulus di laptop dan gagal di Railway.

Alamatnya BERPAGAR dan gagal keras bila melanggar: host wajib loopback, nama
basis data wajib berawalan `uji_`. Uji ini membangun dan menjatuhkan skema;
satu salah ketik pada alamat yang tak berpagar bisa mengenai basis data yang
sedang dipakai orang.

Ujinya banyak yang membaca SUMBER dan TEMPLAT, bukan cuma menjalankan fungsi
— itu disengaja, karena yang sering rusak adalah aturan yang tak punya tempat
lain untuk dijaga. Kalau sebuah uji gagal karena aturannya memang berubah,
perbaiki ujinya berikut alasannya; jangan longgarkan polanya diam-diam.

**Uji penjaga yang polanya kurang lengkap lebih buruk daripada tak ada uji.**
Saat menyapu pemakaian harfiah, cari dengan regex yang menerima semua bentuk
sintaks, lalu buktikan penjaganya benar-benar gagal pada kasus lama.

## Kirim

| Layanan | Cara |
|---|---|
| `padiflow` (repo ini, dulu `penggilingan-beras`) | `git push origin main` — terbit sendiri |
| ~~`pos-produksi-uji` (staging)~~ | **SUDAH TIDAK ADA** (24 Sep 2026). Cabang `origin/uji` masih ada, tetapi tak ada layanan yang menontonnya — `push main:uji` tidak menerbitkan apa pun. Layanannya sejak 26 Desember 2026: `padiflow`, `teraflow`, `kantor`, dan Postgres masing-masing. |
| `kantor` | **`railway up --service kantor`** dari repo `kantor/` — TIDAK tertaut GitHub |
| `teraflow` (dulu `timbangan`) | repo `timbangan/` |

**App Gudang 2 dan app Meja DIHAPUS 24 September 2026** (keputusan pemilik:
tidak dipakai lagi — operator Gudang 2 maupun staf administrasi memakai Pos
Produksi). Layanan Railway-nya dihapus, repo-nya dihapus, folder lokalnya
dibuang; riwayat keduanya tersimpan sebagai bundel git di
`../arsip/{meja,gudang2}-24sep2026.bundle` (`git clone <bundel>` memulihkannya
utuh). Jangan membangun layar baru di sana, dan jangan menahan perbaikan demi
"menyamakan kedua app".

Dulu: kirim ke uji dulu, tunggu SUCCESS, baru produksi. Selama staging
belum ada lagi, yang menggantikannya: jalankan suite pg, jalankan app-nya di
laptop dan buka layarnya sebagai tiap peran, lalu push `main` dan TUNGGU
deploy-nya SUCCESS sambil memegang commit sebelumnya untuk mundur.

## Rahasia Railway — aturan keras

Sebuah kunci akun layanan Google pernah BOCOR ke transkrip lewat
`railway variables --kv | cut -d= -f1`.

- **JANGAN** menjalankan perintah yang membaca NILAI variabel.
- **JANGAN** memakai `--kv`, dalam bentuk apa pun.
- **JANGAN** memakai `railway config pull --include-variables`.
- Melihat NAMA variabel dengan aman: `railway variable list --service <svc>
  --json`, disalurkan ke pengurai JSON yang mencetak kuncinya saja.
- Menaruh rahasia: lewat `--stdin` atau berkas. Jangan pernah dicetak.

Masuk ke kontainer: `railway ssh --service <svc> -- <perintah>`. Itu
satu-satunya jalan menjangkau basis data yang tak terbuka ke publik — dan
satu-satunya kebenaran soal versi mana yang benar-benar berjalan pada layanan
yang tak tertaut git.

## Catatan lebih panjang

`docs/ingatan/` menyimpan catatan proyek yang tak muat di sini: riwayat
keputusan, jebakan yang pernah memakan waktu, dan keadaan tiap bagian.
Mulailah dari `docs/ingatan/MEMORY.md`.

## Penyerahan kecil (<200 kg), 20 Oktober 2026

Total seluruh perintah di bawah 200 kg dapat diselesaikan Admin melalui
“Konfirmasi barang keluar”, tanpa langkah muat operator dan tanpa wajib tiket
armada. Setiap jumlah aktual wajib diperiksa (karung bulat, curah kg), dan
penyerahan fisik wajib dikonfirmasi. Kekurangan wajib beralasan. Tepat 200 kg
menggunakan alur biasa. Perubahan target tidak memotong stok; aktual dan
penutupan disimpan atomik setelah pemeriksaan ulang cuplikan, saldo, serta
pemilik per item/pesanan jasa. Audit muat dan verifikasi mempertahankan jalur
pembatalan yang mengembalikan angka sebelum konfirmasi.

## Formulir broken ke silo (26 Oktober 2026)

Tiga field lama tetap `proses`, `silo`, `berat_kg`; `proses` dapat berupa
`pemilik|pabrik`, `pemilik|<jasa_id>`, atau tautan proses lama `<POL>|<jasa_id>`.
Tampilan memakai kg saja, tanpa pilihan sumber manual atau jumlah karung.
`rencana_broken_pemilik` merupakan bagian BACA dari layanan FIFO lama:
penerimaan timbang dahulu, lalu proses menurut urutan lama, dengan curah →
hasil mesin yang berhak dibukukan → kemasan pada setiap proses. Jangan
menggantinya menjadi curah global dahulu. `rencana_broken_silo` membacanya
untuk estimasi; tidak menjalankan layanan tulis dan melakukan rollback.

Rumus jumlah bongkar karung penuh dipakai bersama melalui
`jumlah_bongkar_broken`. Toleransi 0,5 kg dan presisi simpan lama tetap ada;
rincian hasil API membaca jumlah baris `BrokenKeSilo` yang benar-benar
tersimpan, bukan memakai pratinjau sebagai bukti simpan.

Pemindahan lintas sumber sekarang satu transaksi/savepoint (7 November
2026): kegagalan sumber berikutnya membatalkan seluruh permintaan. Aksi
broken ini masih belum memiliki undo pemindahan di layanan undo (label
audit tersedia, bukan bukti dukungan pembatalan).
Pemindahan broken belum memakai kunci idempotensi. UI menahan kirim ulang
jika hasil jaringan belum pasti dan mengarahkan pemeriksaan Stok/riwayat;
jangan menjanjikan retry aman setelah respons commit hilang. Rollback utuh
berlaku ketika salah satu sumber gagal sebelum commit permintaan.

Pemilik menyetujui PERBAIKAN bug Stok Karung pada tahap ini: 4 karung yang
dibongkar sebelumnya membuat saldo kosong90→94 karena rumus membaca sisa
FG. Migrasi0113 menyimpan `BrokenKarungDibongkar` (SKU, jumlah, berat,
pemilik, asal, pelaku, waktu, dan flag pengurang stok). Pengurang karung
menggabungkan FG tersisa dengan jejak bongkar, sehingga contoh itu tetap90.
Stok datang dengan kemasan sendiri (`kemasan_mengurangi_stok=False`) tidak
mengurangi karung gudang. Tidak ada backfill historis dari angka perkiraan.
Jangan menghapus jejak ini pada rollback UI atau menganggapnya pembelian/
kehilangan karung baru. Batas commit per sumber dan ketiadaan undo broken
masih merupakan keterbatasan lama yang terpisah.

## Formulir menir ke silo (26 Oktober 2026)

Tiga field tetap `pemilik`, `silo`, `berat_kg`, dalam kg; tidak ada pemilihan
kemasan/pembongkaran karung baru. `gudang2.rencana_hasil_samping` memuat
pembacaan dan alokasi lama Menir/Reject: urutan ID proses, hak curah pemilik
+ kemasan miliknya − pemindahan, lalu pengiriman lama dialokasikan FIFO
sebelum permintaan baru. Toleransi 0,005 kg tetap. Pembaca rincian Menir
memakai bagian yang sama tanpa menulis. Receipt membaca kg baris tersimpan.

Dua celah yang ditemukan uji terisolasi diperbaiki tanpa mengganti rumus:
layanan mengunci saldo bersama barang keluar SEBELUM membaca alokasi,
sehingga dua permintaan600kg tidak memakai950kg menjadi1200kg; pembaca
`pemilik_silo_g2` juga membaca muatan Menir/Reject terbaru agar menir jasa
tidak dinyatakan milik pabrik. Pada tahap Menir tersebut, Reject tetap memakai kontrak serta UI lama.

Batas lama: pemindahan HSS memiliki audit, tetapi belum ada penangan undo
otomatis. UI menahan kiriman ulang bila hasil jaringan belum terkonfirmasi;
ini bukan idempotensi backend. Jangan menjanjikan pembatalan otomatis atau
retry aman hanya karena audit dan tombol Stok tersedia.

## Masukkan Reject ke silo — formulir (26 Oktober 2026)

Reject memakai renderer Menir dengan label dan sumber baca Reject. Tiga field
`pemilik`, `silo`, `berat_kg` dan POST lama tetap; rincian respons tambahan
`rincian_reject` membaca catatan yang sudah tersimpan. GET rincian memakai
penjaga efektif yang sama dengan simpan. `rencana_menir_silo.rincian` kini
menerima keyword `jenis`, default Menir tetap kompatibel. Saldo/alokasi tetap
berasal dari `rencana_hasil_samping`; tidak ada perubahan writer, formula,
toleransi, kemasan, atau penguncian pada perapian Reject ini. Pembatalan HSS
otomatis masih belum didukung layanan lama; jangan menyatakan sudah tersedia.


## CI manual — keputusan pemilik 27 Oktober 2026

Workflow GitHub Actions hanya dijalankan melalui `workflow_dispatch` atas
perintah eksplisit pengguna untuk menjalankan CI. Push dan pull request tidak
memicu CI penuh secara otomatis. Jangan memulai CI penuh hanya karena perubahan
kecil atau deployment. Gunakan tes lokal yang relevan dan proporsional; hasil CI
yang sudah lulus boleh dipakai untuk kode runtime yang identik tanpa mengulang
hanya karena pemindahan ke main. Laporkan pemeriksaan yang benar-benar dijalankan.

## Tampilan induk — keputusan pemilik 27 Oktober 2026

Semua pengguna internal memakai susunan layar Super Admin. Menu, tab dan
katalog tindakan yang tidak diizinkan tetap terlihat terkunci; data tetap
mengikuti cakupan peran/gudang efektif. Jangan menyamakan nilai VIEW semua
orang menjadi Super Admin: VIEW masih dipakai gerbang baca dan penyamaran.

`app/web/akses.py` dan atribut `akses` tiap spesifikasi membentuk matriks
Pengaturan. Setiap aksi katalog wajib punya aturan akses. Super Admin mendapat
seluruh aksi, termasuk Minta lot dan Batalkan input terakhir, serta seluruh
Kabar operator/Admin. Status baca Kabar tetap per pengguna. Setiap endpoint
tetap memeriksa izin dan keadaan barang; tampilan terkunci bukan pengaman.

## Portal dan permintaan PK — keputusan pemilik 5 November 2026

Portal menampilkan indikator hasil giling dan neraca sosoh di Beranda, Proses
berjalan, serta detail memakai macro visual produksi yang sama. Rendemen/neraca
sementara adalah hasil terhadap bahan, bukan persen selesai; tidak mengubah
rumus, waktu, atau transaksi. Pengeringan tetap memakai kemajuan kadar air.

Operator G2 boleh membaca dan meminta PK G1 hanya BAGIAN PABRIK, termasuk bagian
yang sudah dialihkan dari jasa. Saring setelah pemecahan kepemilikan; asal lot
jasa tidak berarti seluruh saldo masih jasa. Bagian pelanggan G1 tertutup bagi
G2 pada stok, detail, opsi, pratinjau, dan payload langsung. Hak baca milik jasa
di gudang sendiri, portal pemilik, dan Admin tidak berubah. Hasil pabrik yang
sudah tercatat boleh diminta saat giling berjalan; permintaan tidak memindah
stok, ACC Admin dan pengiriman G1 tetap memakai alur lama. Pratinjau minta
memakai hak BACA PK lintas gudang, bukan izin mengoperasikan proses G1.

## Koreksi kepemilikan PK dan bobot lanjutan — 5 November 2026

Penurunan/pembatalan AM-PK boleh mengikuti bagian yang sudah ditransfer,
masuk silo, atau menjadi bahan sosoh. Pemilik menegaskan bahwa kelebihan
catat pada bobot transfer juga harus mengurangi pemasukan dan bahan proses
lanjutan, bukan hanya memindahkan label pemilik. Rancangan mengikuti bagian
FIFO transaksi asal; tidak mengambil bagian transaksi lain. Pratinjau tidak
menulis. Penyimpanan melalui aplikasi memperbarui cermin, proyeksi, bahan
ProsesTerpadu, dan audit dalam satu transaksi, dengan baseline/review serta
kunci kiriman yang sama. Peristiwa asli tetap immutable; arus lawan tercatat
pada waktu koreksi agar koreksi berulang tidak menggandakan saldo.

Hasil produksi terukur tidak otomatis diskalakan. Jika pembatalan membuat
hasil tercatat melebihi bahan baru, pratinjau menampilkan selisih itu untuk
diperiksa pengguna. Pengeluaran keluar gudang/alokasi atau pengalihan lain
yang tidak mempunyai jejak transfer lengkap tidak boleh dibuatkan saldo
pengganti tanpa bukti. Perubahan terpisah pada transfer/pindah silo yang
sudah ikut rantai harus melalui AM-PK terkait agar jejak FIFO tetap konsisten.

Kasus AM-PK-10: pengguna akan mengoreksi sendiri melalui aplikasi. Deploy
kode tidak menjalankan koreksi/pembatalan, pemindahan silo, atau penyesuaian
transaksi produksi apa pun. Jangan mengirim POST transaksi atas nama pengguna
untuk kasus ini.

Pada semua endpoint Masukkan ke silo, pertahankan aktor efektif dari sesi.
Memuat ulang User berdasarkan ID menghilangkan gudang kerja operator yang
berbeda dari default profil, sehingga opsi/pratinjau G2 tampil tetapi simpan
menolak sumber. Jangan menimpa default profil untuk memperbaikinya.

## Siklus silo dan pelengkapan koreksi — 5 November 2026

Log tutup silo lama dengan record_id yang sama harus disaring berdasarkan
kelahiran siklus/proses saat mencari kaitan bahan. Silo yang ditambahkan
ketika proses sudah berjalan mempunyai snapshot awal sendiri; awalnya tidak
boleh diganti dengan waktu mulai proses induk. Koreksi bobot memakai waktu
pembuatan sumber dan siklus untuk membedakan bahan awal vs tambahan.

Koreksi PK yang sudah mengembalikan stok tetapi melewatkan kaitan siklus dapat
dilengkapi lewat tombol Sesuaikan bahan lanjutan pada AM-PK. Peristiwa baru
mengacu koreksi lama (repair_of), tanpa pk_moves/flows baru atau perubahan
transfer/pemasukan. Jangan memotong siklus yang baru lahir sesudah koreksi
lama; siklus baru sudah memakai bobot efektif. Penyesuaian idempoten dan
pratinjau menunjukkan bahwa kepemilikan serta stok tetap.

Untuk AM-PK-10, setelah pengguna sendiri berhasil mengubah kepemilikan ke
10.000 kg, pengguna secara eksplisit meminta asisten menyelesaikan bahan
sosoh yang tertinggal melalui app. Lingkupnya hanya pengurangan 2.500 kg
pada bahan terkait, tanpa mengembalikan stok lagi. Total rinci 26.177,5 →
23.677,5 kg (dibulatkan tampilan menjadi 23.678 kg). Tetap melalui endpoint
periksa/simpan aplikasi beserta CSRF, review dan audit; jangan memakai UPDATE
SQL atau menyesuaikan bahan lain untuk memaksakan pembulatan.

## Gudang kerja operator — 5 November 2026 malam

Pemilik menegaskan: tidak ada gudang utama untuk operator. Saat memilih
Gudang 1 ia operator G1; saat memilih Gudang 2 ia operator G2. Lokasi profil
lama hanya dipakai untuk membuka sesi awal demi kompatibilitas, bukan batas
kewenangan. Pilihan tetap per perangkat, tidak mengubah profil atau transaksi.
Pita selalu menyebut tempat bertugas dengan Ganti gudang; Pengaturan hanya
menawarkan tujuan G1/G2. Payload reset lama tidak boleh mengembalikan operator
ke lokasi profil tanpa pilihan tujuan eksplisit. Jalan selesai samaran tetap
berfungsi bagi Admin/Super Admin.

Bug penempatan gabah GB-20261105-02: picker memakai aktor sesi G1, POST
pindah-tumpukan memuat ulang User dari DB dan kembali memakai lokasi profil
G2. pilih_dryer lalu menganggap tidak ada mesin. Semua pemuatan ulang aktor
berdasarkan user.id pada api.py, aksi_inventory.py dan aksi_undo.py diganti
penerusan aktor efektif pengguna_aksi, agar tindakan lanjutan memakai konteks
yang sama. Pemeriksaan akun aktif tetap di setiap permintaan; izin, validasi
pemilik, kapasitas, kondisi bahan dan gudang tujuan tidak dilonggarkan.

Uji HTTP memakai login asli + kuki gudang + CSRF, untuk profil G1/G2/kosong,
pabrik/jasa, pergantian shift, G2 sosoh, penolakan gudang lain, dan formulir
lama. Uji browser mencakup ponsel/desktop dari Pekerjaan sampai penempatan
serta penggantian gudang. Uji AST mencegah pola pemuatan profil sebagai aktor
kembali ke tiga modul tersebut. Tidak ada migrasi, backfill, atau penempatan
barang produksi otomatis sebagai bagian perbaikan/deploy ini.

## Pemuatan pilihan silo dan line — 6 November 2026

Formulir Mulai giling memuat line dan silo secara asinkron. Saat satu line
terpilih otomatis lebih dulu, respons silo tanpa lini_id menjadi usang.
Listener parameter dulu terselip pada cabang remote yang terkunci, sehingga
field line biasa tidak pernah memuat ulang silonya. Daftar dapat menetap
memuat/gagal walau endpoint silo sehat. Pasang listener sekali ketika borang
dibentuk, sebelum GET pertama; auto-pilih line harus memberi tahu field anak.

Bedakan perubahan otomatis dari pilihan manual: auto-pilih mempertahankan
centang sambil memvalidasi ulang daftar, tidak menandai isian berubah. Respons
sukses/gagal yang lebih lama tidak boleh menimpa permintaan terbaru atau borang
pengganti. Saat GET gagal, pulihkan daftar otomatis dengan jeda bertahap
1/2/4/8/15 detik. Hentikan permintaan saat formulir ditutup, offline atau
tersembunyi; lanjutkan saat online/aktif kembali. Tidak perlu tombol retry.
Retry hanya membaca, tidak membuang isian dan tidak menulis transaksi.
Uji Chromium mengatur kedua urutan respons, layar 390/1440, kegagalan sementara,
respons lama, dan simpan giling lewat UI pada PostgreSQL lokal.

Pemilik menegaskan satu-satunya line/alat yang sah langsung ditetapkan.
Field lini_id/dryer_id menyimpan ID untuk validasi/simpan, tetapi pilihan
tersembunyi dan nama alat tampil sebagai informasi. Bila lebih dari satu,
pilihan tetap eksplisit. Jangan menyamakan auto-pilih alat dengan otomatis
memulai proses: target pengeringan, sumber bahan, pemeriksaan dan Simpan tetap
mengikuti alur yang berlaku.

## Cache dan penerapan pembaruan — 6 November 2026

Dua cabang menerbitkan v533 dengan isi aksi.js berbeda. Cache immutable/SW
boleh terus menyajikan isi pertama meskipun server sudah menjalankan hotfix.
Nomor versi produk tidak cukup sebagai identitas berkas. CAP_ASET menggabung
versi produk dengan identitas commit Railway (manifest paket sebagai fallback
lokal). URL aset dan data-versi memakai cap ini; versi produk tetap tersedia
sebagai VERSI/VERSI_APLIKASI. Penanda juga membawa cap rilis, agar dokumen lama
mendapat isi baru walau belum ada transaksi. Denyut SSE mengulang metadata agar
pembaruan tertahan dapat diterapkan sesudah formulir ditutup.

pembaruan-aplikasi.js menerima pemberitahuan versi dan juga dapat masuk lewat
bingkai dokumen lama. Kerangka dimuat ulang otomatis hanya pada layar aman:
tidak ada formulir/dialog terbuka, isian POST berubah, editor khusus, fokus
masukan atau jari aktif. Pekerjaan yang belum disimpan tidak dipaksa tutup.
Halaman pasif beralih otomatis; draf menunggu pengguna selesai. Tidak ada
POST transaksi, perubahan stok, atau migrasi untuk penerapan pembaruan.

## Status alat sedang dipakai — 6 November 2026

GET sumber/ringkasan mulai giling dan sosoh membedakan kondisi operasional
alat sibuk (409, detail.kode=alat_sedang_dipakai) dari galat pemuatan. Respons
membawa nama alat, alasan, dan kode/tautan proses aktif dalam cakupan baca aktor.
Penjaga simpan tetap berlaku, termasuk proses lama tanpa ID line. Formulir
menampilkan panel status dan menonaktifkan Mulai, mempertahankan centang,
serta memeriksa ulang lewat GET setiap 15 detik atau saat online/aktif kembali.
Pilihan pulih otomatis saat alat bebas; jangan menyebut alat sibuk sebagai
daftar silo gagal/dipulihkan. Tidak ada migrasi atau penulisan transaksi.
Uji: tests/pg/test_status_alat.py.

## Pemulihan pilihan formulir — 6 November 2026

Pemulihan GET juga mencakup pilihan alat/remote tunggal, pencarian pelanggan,
barang berulang dan remote_banyak di luar mulai proses. Retry 1/2/4/8/15 detik
berhenti saat offline, layar tersembunyi, formulir ditutup/diganti atau induk
berubah. Respons usang tidak mengganti pilihan, dan ketikan/jumlah tetap utuh.
401 ketika formulir terbuka serta 403 tidak boleh mengalihkan ke halaman masuk;
tampilkan alasan dan tahan penyimpanan pilihan wajib. Penolakan 4xx tidak
diulang otomatis, kecuali 429. Status alat sibuk tetap panel operasional sendiri.
Uji browser: tests/pg/test_pilihan_sosoh_browser.py.

Penggabungan pesanan jasa sepemilik menyertakan PermintaanPk dan
PkTumpukanToSilo dalam TABEL_BER_JASA_ID agar jejaknya tidak tertinggal pada
pesanan yang diserap. Hanya ID pesanan administratif yang mengikuti gabungan;
bobot, jumlah dan saldo tidak berubah. Tidak ada backfill data produksi.

## PDF penggilingan: ruang tabel — 6 November 2026

LaporanGiling memakai leading dan padding tabel yang lebih rapat dari laporan
penerimaan, dengan ukuran huruf yang sama. Contoh 5 QC bahan + 3 QC hasil tetap
satu halaman lengkap; laporan panjang boleh lebih dari satu halaman dan tidak
boleh memotong catatan demi mengejar satu halaman. Kerangka/kop dan penyaji
bersama tidak diubah. Uji tests/pg/test_pdf_giling_desain.py juga memeriksa 40
putaran QC, kesimpulan, hak akses dan sidik seluruh tabel sebelum/sesudah GET.

## Penerimaan setelah timbang kedua sementara (7 November 2026)

Pembaca daftar/satu tiket membawa `timbang2_kg` dan `cara_timbang` sampai
layanan penerimaan. Untuk PK berkarung, selisih timbang DUA_KALI sementara
mengungguli estimasi nota sebagaimana aturan `bobot_awal_karung` yang sudah
berlaku. Penerimaan tanpa nota juga memakai selisih timbang hari ini sebelum
mencari tara lama, sama dengan poller. Keduanya tetap `perkiraan`, bukan
bobot final; PARTAI/SEKALI tidak ditafsirkan sebagai truk kosong. Bobot aktual
setelah timbang selesai tetap menang. Tidak ada migrasi, backfill atau
sinkronisasi massal sebagai bagian deploy. Uji: `test_integrasi_bobot_sementara.py`.

Profil lokal retur supplier dua aplikasi menerima interpreter TeraFlow lewat
`UJI_TF_PYTHON` dan revisi yang benar-benar ada di source migrasinya. Revisi
asing ditolak, bukan distamp ulang. Tetap memerlukan opt-in dan DB localhost
berawalan `uji_rsp_`; tidak boleh diarahkan ke database transaksi produksi.

## Retensi Kabar (5 Desember 2026)

Arahan pemilik: umur maksimal 48 jam dari `notifications.created_at`, termasuk
belum dibaca. Pembaca/badge/internal/portal memakai `retensi_kabar.masih_berlaku`; pekerja existing menghapus pesan serta kedua
status baca secara permanen, bertahap tiap menit. Tidak menghapus catatan asal,
transaksi atau audit dan tidak mengarsipkan ulang pesan kedaluwarsa. Tidak
mengubah created_at ketika dibaca. Lihat `docs/review/kabar-retensi-20261205.md`.

## Penerimaan manual tanpa tiket (25 Desember 2026)

Admin ke atas (keputusan pemilik; setelan peran per fitur menyusul) dapat
mencatat gabah dan PK luar tanpa tiket TeraFlow lewat Pekerjaan lain, juga
saat integrasi aktif. Keduanya memakai peristiwa `gabah_masuk`/`pk_luar_masuk`
yang sama dengan jalur tiket, `timbangan_transaksi_id` NULL dan `sumber_berat`
`manual`. `kunci_kiriman` wajib: tanpa tiket unik, hanya itu yang menahan
simpan ulang menggandakan stok. Kunci tidak mengenali truk yang dicatat manual
LALU diterima lagi dari tiketnya. Gabah menunggu di Tempatkan gabah; PK
langsung ditumpuk.

PK luar tanpa tiket juga bisa DITOLAK (`create_pk_rejection_manual`), lewat
tombol di formulir penerimaan manual PK dan titipan jasa. Hasilnya batch
berstatus `ditolak` dan `pk_rejections`, tanpa stok, lewat peristiwa
`pk_luar_ditolak` yang TIDAK berproyeksi. Berat boleh kosong. Seperti
penolakan bertiket, tidak ada pembatalannya. Uji:
`tests/pg/test_tolak_pk_manual.py`.

Semuanya tampil di Barang Masuk → Diterima bersama tiket
(`penerimaan_manual_halaman`), dengan `id = -peristiwa_id` supaya tak
bertabrakan dengan nomor tiket, dan detailnya di `/barang-masuk/manual/<id>`.
Yang dibatalkan tidak tampil. Urutan antartiket JANGAN berubah: baris manual
diselipkan di atas tiket terakhir yang sudah ditimbang saat ia dicatat.
Berat beras/hasil samping dibaca dari peristiwanya, bukan dari baris stok.
Uji: `tests/pg/test_diterima_manual.py`.

Beras, broken, dan hasil samping aktif di master menyusul pada hari yang sama:
peristiwa `produk_masuk_manual`, stok `source_type='manual'` dengan `source_id`
= id peristiwa, selalu milik pabrik. Barisnya ditulis
`penerimaan_produk.tambah_stok`, penulis yang SAMA dengan jalur bertiket.
Tabel stoknya tak punya kolom pemasok/plat; keduanya di muatan peristiwa.
Jejaknya bertag `produk_manual_masuk`, JANGAN `produk_timbang_masuk` (bukti
tiket diterima). Bisa dibatalkan 48 jam selama stoknya utuh; tabelnya sengaja
tidak masuk `_UNDOABLE` supaya packing tak ikut bisa dibatalkan.

Titipan jasa menyusul (masih hari yang sama): SATU formulir untuk semua jenis,
`catat_penerimaan_manual_jasa`, memakai ketiga penulis di atas dengan parameter
`titipan` (`pelanggan_id` = pesanan baru, `jasa_id` = menambah pesanan
berjalan). JANGAN membuat pemasok dari nama pelanggan. Pemilik dipilih dari
satu daftar (`/actions/titipan-jasa`) supaya pesanan orang lain tak bisa
terpilih. Pesanan dikunci sampai barangnya tersimpan, dan ikut dibatalkan bila
penerimaan terakhirnya dibatalkan (`jasa.batalkan_bila_kosong`, dipakai juga
oleh gabah dan PK bertiket). Beras/hasil samping titipan kini dihitung
`pernah_ada_barang`; di nota dan tab Penerimaan pelanggan ia dibaca dari
peristiwanya. Yang BERTIKET belum masuk "Dibawa" di nota.
Uji: `tests/pg/test_penerimaan_manual.py`.

### Retur ke Supplier dari penerimaan manual

Pengajuan (`retur_supplier`) punya TEPAT SATU asal: `penerimaan_tiket_id` atau
`penerimaan_peristiwa_id` (migrasi 0142, dijaga CHECK). Layanan menerima
`rec.asal`: nomor tiket, atau `AsalManual(peristiwa_id)`. Tipe tersendiri
karena nomor peristiwa bisa sama dengan nomor tiket. Semua aturan saldo, tiket
retur, ambang, dan koreksi tetap satu jalur; yang bercabang hanya
`retur_supplier_sumber.penerimaan`. Titipan jasa, penerimaan yang dibatalkan,
dan batch yang ternyata bertiket ditolak. Selama integrasi aktif, retur ini
tetap mengikuti kewajiban tiket RETUR_SUPPLIER. Pintunya
`/barang-masuk/manual`, dari tab Retur ke Supplier.

Kunci sumber retur untuk SEMUA hasil samping adalah `broken:<id>`, bukan
`bekatul:<id>` dst. Tiga pembaca saldo dulu mengira sebaliknya, atau tidak
mengurangi retur supplier sama sekali (bekatul, menir, reject), sehingga
barang yang sudah kembali ke pemasok masih terhitung stok.
Uji: `tests/pg/test_retur_supplier_manual.py`.
