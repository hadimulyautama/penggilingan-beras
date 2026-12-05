"""Pemilih kiriman baca-saja; token, saldo dan editor dibaca setelah memilih.

Satu kiriman tidak dipecah antarhalaman. Saringan nama menentukan kelompok
melalui anggotanya, sedangkan ringkasan tetap menyebut seluruh penerimanya.
Tidak memanggil pembaca stok atau mengambil kunci transaksi pengeluaran.
"""
from math import ceil
from urllib.parse import urlencode
from sqlalchemy import select,func,case,or_
from app.models import OutgoingRecord,KirimanKeluar
from app.web.paginasi_daftar import ukuran,nomor,metadata

async def baca(db,request):
    size=ukuran(request.query_params.get('batas'));page=nomor(request.query_params.get('halaman'))
    cari=request.query_params.get('cari','').strip()[:120]
    q=select(OutgoingRecord.id,OutgoingRecord.kiriman_id).where(OutgoingRecord.status.in_(('perintah','dimuat')))
    if cari:
        pola='%'+cari.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
        cocok_nama=select(OutgoingRecord.id,OutgoingRecord.kiriman_id).where(or_(
            *(c.ilike(pola,escape='\\') for c in (OutgoingRecord.kode,OutgoingRecord.nama_pembeli,OutgoingRecord.no_polisi)),
            OutgoingRecord.kiriman_id.in_(select(KirimanKeluar.id).where(KirimanKeluar.no_polisi.ilike(pola,escape='\\'))))).subquery()
        # Nama pada kartu tetap dapat ditemukan walau penerima itu sudah
        # selesai/batal dan penerima lain dalam kiriman masih perlu dimuat.
        # ID wakil serta urutan tetap berasal dari anggota aktif terbaru.
        q=q.where(or_(OutgoingRecord.kiriman_id.in_(select(cocok_nama.c.kiriman_id)),
                      OutgoingRecord.id.in_(select(cocok_nama.c.id))))
    cocok=q.subquery()
    kelompok=select(func.max(cocok.c.id).label('id')).group_by(cocok.c.kiriman_id,case((cocok.c.kiriman_id.is_(None),cocok.c.id),else_=None)).subquery()
    total=await db.scalar(select(func.count()).select_from(kelompok))
    pages=max(1,ceil(total/size));page=min(page,pages)
    # LIMIT berada sebelum pengayaan. Hanya identitas dan label pemilihan,
    # tanpa OutgoingItem, dasar pemeriksaan, bobot atau relasi stok.
    wakil=list((await db.execute(select(OutgoingRecord.id,OutgoingRecord.kiriman_id,OutgoingRecord.no_polisi).where(OutgoingRecord.id.in_(select(kelompok.c.id).order_by(kelompok.c.id.desc()).limit(size).offset((page-1)*size))).order_by(OutgoingRecord.id.desc()))).mappings())
    kiriman=[r.kiriman_id for r in wakil if r.kiriman_id]
    sendiri=[r.id for r in wakil if not r.kiriman_id]
    anggota=[]
    if wakil:
        anggota=list((await db.execute(select(OutgoingRecord.id,OutgoingRecord.kiriman_id,OutgoingRecord.kode,OutgoingRecord.nama_pembeli,OutgoingRecord.status).where(or_(OutgoingRecord.kiriman_id.in_(kiriman),OutgoingRecord.id.in_(sendiri))).order_by(OutgoingRecord.id))).mappings())
    rows=[]
    for rec in wakil:
        members=[m for m in anggota if (m.kiriman_id==rec.kiriman_id if rec.kiriman_id else m.id==rec.id)]
        aktif=[m for m in members if m.status!='batal']
        status='Sedang dimuat' if any(m.status=='perintah' for m in aktif) else 'Selesai muat · menunggu verifikasi' if any(m.status=='dimuat' for m in aktif) else 'Terverifikasi' if aktif else 'Dibatalkan'
        target={'perintah':rec.id}
        if request.query_params.get('kembali_kerja'):
            target['kembali_kerja']=request.query_params['kembali_kerja']
        rows.append(dict(id=rec.id,plat=rec.no_polisi,status=status,pelanggan=members,alamat='/muatan?'+urlencode(target)))
    def href(**kw):
        params=dict(request.query_params);params.pop('halaman',None);params.pop('posisi_qc',None)
        params.update(batas=size,cari=cari);params.update(kw)
        return '/muatan?'+urlencode(params)
    return dict(rows=rows,cari=cari,dl_size=size,dl_page=page,dl_total=total,dl_pages=pages,dl_href=href,dl_label='kiriman',dl_nav_label='Halaman daftar kiriman',**metadata(request))
