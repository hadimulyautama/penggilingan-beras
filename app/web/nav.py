"""Menu navigasi — laci yang dibuka dari ikon sandwich.

**Dulu bilah lima tab di bawah**, dan alasannya masih benar: ibu jari
menjangkau bagian bawah layar, bukan bagian atas. Yang berubah adalah
jumlah layarnya. Tab yang dipaksa memuat enam tujuan menyempitkan tiap
sasaran jadi ~60px dengan label sembilan piksel — dan label sembilan
piksel tak terbaca di gudang yang kena matahari.

**Yang hilang bersama tab diganti; satu hal justru bertambah.** Dengan tab,
layar yang sedang dibuka selalu terlihat — maka judul layar naik ke bilah
atas, karena laci yang menyembunyikan posisi orang lebih buruk daripada tab
yang sempit. Sebaliknya laci memberi ruang yang tak pernah ada di tab: ANGKA
yang lebih dari satu macam.

Kalimat di atas dulu menyebut dua hal yang bertambah; yang satu lagi
KETERANGAN satu baris tiap tujuan, dan ia DICABUT 28 September 2026 atas
permintaan pemilik: "sidebar cukup nama halamannya saja", "deskripsi tambahan
tidak perlu". Kolom `ket` di bawah tetap ada — ia menjelaskan tiap pintu
kepada yang membaca kodenya, dan itu masih berguna; yang berhenti cuma
menggambarnya di layar. Angkanya tetap, atas permintaan yang sama.

**Harganya disebut apa adanya:** tombol di sudut atas kiri adalah titik
terjauh dari ibu jari saat telepon dipegang satu tangan. Kalau kelak terasa
mengganggu, obatnya bukan kembali ke tab melainkan menambah usap dari tepi
kiri — tombolnya tetap ada untuk yang tak tahu usapan itu.

**Lencananya menghitung yang MENUNGGU ORANG, bukan semua yang berjalan.** Lot
yang sedang dikeringkan menunggu waktu; kalau ikut dihitung, lencananya tidak
pernah nol — dan lencana yang tidak pernah nol mengajari orang mengabaikannya.
"""
from __future__ import annotations

import logging

from app.database import SessionLocal
from app.models import User
from app.web.layar import ADMIN, MEJA, POLESAN, SELEPAN, SUPER

log = logging.getLogger("web.nav")

