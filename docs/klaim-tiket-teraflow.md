# Klaim tiket TeraFlow

Kode: `app/services/klaim_tiket.py` (aturan), `app/services/pemakaian_tiket.py` (satu-satunya jawaban "tiket ini dipakai apa"), `app/services/klien_timbangan.py` (HTTP), tabel `klaim_tiket` (kotak keluar). Kontrak API: `docs/tiket-internal-v1.md` di repo TeraFlow.

| Alur | Klaim sebelum disimpan | Dilaporkan sesudahnya |
|---|---|---|
| Barang Masuk (semua penerimaan bertiket) dan penolakan PK | Ya | Ya |
| Barang Keluar: pilih atau ganti tiket, verifikasi | Ya | Ya |
| Retur pelanggan dan retur supplier | Ya | Ya |
| Siklus muat dan Transfer PK | Tidak: tiketnya dibuat TeraFlow khusus untuk perjalanan itu | Ya |

Transaksi manual dan mode mandiri tidak memakai klaim.

Setiap 10 detik pekerja latar membandingkan `klaim_tiket` dengan pemakaian yang sebenarnya lalu melaporkan bedanya. Jadi tiket lama, tautan yang dilepas, dan pembatalan ikut sampai tanpa kait di tiap layar.

**PadiFlow tidak menulis ke tabel tiket.** Menutup tiket PK yang ditolak dan mengisi pelanggan tiket keluar dititipkan lewat `klaim_tiket.suruh`; TeraFlow yang mengerjakan dan mencatat jejaknya atas nama petugas PadiFlow.

## Cara kerja (`KLAIM_MASUK`)

| Nilai | Perilaku |
|---|---|
| `langsung` (bawaan) | Klaim tidak diajukan lebih dulu. Pemakaiannya dilaporkan sesudah tersimpan. |
| `berdampingan` | Klaim dicoba dan bedanya dicatat sebagai `selisih`. Petugas tidak pernah ditolak karenanya, tetapi bisa menunggu sampai 4 detik bila TeraFlow tidak menjawab. |
| `api` | Tanpa klaim yang sah, catatannya tidak disimpan; petugas diminta mencoba lagi. Sesudah semua laporan sampai dan jumlahnya cocok, TeraFlow mengalihkan penjaga tiketnya ke klaim untuk seterusnya. |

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

Header `X-PadiFlow-Klaim` di `/health`: `cara; selesai; tertunda; macet; selisih; basis-padiflow; sambungan; penjaga; basis-teraflow`. `sambungan=ok` membuktikan alamat dan token cocok. `penjaga=klaim` berarti TeraFlow tidak lagi membaca tabel PadiFlow untuk menjaga tiket. Dua `basis` yang berbeda membuktikan basis datanya terpisah. `macet` berarti lima kali atau lebih gagal disampaikan.

## Menyalakan

1. Rilis TeraFlow, lalu PadiFlow. Keduanya belum mengubah perilaku.
2. Setel token yang sama sebagai `TERAFLOW_INTERNAL_TOKEN` di kedua layanan, dan `TERAFLOW_API_URL` di PadiFlow. Nilainya lewat `--stdin`, tidak dicetak.
3. `KLAIM_MASUK=berdampingan`. Pastikan `sambungan=ok; tertunda=0; macet=0`.
4. `KLAIM_MASUK=api`.

Mundur: kembalikan ke `langsung`. Klaim yang sudah ada tetap dituntaskan pekerja latar, jadi token dan alamatnya jangan dicabut. Bila penjaganya sudah beralih, TeraFlow tetap memakai klaim; pada cara `langsung` ada jeda sampai 10 detik sebelum pemakaian baru diketahuinya.
