# Masuk ke PadiFlow diperiksa Console

Orang masuk di halaman PadiFlow seperti biasa. Server PadiFlow bertanya ke
Console: kata sandinya benar? orang ini masih boleh masuk? Akun, peran, gudang,
dan izin pekerjaan tetap milik PadiFlow, dan catatan tetap tersimpan atas akun
PadiFlow yang sama. Tidak ada tombol atau halaman Console bagi karyawan.

Akun dihubungkan pemilik di Console → Akun aplikasi. Nama, username, dan email
tidak pernah dicocokkan otomatis.

## Siapa yang memeriksa kata sandi

| Keadaan akun | Yang berlaku |
| --- | --- |
| Terhubung, sandinya sudah di Console | Console |
| Terhubung, Console belum punya sandinya | Hash PadiFlow; kalau benar, langsung didaftarkan |
| Belum pernah dihubungkan | Hash PadiFlow |
| Aksesnya dicabut, atau dilepas dari Console | Ditolak |
| Sandinya baru berubah di PadiFlow | Hash PadiFlow; Console menyusul saat login itu |
| Console tidak terjangkau | Hash PadiFlow, sampai Console pulih |

"Didaftarkan" berarti Console membuat hash-nya sendiri dari sandi yang baru
diketik dan terbukti benar. Hash PadiFlow tidak pernah dikirim. Sandi awal dari
Super Admin tidak didaftarkan; penggantinya yang didaftarkan.

"Baru berubah di PadiFlow" dikenali dari sidik di `setelan_pabrik`
(`sandi_console:<nomor akun>`), yaitu sidik hash lokal yang terakhir disamakan.
Ini mencakup setel ulang oleh Super Admin, ganti sandi dari TeraFlow, dan tautan
pemulihan, tanpa masing-masing harus memberi tahu Console.

TeraFlow bertanya ke Console sendiri, tetapi sidiknya tetap satu dan disimpan di
sini: TeraFlow membacanya lewat `GET /internal/akun/{id}/sandi-console` dan
mencatat penyamaan lewat `POST` di alamat yang sama.

Sidik hanya ditulis sesudah Console menerima sandinya. Penyamaan yang gagal
tidak mengubah apa pun.

Pemilik Console selalu memakai sandi Console miliknya (sidiknya berawalan
`console:`). PadiFlow menolak menyetel ulang sandi itu, lewat Pengguna maupun
tautan pemulihan; menggantinya dari halaman Ganti sandi memerlukan sandi lamanya.
Saat Console mati, sandi lokalnya hanya berlaku selama belum diubah. Untuk akun
yang belum bersidik, setel ulang dan login dengan sandi awal menunggu Console pulih.

## Aturan sesi

| Kejadian | Akibat |
| --- | --- |
| Dilepas, izin/keanggotaan dicabut, akun atau perusahaan Console nonaktif | Sesi berhenti paling lama 5 menit kemudian |
| Kata sandi diganti | Sesi lain berhenti saat itu di PadiFlow |
| Akun PadiFlow dinonaktifkan, keluar dari semua perangkat | Berhenti saat itu juga |
| Console tidak terjangkau | Sesi berjalan terus, diperiksa lagi saat Console pulih |

Pemeriksaannya di middleware `periksa_sesi_console`, untuk semua sesi. Yang
memperbarui token sesi harus meneruskan `klaim_console(request)`.

Batas yang diterima selama peralihan: akses yang dicabut persis saat Console mati
masih bisa dipakai masuk sampai Console pulih.

## Konfigurasi

- `CONSOLE_MASUK_URL`: asal Console, tanpa path.
- `KONTAK_PEMILIK`: isi `console` untuk memindahkan kepemilikan supplier dan pelanggan ke
  modul Kontak di Console. Pindahnya sekali jalan; syarat dan cara kembalinya ada di
  `docs/memasang-kontak.md` pada repo website. Kosong berarti PadiFlow tetap pemiliknya.
- `CONSOLE_MASUK_SECRET`: minimal 32 karakter, sama dengan
  `CONSOLE_PADIFLOW_CLIENT_SECRET` di Console. Isi lewat stdin, jangan dicetak.

Mengosongkan salah satunya mengembalikan login ke hash PadiFlow saja, dan API
pemetaan menjawab 503. Pencabutan di Console lalu TIDAK berlaku: sebelum
mengosongkan atau mundur ke versi lama, nonaktifkan dulu di PadiFlow akun yang
aksesnya sudah dicabut di Console.

Kode: `app/services/masuk_akun.py` (aturan) dan `masuk_console.py` (hubungan
antar-server). Kontrak: `contracts/openapi/console-akun-v2.json` (dilayani
PadiFlow) dan `console-identity-v2.json` di repo website (dilayani Console).
Tidak ada migrasi. Uji: `tests/pg/test_masuk_console.py`; ujung ke ujung di repo
website, `tests/qa_console_app_login.py`.