#: (kunci layar, alamat, label). Label SELALU tertulis di layar — ikon saja
#: adalah ujian ingatan bagi orang yang tidak setiap hari memegang aplikasi.
#:
#: Lima tab menyempitkan tiap sasaran jadi ~72px pada layar 390px. Masih di
#: atas batas aman untuk ibu jari (tingginya tetap 56px), tetapi labelnya
#: harus pendek: "Pengaturan" patah dua baris di lebar itu, dan label yang
#: patah lebih buruk daripada label yang disingkat.
#: Kolom kelima: VIEW mana yang ditawari pintu ini (lihat `app.web.layar`).
#: `None` = keempatnya.
#:
#: Dulu kolom ini berisi satu kata, "admin", dan templat mengabaikan isinya —
#: ia cuma memeriksa "kolomnya terisi atau tidak" lalu membandingkan peran
#: dengan `PERAN_ADMIN_KEATAS`. Jadi kolomnya sebenarnya boolean yang menyamar
#: sebagai nama peran, dan tak ada cara menulis "Super Admin saja" maupun
#: "operator polesan saja". Sekarang isinya dipakai apa adanya.
#:
#: List audit BUKAN milik operator. Ia memuat seluruh jejak pencatatan
#: berikut tombol yang membatalkannya — dan orang yang bisa membatalkan
#: catatannya sendiri membuat jejak itu tak ada gunanya sebagai jejak.
#:
#: Menyembunyikan pintunya di sini BUKAN penjagaan: alamatnya tetap bisa
#: diketik, dan yang menjaga sungguhan adalah `butuh_admin` di rutenya.
#: Yang dikerjakan di sini cuma menghindari menawarkan pintu yang akan
#: ditolak.
#: ── MEDAN KEENAM: IKON, dan ia pindah ke sini 29 September 2026 ──
#:
#: Sebelumnya ikon laci adalah rantai `if/elif` tertulis-tangan di
#: `base.html`, dan cabang terakhirnya `{% else %}⚙`. Akibatnya LIMA pintu
#: memakai gerigi yang sama — Catat pekerjaan lain, Stok Produk, Barang
#: Keluar, List audit, Pengaturan — dan ikon yang dipakai lima pintu berhenti
#: menjadi ikon: mata tak bisa membedakan apa pun dengannya. Pemilik
#: mengeluhkannya sebagai "ikonnya salah"; yang salah bukan bentuknya.
#:
#: Tempatnya di sini, bukan di templat, dan alasannya bukan kerapian. Templat
#: itu SENDIRI sudah menuliskan prinsipnya beberapa baris di atas rantai itu,
#: untuk hal yang lain: "Daftar KUNCI, bukan syarat per layar di dalam templat
#: ini — app yang menambah layar bersyarat besok tak perlu menyunting berkas
#: bersama." `hmu_tampilan` dipakai lebih dari satu aplikasi; menambah layar
#: seharusnya tak menuntut menyunting berkas milik bersama demi satu huruf.
#:
#: ⚠ BUKAN EMOJI, dan ini syarat teknis bukan selera. Emoji tampil BERWARNA
#: dan bentuknya berbeda di tiap merek HP; dua belas ikon monokrom ditambah
#: satu emoji akan terbaca seperti kesalahan. Semuanya dari blok yang sudah
#: terbukti tampil di app ini — Geometric Shapes (U+25xx) dan Arrows (U+21xx).
#:
#: ⚠ DAN WAJIB DIUJI DI HP SUNGGUHAN. Sebagian mesin Android tak punya glif
#: untuk sebagian tanda ini dan menggambar kotak kosong. Kalau ada yang kotak,
#: ganti — jangan biarkan, sebab kotak kosong lebih buruk daripada gerigi yang
#: dipakai bersama.
TAB = (
    ("laporan_riwayat", "/riwayat", "Riwayat",
     "Catatan proses, QC dan audit", None, "chart-no-axes-combined"),
    ("beranda",    "/",           "Beranda",        "Seberapa jauh hari ini", None, "⌂"),
    ("barang_masuk", "/barang-masuk", "Barang Masuk", "Tiket dan penerimaan", None, "↙"),
    ("pekerjaan", "/pekerjaan", "Pekerjaan", "Perlu tindakan dan berjalan", None, "≡"),
    ("transfer_pk", "/transfer-bertahap", "Transfer", "Permintaan, persetujuan, pencatatan dan koreksi barang", None, "⇆"),
    # /aksi, /berjalan, /keputusan dan /mutu tetap rute kompatibel.
    # Pintu utamanya kini Barang Masuk dan Pekerjaan; hak tindakan lama tetap.
    # Stok berdiri SEBELUM Laporan: ia keadaan sekarang, sedangkan laporan
    # bercerita tentang yang sudah lewat. Operator ikut melihatnya — berapa
    # yang ada di gudang bukan angka uang, dan yang mengangkatnya tiap hari
    # berhak tahu berapa yang sudah terkumpul.
    #
    # ── Sub-menu "Stok PK" / "Stok Produk" — keputusan pemilik 5 Oktober
    #    2026 ──
    #
    # "ringkas menu. buat stock menjadi main menu memiliki sub menu. yaitu
    # stock PK dan stock produk." Pintu ini jadi `<summary>` berdropdown
    # (`Berjalan.submenu()`, kunci "stok") kapan pun "Stok Produk" ikut
    # ditawarkan — klik membuka dua pilihan, bukan langsung ke `/stok`.
    # Operator selepan (yang tak ditawari "Stok Produk" sama sekali) tetap
    # melihatnya sebagai pintu biasa; itu bukan dikecualikan di sini, sebab
    # aturan ≥2-pilihan di `submenu()` sudah menjamin pintu tanpa dropdown
    # untuk satu tujuan.
    ("stok",       "/stok",       "Stok",           "Bahan: gabah & PK yang masih ada", None, "▦"),
    # ── Stok Produk — keputusan pemilik 26 September 2026 ──
    #
    # "bagusnya ada halaman baru yaitu Stok Produk, dan kartu hasil sosoh
    # berada di situ."
    #
    # Pembagiannya bersih, dan itu kekuatannya: /stok memuat BAHAN (gabah di
    # silo Gudang 1, PK di Gudang 2), /stok-produk memuat HASIL (beras dan
    # hasil samping). Subjudul keduanya sengaja menyebut bedanya — dua pintu
    # bernama Stok yang subjudulnya tak membedakan akan ditekan bergantian
    # oleh orang yang mencari satu angka.
    #
    # ⚠ BARIS INI TETAP DI `TAB` TETAPI TAK PERNAH LAGI BERDIRI SENDIRI DI
    # LACI (keputusan 5 Oktober 2026, lihat catatan di atas "stok"): pintunya
    # kini SELALU masuk `PINTU_MATI` (`Berjalan.lencana()`), untuk SIAPA PUN
    # — bukan cuma operator selepan seperti sebelumnya. Barisnya dipertahankan
    # di sini karena `JUDUL` (judul bilah atas halaman `/stok-produk`) dan
    # `TAB_KUNCI` (penentu "halaman ini punya laci") dibaca dari seluruh
    # daftar `TAB`, bukan cuma yang tampil di laci — menghapus barisnya akan
    # membuat `/stok-produk` kehilangan judul DAN seluruh bingkai navigasinya,
    # padahal halamannya sendiri sama sekali tidak berubah.
    ("stok_produk", "/stok-produk", "Stok Produk",
     "Beras dan hasil samping yang sudah jadi", None, "◧"),
    # ── Stok Produk · Titipan jasa — keputusan pemilik 6 Oktober 2026 ──
    #
    # "buat saja halaman khusus stock produk dan stock hasil samping dari
    # jasa. masuk di sub menu stock. tapi pisahkan per pelanggan pemilik
    # barang." `/stok-produk` memuat PABRIK saja; barang titipan (beras &
    # hasil samping milik pesanan jasa) dapat halamannya sendiri di sini,
    # supaya keduanya tak pernah bercampur arti.
    #
    # SELALU di `PINTU_MATI` (lihat `Berjalan.lencana()`), sama seperti
    # "stok_produk" — pintu berdiri sendiri di laci hanya menawarkan jalan
    # kedua ke tempat yang sudah terjangkau lewat sub-menu "Stok".
    ("stok_produk_jasa", "/stok-produk-jasa", "Produk Jasa",
     "Beras & hasil samping milik pesanan jasa", None, "◫"),
    # ── Stok PK Jasa — permintaan pemilik 6 Oktober 2026 ──
    #
    # "tambah satu sub-menu lagi di stok yaitu Stok PK Jasa. semua kartu PK
    # Jasa nanti disitu. sama seperti stok pk yaitu dibagi blok menjadi di
    # gudang 1 atau gudang 2." Padanan "stok_produk_jasa" tapi untuk BAHAN
    # (PK), bukan HASIL: `/stok` sudah mencampur PK pabrik & PK titipan
    # dalam satu daftar (keputusan 24 September 2026, `LotPk.pemilik`/
    # `LotPkG2.pemilik` — barangnya memang berdiri di lantai yang sama, dan
    # menyembunyikannya dari daftar stok akan berselisih dengan yang
    # terlihat di gudang) — halaman ini menyaring KHUSUS yang berpemilik,
    # memakai TEMPLAT YANG SAMA (`stok.html`, lewat `JASA_SAJA`) supaya
    # rupanya konsisten tanpa dua salinan markup yang bisa berselisih.
    #
    # Ikonnya "◪" (Geometric Shapes, BUKAN emoji, pola yang sama dengan
    # ikon pintu lain) — belum dipakai pintu lain, dan siluetnya (kotak
    # terpotong) membedakannya dari "▦" (Stok) tanpa jauh darinya.
    ("stok_pk_jasa", "/stok-pk-jasa", "Stok PK Jasa",
     "PK milik pesanan jasa, di Gudang 1 & Gudang 2", None, "◪"),
    # ── Stok Karung / Karung Jasa — keputusan pemilik 7 Oktober 2026 ──
    #
    # "di stok harus punya sub-menu stok karung dan stok karung jasa" —
    # "ubah jadi stok terpisah per pemilik." Karung (kemasan kosong) dulu
    # hanya blok di `/stok` (keputusan 23 September 2026); pindah ke dua
    # halaman sendiri sekarang karena ia butuh PEMILIK sebagai sumbu baru,
    # pola yang sama dengan "Stok Produk"/"Produk Jasa" di atas. Karung tak
    # punya tiket timbang (beda dari PK/beras) — jadi "Karung Jasa" HANYA
    # terisi lewat tombol "Pindah kepemilikan" di "Stok Karung", bukan lewat
    # pembelian langsung. Lihat `packaging.pindah_kepemilikan_karung`.
    #
    # SELALU di `PINTU_MATI`, sama seperti seluruh pintu "X Jasa" lain —
    # berdiri sendiri di laci hanya menawarkan jalan kedua ke sub-menu
    # "Stok".
    ("stok_karung", "/stok-karung", "Stok Karung",
     "Karung kosong (kemasan) milik pabrik", None, "▥"),
    ("stok_karung_jasa", "/stok-karung-jasa", "Karung Jasa",
     "Karung kosong milik pesanan jasa, per pelanggan", None, "▧"),
    # ── Barang Keluar — permintaan pemilik 28 September 2026 ──
    #
    # "kita butuh satu halaman untuk transaksi barang keluar."
    #
    # Tempatnya SESUDAH Stok Produk dan bukan di antara antrean: ia DAFTAR,
    # bukan antrean. Yang menagih pekerjaan tetap Antrian tunggu (kartu muat)
    # sementara verifikasi dilakukan di Barang Keluar. Halaman ini menjawab
    # pertanyaan yang tak bisa dijawab keduanya — "truk yang tadi siang bawa
    # apa saja?" — sebab keduanya menyusun menurut pekerjaan, bukan menurut
    # truk.
    #
    # Pintunya padam untuk operator selepan lewat `PINTU_MATI`, sama seperti
    # Stok Produk: barang jadi berdiri di Gudang 2.
    ("barang_keluar", "/barang-keluar", "Pengiriman",
     "Barang keluar dan retur pelanggan", None, "truck"),
    ("retur", "/retur", "Barang Retur",
     "Penerimaan retur pelanggan dan pencatatan stok", MEJA, "↩"),
    # ── Jasa — keputusan pemilik 1 Oktober 2026 ──
    #
    # Pesanan jasa LAHIR di Pos Timbang (pelanggan + pesanannya) dan diterima
    # operator lewat kartu Antrian tunggu. Jadi halaman ini tempat MENAMPILKAN,
    # bukan tempat menerima — dan itu sebabnya ia daftar, bukan antrean: yang
    # menagih pekerjaan tetap Antrian tunggu.
    #
    # Yang dijawabnya tak bisa dijawab layar lain: barang orang lain tersebar
    # di enam tempat (halaman, pengering, silo, PK G1, PK G2, barang jadi), dan
    # saringan stok justru MEMBUANGNYA dari tiap layar stok — benar untuk stok
    # pabrik, dan karena itu barang pelanggan tak punya satu pun layar sampai
    # halaman ini ada.
    #
    # MEJA: menutup dan membatalkan pesanan kerja meja, dan "berapa ton barang
    # orang lain di gudang" bukan angka yang operator butuh sambil mengangkat.
    #
    # ⚠ IKONNYA dari Geometric Shapes (U+25xx), BUKAN emoji — sebagian mesin
    # Android menggambar emoji sebagai kotak kosong, dan ikon yang jadi kotak
    # pada satu ponsel membuat pintunya tak bernama di situ. "◇" dipilih karena
    # belum dipakai pintu lain: barang yang dititipkan, bukan dimiliki.
    ("jasa",       "/jasa",       "Pesanan Jasa",
     "Barang titipan pelanggan: sisa & pengambilannya", MEJA, "◇"),
    # ── Riwayat Proses — keputusan pemilik 2 Oktober 2026, sub-menu 7
    #    Oktober 2026 ──
    #
    # "berisi kartu proses sosoh yang selesai berikut seluruh informasinya dan
    # hasilnya. terkhusus berapa persen yang jadi beras, berapa persen broken,
    # berapa persen menir, berapa persen bekatul, lalu berapa persen susut
    # debu/bobot." — itu "Riwayat sosoh", yang lahir duluan dan berdiri
    # sendiri sampai 7 Oktober 2026. Permintaan pemilik hari itu: satu menu
    # "Riwayat Proses" dengan EMPAT sub-menu — "Penyosohan", "Penggilingan",
    # "Pengeringan", "Transfer" — satu per tahap produksi.
    #
    # Yang dijawabnya tak dijawab satu pun layar lain, dan itu sebabnya ia
    # pintu sendiri alih-alih blok di Stok (PK) atau Stok Produk: SUSUT bukan
    # stok. Layar stok menyebut apa yang ADA; susut justru yang TIDAK ada —
    # ia cuma terbaca sebagai selisih antara yang masuk mesin dan yang keluar
    # darinya, dan selisih itu tak disimpan di kolom mana pun.
    #
    # Tempatnya SESUDAH Jasa dan sebelum Laporan: ia riwayat, sederajat dengan
    # Laporan, bukan antrean. Dan ia dibuka beberapa kali sepekan — bukan tiap
    # jam — jadi ia turun dari blok stok yang di atasnya.
    #
    # ── Pola "stok" PERSIS, keputusan pemilik 5 Oktober 2026 yang sama ──
    #
    # Kunci ini TETAP `riwayat_sosoh` — bukan kunci baru `riwayat_proses` —
    # sebab ia sekaligus pintu INDUK dropdown *dan* anak pertamanya sendiri
    # (halaman `/riwayat-sosoh` tak berubah sama sekali), sama seperti "stok"
    # sekaligus induk dropdown Stok *dan* halaman Stok PK. Labelnya di sini
    # ("Riwayat Proses") karenanya BERBEDA dari judul `<h1>` halamannya
    # sendiri ("Riwayat sosoh") — pasangan yang sama persis dengan
    # "Stok"/"Stok PK".
    #
    # Gerbangnya kini `None` (semua view) — DULU `(SUPER, ADMIN, POLESAN)`,
    # ganti sebab operator Gudang 1 (view `selepan`) kini juga berhak melihat
    # pintu ini (isi dropdown-nya "Penggilingan"/"Pengeringan"/"Transfer").
    # `Berjalan.submenu()` yang memutuskan ISI dropdown per peran — operator
    # Gudang 2 yang cuma berhak atas satu pilihan (Penyosohan) melihat pintu
    # ini kembali jadi tautan BIASA ke `/riwayat-sosoh` (aturan ≥2 pilihan
    # yang sama dipakai "Antrian tunggu"/"Menunggu keputusan"/"Stok").
    #
    # ⚠ Pintu yang disembunyikan BUKAN penjagaan: tiap rute menjaga sendiri
    # (`layar_sosoh` menuntut `_is_g2_operator`; tiga rute baru di bawah
    # menuntut `_is_g1_operator` — admin ke atas ATAU operator yang sedang
    # bekerja di gudang itu).
    #
    # ⚠ IKON "◭" dari Geometric Shapes (U+25ED) — blok yang sama dengan enam
    # ikon lain yang sudah terbukti tampil di app ini (◇ ◷ ◧ ◎ ▦ ▤), BUKAN
    # emoji. Dipilih karena SILUETNYA satu-satunya segitiga di laci ini:
    # lingkaran, kotak, dan belah ketupat sudah terpakai, dan ikon yang
    # sesiluet dengan tetangganya berhenti membedakan apa pun pada layar yang
    # kena matahari. Setengahnya terisi — kebetulan yang menolong, sebab yang
    # dijawab halaman ini memang pembagian satu bahan baku.
    #
    # ⚠ WAJIB DILIHAT DI HP SUNGGUHAN. Kalau ia tergambar sebagai kotak kosong
    # pada mesin Android tertentu, gantinya "△" (U+25B3) — segitiga yang sama
    # tetapi ada di hampir setiap fon. Jangan dibiarkan kotak: ikon yang jadi
    # kotak membuat pintunya tak bernama di perangkat itu.
    ("riwayat_sosoh", "/riwayat-sosoh", "Riwayat Proses",
     "Tiap penyosohan selesai: hasil, persen, dan susutnya",
     None, "◭"),
    ("riwayat_qc", "/riwayat-qc/gabah-basah", "Riwayat QC",
     "Catatan QC gabah, PK, dan beras hasil sosoh", None, "◈"),
    # ── Penggilingan, Pengeringan, Transfer — sub-menu "Riwayat Proses" ──
    #
    # SELALU di `PINTU_MATI` (`Berjalan.lencana()`) — sama seperti
    # `stok_produk`/`stok_pk_jasa`: berdiri sendiri di laci hanya menawarkan
    # jalan kedua ke tempat yang sudah terjangkau lewat dropdown "Riwayat
    # Proses" di atas. Isi tiap halaman: `app/web/layar_riwayat.py`.
    #
    # Ketiganya Gudang 1 (gabah→PK), beda dari Penyosohan (Gudang 2,
    # PK→beras) — gerbangnya karena itu `(SUPER, ADMIN, SELEPAN)`, pasangan
    # dari `(SUPER, ADMIN, POLESAN)` yang dulu dipakai Penyosohan sendirian.
    #
    # ⚠ Pengeringan TIDAK menyebut "susut" di mana pun — bukan kelalaian.
    # Tak ada satu kolom pun di seluruh basis data yang menyimpan berat
    # gabah KERING keluar dryer (`DryingLot`/`SiloStorage` tanpa kolom berat
    # sama sekali); satu-satunya berat kering yang pernah tercatat adalah
    # `MillingProcessSource.berat_kg`, dan itu cuma ada kalau lotnya sudah
    # digiling. Kartunya menyebut bahan basah masuk, kadar air terakhir, dan
    # status silo — jujur tentang yang benar-benar terukur, bukan menebak
    # susut dari angka yang tidak pernah ada.
    #
    # ⚠ IKON "◨"/"◔"/"⇄" — blok yang sama (Geometric Shapes/Arrows), belum
    # dipakai pintu lain. WAJIB DILIHAT DI HP SUNGGUHAN sebelum dianggap
    # final; kalau kotak kosong, gantinya "▨"/"◐"/"⇆".
    # Urutannya di sini (dan di dropdown-nya, `Berjalan.submenu()`) mengikuti
    # ALUR PRODUKSI — koreksi pemilik 7 Oktober 2026: Pengeringan (basah→
    # kering) → Penggilingan (kering→PK) → [Penyosohan, PK→beras, di atas] →
    # Transfer — bukan urutan "Gudang 2 dulu" yang kebetulan lebih mudah
    # ditulis kodenya.
    ("riwayat_pengeringan", "/riwayat-pengeringan", "Pengeringan",
     "Tiap lot kering selesai: bahan, kadar air, tujuannya",
     (SUPER, ADMIN, SELEPAN), "◔"),
    ("riwayat_giling", "/riwayat-giling", "Penggilingan",
     "Tiap giling selesai: PK yang jadi, rendemen, mutunya",
     (SUPER, ADMIN, SELEPAN), "◨"),
    ("riwayat_transfer", "/riwayat-transfer", "Transfer",
     "PK yang dipindah dari Gudang 1 ke Gudang 2",
     (SUPER, ADMIN, SELEPAN), "⇄"),
    # ── Kabar — keputusan pemilik 26 September 2026 ──
    #
    # Aplikasi ini sudah LIMA TEMPAT menulis notifikasi (harga gabah belum
    # diverifikasi, pengeringan telat, penyosohan selesai, packing, rantai
    # permintaan PK) dan sampai hari itu tak satu pun layar membacanya. Kabar
    # yang ditulis tanpa pembaca sama saja tak ditulis.
    #
    # Tempatnya SESUDAH Laporan dan bukan di puncak laci, dan itu disengaja:
    # yang menagih pekerjaan tetap Antrian tunggu dan Menunggu keputusan. Kabar
    # adalah yang SUDAH TERJADI dan perlu diketahui — sedudukan dengan Laporan,
    # bukan dengan antrean. Pintu kabar yang berdiri di atas antrean akan
    # ditekan lebih dulu tiap pagi, dan pekerjaan hari itu terbaca belakangan.
    ("laporan",    "/laporan",    "Laporan periode", "Rekap per proses dan PDF", None, "▤"),
    ("kabar",      "/kabar",      "Kabar",
     "Pemberitahuan dan catatan terkait", None, "✉"),
    ("audit",      "/audit",      "List audit",     "Semua catatan, bisa disaring",
     MEJA, "↺"),
    # ── DIPINDAH KE BAWAH 29 September 2026 ──
    # Permintaan pemilik: "catat pekerjaan lain posisinya diatas pengaturan
    # saja." Ia memang bukan pekerjaan harian lagi: sejak barang keluar,
    # packing, bekatul, dan pembatalan punya pintunya masing-masing, yang
    # tersisa di katalog ini tinggal QC, pembelian karung, dan pencocokan
    # tiket — hal yang dibuka beberapa kali seminggu, bukan tiap jam.
    #
    # Urutan laci ini URUTAN SEBERAPA SERING, bukan urutan alur kerja:
    # yang paling sering dibuka berdiri paling dekat ibu jari.
    # BUKAN untuk operator selepan. Katalog ini ada karena dulu sebagian
    # pekerjaan tak punya kartu; di Gudang 1 keadaan itu sudah lewat. Dari 13
    # aksi yang diterima operator selepan, 12 memang dikerjakan dari kartu di
    # Antrian tunggu — termasuk "Gabah masuk", yang WAJIB memilih tiket
    # timbang, dan tiap tiket yang belum ditaut sudah berdiri sebagai kartu.
    # Menyisakan katalognya berarti pintu kedua ke pekerjaan yang sudah punya
    # pintu, dan pintu kedua membuat orang ragu pintu mana yang benar.
    #
    # Yang ke-13 adalah "Batalkan input terakhir" — satu-satunya yang tak
    # punya kartu, karena yang dibatalkan bukan benda di gudang melainkan
    # catatan yang baru saja dibuat. Ia dipindahkan ke kaki Antrian tunggu,
    # tempat catatan itu dibuat. Menghapus katalog tanpa memindahkannya
    # berarti tiap salah ketik berubah jadi panggilan telepon ke Admin.
    #
    # Operator polesan menyusul 21 September 2026, atas permintaan pemilik:
    # seluruh penyosohan, tumpukan → silo, dan PK yang menunggu ditempatkan
    # sudah berkartu. Yang tersisa tanpa kartu — packing, bekatul curah,
    # batalkan — ikut ke kaki Antrian tunggu, sama seperti selepan.
    # Subjudulnya ikut dibetulkan 29 September 2026: "Harga" sudah tak ada di
    # Pos Produksi sama sekali, dan "barang keluar" kini punya halamannya
    # sendiri. Subjudul yang menjanjikan pekerjaan yang tak ada di dalamnya
    # membuat orang membuka pintu ini untuk mencarinya.
    ("aksi_lain",  "/aksi-lain",  "Catat pekerjaan lain",
     "QC, pembelian karung, pembatalan", (SUPER, ADMIN), "✎"),
    ("pengaturan", "/pengaturan", "Pengaturan",     "Data diri, sandi, alat", None, "⚙"),
)

