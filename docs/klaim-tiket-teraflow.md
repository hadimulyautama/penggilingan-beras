# Klaim tiket TeraFlow untuk Barang Masuk

Tahap 3 pemisahan database. Kode: `app/services/klaim_tiket.py` (aturan), `app/services/klien_timbangan.py` (HTTP), tabel `klaim_tiket` (kotak keluar). Kontrak API: `docs/tiket-internal-v1.md` di repo TeraFlow.

Berlaku untuk semua penerimaan bertiket: gabah, PK luar, beras, broken, hasil samping, titipan, dan penolakan PK. Semuanya lewat `kunci_tiket_untuk_ditaut`. Penerimaan manual dan mode mandiri tidak memakai klaim.

## Cara kerja (`KLAIM_MASUK`)

| Nilai | Perilaku |
|---|---|
| `langsung` (bawaan) | Seperti sebelumnya. TeraFlow tidak dipanggil. |
| `berdampingan` | Klaim dicoba dan bedanya dicatat sebagai `selisih`. Petugas tidak pernah ditolak karenanya, tetapi bisa menunggu sampai 4 detik bila TeraFlow tidak menjawab. |
| `api` | Tanpa klaim yang sah, penerimaan tidak disimpan; petugas diminta mencoba lagi. |

Pengaturannya per layanan. Satu layanan melayani satu perusahaan, jadi berlaku per perusahaan. Mengubahnya menyalakan ulang layanan, tanpa rilis kode.

## Bila ada yang gagal

| Kejadian | Akibat |
|---|---|
| TeraFlow tidak menjawab | Tidak ada stok. Simpan ulang memakai klaim yang sama. |
| Penerimaan gagal sesudah klaim | Klaim dilepas pekerja latar sesudah 2 menit, setelah dipastikan tidak ada catatannya. |
| Konfirmasi "tercatat" atau "lepas" gagal terkirim | Diulang, makin jarang, paling lama tiap jam. |
| Penerimaan dibatalkan | Klaim dilepas; tiketnya langsung bisa dicatat ulang. |

Kunci baris tiket dan indeks unik lama tetap menjadi penjaga kedua.

## Memantau

Header `X-PadiFlow-Klaim` di `/health`: `cara; selesai; tertunda; macet; selisih`. `macet` berarti lima kali atau lebih gagal disampaikan. Selama klaim dipegang tetapi penerimaannya belum tersimpan, atau pembatalannya belum sampai, pemantau TeraFlow bisa mencatat selisih sesaat.

## Menyalakan

1. Rilis TeraFlow, lalu PadiFlow. Keduanya belum mengubah perilaku.
2. Setel token yang sama sebagai `TERAFLOW_INTERNAL_TOKEN` di kedua layanan, dan `TERAFLOW_API_URL` di PadiFlow. Nilainya lewat `--stdin`, tidak dicetak.
3. `KLAIM_MASUK=berdampingan`. Amati sampai `selisih=0; macet=0` dengan penerimaan nyata dari setiap jenis.
4. `KLAIM_MASUK=api`.

Mundur: kembalikan ke `langsung`. Klaim yang sudah ada tetap dituntaskan pekerja latar, jadi token dan alamatnya jangan dicabut.
