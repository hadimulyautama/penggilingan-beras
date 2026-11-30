# Satu pembacaan gerak untuk saldo dan label PK

`pk_gudang2` memakai saldo dan metadata gerak dari
`sisa_tumpukan_dan_gerak_banyak`. Keduanya terikat pada daftar intake
berizin yang sama, sesi yang sama, serta filter cermin aktif native yang
sama. Metadata per ID intake berisi jumlah karung dan kg tetap yang sudah
dipindah. Label tidak lagi mengulang SUM karung setelah saldo dihitung.

Ini hasil lokal dari satu pemanggilan, bukan cache baru. Data tidak disimpan
lintas request, sesi, daftar sumber, filter historis, atau perusahaan.
Panggilan berikutnya selalu membaca ulang; flush, commit, rollback dan
pembatalan tetap terlihat pada pembacaan berikutnya. Pembaca histori/as-of
atau yang menyertakan baris batal tidak digabung ke jalur ini.

Kontrak `sisa_tumpukan_banyak` tetap dictionary saldo seperti sebelumnya;
penulis memakai wrapper itu dengan query dan aritmetika native yang sama.
Tidak ada perubahan izin, skema, pembulatan, input, kemasan, transaksi,
atau format API. Tidak ada tulis ulang riwayat dan tidak ada migrasi.

Validasi memeriksa sumber karung, kg tetap, bobot belum diketahui, sumber
kosong, baris batal, perubahan tertunda/rollback, serta pembacaan baru setelah
commit. Parity GET diuji terhadap rilis sebelumnya pada data sintetis yang
sama, dengan waktu SQL, render dan respons dipisahkan. Hasil benchmark lokal
bukan SLA produksi.

Rollback adalah kode rilis sebelumnya, tanpa restore database atau cache
perangkat. Tidak ada bentuk data atau peristiwa baru yang perlu dibaca versi
sebelumnya.