#: Judul yang naik ke bilah atas. Diambil dari daftar yang sama supaya nama
#: layar tak pernah berbeda antara menu dan judulnya.
JUDUL = {k: nama for k, _, nama, _, _, _ in TAB}

# Kunci lama dipertahankan untuk judul dan pemakai lama. Hanya pintu sidebar
# yang disatukan; rute dan gerbangnya tetap milik modul asal.
MENU_TERSEMBUNYI = ("aksi_lain", "kabar", "retur", "riwayat_sosoh", "riwayat_giling",
                    "riwayat_pengeringan", "riwayat_transfer", "riwayat_qc", "audit",
                    # Alias ini sudah disatukan di Stok untuk semua peran.
                    # Struktur menu tidak bergantung pada suksesnya lencana;
                    # fallback tidak boleh menghidupkan lima pintu lama.
                    "stok_produk", "stok_produk_jasa", "stok_pk_jasa",
                    "stok_karung", "stok_karung_jasa")


async def jumlah_menunggu(user: User | None) -> int:
    """Berapa hal yang menunggu tindakan orang ini. 0 = lencana disembunyikan.

    Database yang sedang terganggu TIDAK boleh menjatuhkan halaman yang
    sebenarnya bisa tampil tanpa angka ini — bilahnya tetap berguna tanpa
    lencana, dan halaman yang memang butuh database akan gagal pada kuerinya
    sendiri.
    """
    if user is None:
        return 0
    try:
        from app.services import berjalan
        async with SessionLocal() as db:
            return (await berjalan.untuk(db, user)).jumlah_menunggu
    except Exception:
        log.exception("Jumlah pekerjaan menunggu gagal dihitung (bilah tetap tampil)")
        return 0


