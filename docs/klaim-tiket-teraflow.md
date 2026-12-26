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

**PadiFlow tidak menulis ke tabel milik TeraFlow.** Perubahan akun pos timbang dari Console dititipkan lewat `perintah_teraflow` (`app/services/salinan/layanan.py`). Menutup tiket PK yang ditolak dan mengisi pelanggan tiket keluar dititipkan lewat `klaim_tiket.suruh`; TeraFlow yang mengerjakan dan mencatat jejaknya atas nama petugas PadiFlow.

## Cara kerja (`KLAIM_MASUK`)

| Nilai | Perilaku |
|---|---|
| `api` | Tanpa klaim yang sah, catatannya tidak disimpan; petugas diminta mencoba lagi. |
| `langsung` (bawaan) | Hanya untuk instalasi yang basis datanya masih satu dengan TeraFlow: klaim tidak diajukan lebih dulu, pemakaiannya dilaporkan sesudah tersimpan. **Sesudah basis datanya terpisah nilai ini diabaikan; klaim selalu wajib.** |

Pengaturannya per layanan. Satu layanan melayani satu perusahaan, jadi berlaku per perusahaan. Mengubahnya menyalakan ulang layanan, tanpa rilis kode.

## Bila ada yang gagal

| Kejadian | Akibat |
|---|---|
| TeraFlow tidak menjawab | Tidak ada stok. Simpan ulang memakai klaim yang sama. |
| Penerimaan gagal sesudah klaim | Klaim dilepas pekerja latar sesudah 2 menit, setelah dipastikan tidak ada catatannya. |
| Konfirmasi "tercatat" atau "lepas" gagal terkirim | Diulang, makin jarang, paling lama tiap jam. |
| Penerimaan dibatalkan | Klaim dilepas; tiketnya langsung bisa dicatat ulang. |

Kunci baris salinan tiket dan indeks unik tetap menjadi penjaga kedua.

## Memantau

Header `X-PadiFlow-Klaim` di `/health`: `cara; selesai; tertunda; macet; selisih; basis-padiflow; sambungan; penjaga; basis-teraflow`. `sambungan=ok` membuktikan alamat dan token cocok. `penjaga=klaim` berarti seluruh pemakaian sudah pernah terbukti sama di kedua sisi. Dua `basis` yang berbeda membuktikan basis datanya terpisah. `macet` berarti lima kali atau lebih gagal disampaikan.

## Menyalakan

1. Rilis TeraFlow, lalu PadiFlow. Keduanya belum mengubah perilaku.
2. Setel token yang sama sebagai `TERAFLOW_INTERNAL_TOKEN` di kedua layanan, dan `TERAFLOW_API_URL` di PadiFlow. Nilainya lewat `--stdin`, tidak dicetak. Di Railway, token di layanan `padiflow` adalah rujukan `${{teraflow.TERAFLOW_INTERNAL_TOKEN}}`.
3. `KLAIM_MASUK=api`. Pastikan `sambungan=ok; tertunda=0; macet=0`.

Sesudah basis datanya terpisah tidak ada jalan mundur ke `langsung`: mencatat dari salinan tanpa klaim bisa memakai tiket yang sudah batal atau sudah dipakai.

## Mengganti nama layanan di Railway

Rujukan `${{nama.VARIABEL}}` memakai nama layanan. Sesudah `timbangan` dan `penggilingan-beras` diganti menjadi `teraflow` dan `padiflow` (26 Desember 2026), tokennya terbaca kosong pada deploy berikutnya: `/health` menyebut `sambungan=belum-disetel-TERAFLOW_INTERNAL_TOKEN` dan penerimaan bertiket tertahan. Server yang sedang berjalan tidak terpengaruh sampai di-deploy, jadi perbaiki semua rujukan lalu deploy ulang setiap layanan yang merujuknya. Alamat `*.up.railway.app` tidak ikut berubah.

Tulisan rujukan yang benar belum tentu terisi: di layar Variables nilainya tampil *empty string* walau tulisannya sudah `${{teraflow...}}`. Hapus variabelnya, buat lagi dengan memilih dari daftar, dan pastikan nilainya terisi sebelum Deploy.
