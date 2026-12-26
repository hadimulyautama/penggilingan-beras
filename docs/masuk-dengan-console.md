# Masuk dengan Console

PadiFlow menerima akun Console HMU sebagai jalan masuk kedua. Login lama tetap
ada. Console menjawab siapa orangnya dan apakah aksesnya berlaku; akun, peran,
gudang, dan izin pekerjaan tetap milik PadiFlow, dan catatan tetap tersimpan
atas akun PadiFlow yang sama.

## Alur

1. `/masuk/console` membuat `state` dan verifier PKCE (kuki HttpOnly bertanda
   tangan, 10 menit), lalu mengantar ke Console.
2. Console memeriksa kata sandi dan pemetaan, lalu kembali ke
   `/masuk/console/kembali` dengan kode sekali pakai berumur 60 detik.
3. Server PadiFlow menukar kode itu dengan kunci antar-server. Jawabannya
   memuat nomor akun PadiFlow (`external_subject`) dan perusahaannya.
4. Akun lokal, orangnya, produk, dan pintu diperiksa seperti login biasa, baru
   sesi PadiFlow diterbitkan.

Akun dihubungkan pemilik di Console → Akun aplikasi. Nama, username, dan email
tidak pernah dicocokkan otomatis, dan kata sandi PadiFlow tidak pernah dikirim.

## Aturan sesi

| Kejadian | Akibat pada sesi yang lahir dari Console |
| --- | --- |
| Pemetaan dilepas, izin/keanggotaan dicabut, akun atau perusahaan dinonaktifkan | Berhenti paling lama 5 menit kemudian |
| Kata sandi Console diganti lewat tautan aktivasi | Berhenti paling lama 5 menit kemudian |
| Akun PadiFlow dinonaktifkan, keluar dari semua perangkat | Berhenti saat itu juga |
| Console tidak terjangkau | Sesi berjalan terus; masuk baru lewat Console tertahan |
| Umur sesi habis | Sama dengan login biasa menurut jenis perangkat |

Pemeriksaannya di middleware `periksa_sesi_console`. Login lama tidak pernah
bertanya ke Console. Setiap yang memperbarui token sesi harus meneruskan
`klaim_console(request)`; tanpa itu sesinya lepas dari pencabutan.

Mencabut akses Console tidak menonaktifkan login PadiFlow. Untuk orang yang
keluar dari perusahaan, akun PadiFlow-nya tetap harus dinonaktifkan.

## Konfigurasi

- `CONSOLE_MASUK_URL`: asal Console, tanpa path.
- `CONSOLE_MASUK_SECRET`: minimal 32 karakter, sama dengan
  `CONSOLE_PADIFLOW_CLIENT_SECRET` di Console. Isi lewat stdin, jangan dicetak.

Salah satu kosong berarti tombolnya hilang dan API pemetaan menjawab 503. Ini
juga cara mundur tercepat: kosongkan `CONSOLE_MASUK_URL`. Sesi yang sudah ada
tidak terputus; bila aksesnya harus ikut berhenti, naikkan versi token akunnya.

Kontrak: `contracts/openapi/console-akun-v2.json` (dilayani PadiFlow) dan
`console-identity-v2.json` di repo website (dilayani Console). Tidak ada
migrasi. Uji: `tests/pg/test_masuk_console.py`; ujung ke ujung di repo website,
`tests/qa_console_app_login.py`.