async def jumlah_keputusan(user: User | None) -> int:
    """Lencana layar Menunggu keputusan.

    Terpisah dari lencana antrean: satu angka untuk dua daftar yang berbeda
    isi akan menagih pekerjaan di layar yang tak memuatnya — dan orang yang
    membuka layar lalu menemukannya kosong berhenti mempercayai lencana.
    """
    if user is None:
        return 0
    try:
        from app.peran import can_see_financials
        from app.services import berjalan
        if not can_see_financials(user):
            return 0
        async with SessionLocal() as db:
            return (await berjalan.untuk(db, user)).jumlah_keputusan
    except Exception:
        log.exception("Jumlah keputusan gagal dihitung (laci tetap tampil)")
        return 0


async def lencana(user: User | None, *, qc_detail: bool = False) -> dict:
    """Kedua lencana laci dari SATU kueri.

    Dipakai layar yang tak punya daftar `Berjalan` di tangannya. Yang sudah
    punya memakai `b.jumlah_menunggu` / `b.jumlah_keputusan` langsung —
    memanggil ini di sana berarti menyusun ulang seluruh daftar untuk kedua
    kalinya hanya demi dua angka.

    Satu fungsi untuk keduanya supaya layar baru tak bisa lupa salah satunya:
    lencana yang hilang di sebagian layar lebih membingungkan daripada
    lencana yang tak pernah ada.
    """
    if user is None:
        return _KOSONG()
    from app.services.navigasi_cache import ambil

    async def baca():
        try:
            from app.services import berjalan
            async with SessionLocal() as db:
                # Detail QC telah melepaskan sesi datanya. Pemeriksaan gudang
                # dalam lencana memakai sesi baca yang sama agar tidak saling
                # menunggu koneksi; predicate dan kuerinya tetap Native.
                import os
                from contextlib import nullcontext
                from app.web.qc_navigasi_sesi import pinjam
                with (pinjam(db, user) if qc_detail and os.environ.get(
                        'PADIFLOW_QC_DETAIL_NAV_SESSION', '1') == '1' else nullcontext()):
                    b = await berjalan.untuk(db, user)
            # Angkanya disusun `Berjalan.lencana()` — satu tempat untuk keempatnya,
            # supaya layar yang memakai jalur ini dan layar yang memegang daftarnya
            # sendiri tak pernah menggambar laci yang berbeda. Operator tak perlu
            # disaring lagi di sini: `untuk()` hanya mengisi `meja` untuk yang boleh
            # melihat uang, jadi kedua angka meja sudah nol dengan sendirinya.
            return b.lencana()
        except Exception:
            log.exception("Lencana gagal dihitung (laci tetap tampil)")
            return _KOSONG()

    return await ambil(user, baca)


def _KOSONG() -> dict:
    """Laci tanpa angka — dipakai saat penggunanya tak ada atau kueri gagal.

    `PINTU_MATI` sengaja KOSONG di sini: kegagalan kueri tak boleh menyembunyikan
    pintu. Pintu yang hilang terbaca sebagai "layarnya sudah tak ada", dan itu
    lebih membingungkan daripada pintu yang dibuka lalu ternyata kosong.
    """
    return {"BARANG_MASUK": 0, "PEKERJAAN": 0, "MENUNGGU": 0, "BERJALAN": 0, "KEPUTUSAN": 0, "MUTU": 0,
            "PRODUK": 0, "KABAR": 0, "KABAR_MERAH": False,
            "MUTU_AKTIF": True, "PINTU_MATI": (),
            # Sub-menu KOSONG saat kuerinya gagal, sama alasannya dengan
            # `PINTU_MATI`: pintu antrean tetap bisa diklik dan tetap membuka
            # halamannya. Sub-menu yang gagal dihitung tak boleh mengurung
            # orang di muka pintu.
            "SUBMENU": {}}
