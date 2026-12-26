# Frontend PadiFlow

React dan TypeScript, satu paket. `src/app/` berisi satu titik masuk per layar;
isinya di `src/features/` menurut domain. Halaman server tetap menggambar HTML
lebih dulu dan memegang izin, validasi, dan penyimpanan. Tanpa JavaScript,
halaman itu tetap bisa dipakai.

| Titik masuk | Keluaran | Halaman |
|---|---|---|
| `fasilitas.tsx` | `fasilitas-react.js` | Pengaturan fasilitas, mesin, jenis proses |
| `operasional.tsx` | `operasional-react.js` | Pengaturan sebab berhenti dan mutu |
| `integration-settings.tsx` | `integration-settings.js` | Pengaturan integrasi |
| `riwayat-nav.tsx` | `riwayat-nav.js` | Navigasi Riwayat, jeda, rincian QC |

```bash
npm ci --ignore-scripts && npm run build && npm test
```

`dist/` tidak disimpan di git; Dockerfile membangunnya. `dist.sha256` mencatat
sidik keluaran yang sudah diperiksa, dan build image berhenti bila berbeda.
Sesudah mengubah tampilan, perbarui berkas itu dari folder `dist/`:

```bash
sha256sum *.js THIRD-PARTY-LICENSES.txt > ../dist.sha256
```

Sakelar per layar: `PADIFLOW_FASILITAS_REACT`, `PADIFLOW_OPERASIONAL_REACT`,
`PADIFLOW_QC_SOSOH_REACT`, `PADIFLOW_QC_GABAH_KERING_REACT`,
`PADIFLOW_RIWAYAT_REACT`. Nilai 0 mengembalikan tampilan server.
