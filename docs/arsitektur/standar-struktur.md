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

Urutan pemindahan modul ada di [peta-migrasi.md](peta-migrasi.md).

## Keadaan PadiFlow

| Bagian | Sekarang | Yang tersisa |
|---|---|---|
| `contracts/openapi/`, `tests/`, `deploy/`, `docs/` | Sesuai | — |
| `backend/` | Satu crate berlapis dengan enam program di `src/bin/` | `persistence/pembaca/` masih memuat endpoint dan kueri sekaligus; pisahkan saat diubah |
| `frontend/` | Satu paket; satu titik masuk per layar di `src/app/`, isinya di `src/features/` | `routes/`, `components/`, `api/`, dan `styles/` lahir saat navigasi dan formulir pindah ke React |
| `app/` (Python) | Sebagian besar transaksi | Pindah per modul |
| `migrations/` | Alembic, di akar | Pindah ke `backend/migrations` sesudah Python terakhir hilang |

`hmu_*` adalah paket bersama yang disalin dari repo lain dan tetap di akar.
Sidik keluaran frontend (`frontend/dist.sha256`) diperiksa saat build, dan sidik
sumber Python yang ditiru sebagian pembaca Rust diperiksa saat berjalan. Mengubah
berkasnya harus disertai pembaruan sidik dan uji kesetaraan.
