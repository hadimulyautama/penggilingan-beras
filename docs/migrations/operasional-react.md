# Pengaturan Operasional: irisan presentasi
Basis: PadiFlow #194, 53e669f742b1dd1e1eb5e442b64233dfa3a2394b.

## Cakupan
Dua halaman Pengaturan Operasional: Sebab berhenti proses dan Pencatatan mutu / QC (termasuk target kadar air umum). Formulir menggunakan label, kelas CSS, URL, CSRF, jenis input, urutan, dan handler yang sama. Frontend tidak menghitung target atau mengganti daftar sebab. Nilai dan izin tetap berasal dari server.

## Batas lapisan
Frontend React/TypeScript dibangun mandiri. Kontrak operasional-view.v1 adalah DTO presentasi pada carrier HTML legacy, bukan endpoint REST baru atau klaim backend Rust selesai. GET/pembaca serta kelima belas handler POST dalam pengaturan.py masih Native; writer setelan_pabrik, transaksi/audit dan otorisasi tidak dipindah pada irisan ini. API REST/JSON OpenAPI 3.1 serta pembaca Rust adalah tahap arsitektur berikut, tanpa penulis paralel.
Fasilitas #194 dan kontrak integrasi antar-aplikasi tidak berubah.

## Pemulihan dan draf
Native HTML selalu dirender. Flag PADIFLOW_OPERASIONAL_REACT default 0. Tanpa JavaScript, DTO tidak sah, kesalahan render, atau formulir sudah diedit/difokuskan/dibuka sebelum modul dimuat, formulir Native dipertahankan. Tidak ada fetch/POST/retry otomatis pada modul ini. Formulir tetap mengirim browser POST ke handler kanonis.

## Bukti dan gerbang
Build/typecheck dan dependency fisik terpin digunakan untuk mencegah komentar jalur symlink masuk artefak. Lisensi tersalin dari dependency yang sama.
Uji komponen membandingkan template Native rilis dengan React pada 390/1280, seluruh I/O diintersepsi. Hasil komponen bukan bukti login, isolasi database, writer, atau aplikasi native.
Aktivasi/rilis menunggu pembuktian alur aplikasi yang diwajibkan, pemulihan, image exact, review dan jalur resmi. Jangan membuat database baru atau memakai fixture/transaksi produksi untuk menutup gerbang tersebut.

