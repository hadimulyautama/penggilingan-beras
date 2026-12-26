# Standar struktur repo HMU

Keputusan pemilik, 26 Desember 2026. Berlaku untuk semua aplikasi HMU.

```
app-repository/
├── frontend/
│   ├── src/
│   │   ├── app/          # shell, provider, bootstrap
│   │   ├── routes/       # rute dan navigasi
│   │   ├── features/     # fungsi per domain
│   │   ├── components/   # komponen UI reusable
│   │   ├── api/          # client dan generated types
│   │   └── styles/       # token desain, tema, layout
│   └── package-lock.json
├── backend/
│   ├── src/
│   │   ├── bootstrap/
│   │   ├── config/
│   │   ├── presentation/   # endpoints/ controllers/ middleware/
│   │   ├── business/       # models/ ports/ use_cases/ services/
│   │   └── persistence/    # repositories/ dao/
│   ├── migrations/
│   └── Cargo.lock
├── contracts/openapi/
├── tests/
├── deploy/
└── docs/
```

Aturan yang ikut standar ini: tampilan tidak memutuskan aturan atau menyentuh
basis data; `presentation` hanya HTTP; aturan di `business`; SQL hanya di
`persistence`; antaraplikasi lewat kontrak di `contracts/openapi`. Kode Python di
`app/` tetap satu-satunya penulis sampai modulnya terbukti di Rust. Yang pindah
satu modul utuh, lalu versi lamanya dihapus pada rilis berikutnya, bukan dua
penulis berdampingan.

## Keadaan PadiFlow

| Bagian | Sekarang | Yang tersisa |
|---|---|---|
| `contracts/openapi/`, `tests/`, `deploy/`, `docs/` | Sesuai | — |
| `backend/src/` | Berlapis untuk QC dan jeda | `rust-reader/` dan dua crate di `backend/modules/` digabung menjadi satu crate |
| `frontend/` | Empat paket terpisah: `fasilitas`, `operasional`, `integration-settings`, `riwayat-navigasi` | Digabung menjadi satu `frontend/src` seperti TeraFlow |
| `app/` (Python) | Sebagian besar transaksi | Pindah per modul |
| `migrations/` | Alembic, di akar | Pindah ke `backend/migrations` bersama migrasi Rust |

`hmu_*` adalah paket bersama yang disalin dari repo lain dan tetap di akar.
Sidik keluaran frontend dan sidik sumber sebagian pembaca Rust diperiksa saat
build atau saat berjalan, jadi memindahkan berkasnya harus disertai pembaruan
sidik dan uji kesetaraan.
