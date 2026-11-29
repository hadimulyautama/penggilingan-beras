"""Struktur tujuan baca; tidak membawa baris, jumlah, atau hak pelanggan."""
DETAIL = [
    ('penerimaan','Rincian barang masuk','tab_detail','terima', [('ringkasan','Ringkasan'),('tiket','Penimbangan'),('qc','Mutu'),('riwayat','Lokasi & riwayat')], ['Barang','Berat diterima','Sumber angka']),
    ('pengambilan','Rincian pengambilan barang','tab_detail','', [('ringkasan','Ringkasan'),('barang','Barang'),('tiket','Penimbangan'),('riwayat','Riwayat')], ['Barang','Rencana','Jumlah keluar']),
    ('retur','Barang dikembalikan','tab_detail','', [('ringkasan','Ringkasan'),('barang','Barang'),('tiket','Penimbangan'),('riwayat','Riwayat')], ['Barang','Jumlah diterima','Pengambilan asal']),
    ('tiket-retur','Tiket pengembalian',None,None, [], ['Penimbangan','Berat tercatat','Waktu']),
    ('riwayat-giling','Riwayat penggilingan','tab_detail','rhs', [('ringkasan','Ringkasan'),('bahan','Bahan & silo'),('hasil','Hasil & stok'),('qc','Mutu asal'),('riwayat','Riwayat')], ['Jenis hasil','Berat tercatat','Lokasi']),
    ('riwayat-sosoh','Riwayat penyosohan','tab_detail','rhs', [('ringkasan','Ringkasan'),('bahan','Bahan & silo'),('hasil','Hasil'),('qc','Mutu'),('riwayat','Riwayat')], ['Jenis hasil','Berat tercatat','Kemasan']),
    ('riwayat-pengeringan','Riwayat pengeringan','tab_detail','', [('ringkasan','Ringkasan'),('bahan','Bahan'),('pengukuran','Pengukuran'),('riwayat','Riwayat')], ['Waktu','Pengukuran','Sumber']),
    ('riwayat-transfer','Riwayat pemindahan','tab_detail','', [('ringkasan','Ringkasan'),('bahan','Bahan & tujuan'),('riwayat','Riwayat')], ['Bahan','Berat tercatat','Tujuan']),
    ('qc','Pemeriksaan mutu','tab_qc','qc', [('ringkasan','Ringkasan'),('putaran','Pemeriksaan'),('perhitungan','Perhitungan'),('asal','Asal & catatan')], ['Parameter','Hasil pemeriksaan','Waktu']),
    ('qc-beras','Pemeriksaan mutu beras','tab_qc','qc', [('ringkasan','Ringkasan'),('sampel','Sampel & hasil'),('sesi','Sesi & pemetaan'),('asal','Asal & catatan')], ['Sampel','Hasil pemeriksaan','Waktu']),
    ('stok','Rincian barang saya',None,None, [], ['Barang','Stok saat ini','Kemasan','Lokasi']),
    ('dokumen','Dokumen barang',None,None, [], ['Barang','Berat tercatat','Referensi']),
    ('daftar-mutu','Pemeriksaan mutu',None,None, [], ['Kode barang','Pemeriksaan terakhir','Hasil']),
    ('daftar-retur','Barang dikembalikan',None,None, [], ['Kode pengembalian','Tanggal','Status','Berat diterima']),
    ('rekap','Rekap barang',None,None, [], ['Barang masuk','Hasil proses','Sudah diambil']),
    ('audit','Riwayat perubahan',None,None, [], ['Waktu','Catatan','Perubahan']),
]
