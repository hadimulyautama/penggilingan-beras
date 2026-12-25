"""Penyajian pencarian eksplisit; izin dan tindakan tetap dari layanan lama."""
import logging
from urllib.parse import urlencode
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from hmu_identitas.produk import ProdukDitolak
from app.database import SessionLocal
from app.services import barang_masuk_daftar, berjalan
from app.web.tampilan import render

log = logging.getLogger(__name__)


async def halaman(request, akun):
    from app.web.layar_pekerjaan import tautan
    from app.services.kelompok_kerja import JENIS_BARANG
    from app.web.api import _is_g1_operator, _is_g2_operator, _is_gabah_operator
    from app.peran import can_see_financials
    from app.models import Pelanggan
    from app.web.barang_masuk_bertahap import parameter, metadata, selesai
    p = parameter(request)
    status,jenis,pemilik,gudang,pid,cari,pemasok = (p[k] for k in ('status','jenis','pemilik','gudang','pid','cari','pemasok'))
    pelanggan_saring=''
    gagal=False;b=None;nav={};antrean=None;mode=None
    try:
        async with SessionLocal() as db:
            from app.web.barang_masuk_mode import terintegrasi
            mode=await terintegrasi(db)
            if mode:
                b=await berjalan.untuk(db,akun.user)
                nav=b.lencana()
            else:
                # Existing shell permission/menu resolver does not read ticket
                # queues. Counts not read must remain unknown, never zero.
                from app.web.halaman_bertahap import konteks_kerangka
                nav=await konteks_kerangka(request,akun)
                for key in ('MENUNGGU','BERJALAN','BARANG_MASUK','PEKERJAAN','KEPUTUSAN','MUTU','PRODUK','KABAR'):
                    nav[key]=None
            if pid:
                pelanggan_saring=await db.scalar(select(Pelanggan.nama_pelanggan).where(Pelanggan.id==pid)) or 'Pelanggan tidak ditemukan'
            akses=dict(g1=await _is_gabah_operator(akun.user),g2=await _is_g2_operator(akun.user),admin=can_see_financials(akun.user))
            pilihan=dict(jenis=jenis,pemilik=pemilik,gudang=gudang,pid=pid,cari=cari,pemasok=pemasok,user=akun.user,batas=request.query_params.get('batas'))
            lama_menunggu=request.query_params.get('status',request.query_params.get('tab'))=='belum'
            halaman=request.query_params.get('halaman_diterima','1') if lama_menunggu else request.query_params.get('halaman','1')
            d=await barang_masuk_daftar.daftar(db,**akses,**pilihan,status='diterima',halaman=halaman,hitung_menunggu=False)
            if mode:
                antrean=await barang_masuk_daftar.daftar(db,**akses,**pilihan,status='belum',
                    halaman=request.query_params.get('halaman_menunggu',request.query_params.get('halaman','1') if lama_menunggu else '1'))
                d['nama_saring']=sorted(set(d['nama_saring'])|set(antrean['nama_saring']))
    except (SQLAlchemyError, ProdukDitolak, RuntimeError):
        log.exception('Pembacaan daftar Barang Masuk gagal')
        gagal=True
        d=dict(menunggu=[],riwayat=[],meta_tiket={},nama_saring=[],jumlah=None,
               total_belum=None,total_diterima=None,halaman=1,halaman_akhir=1,
               batas=barang_masuk_daftar.ukuran_diterima(request.query_params.get('batas')))
    q={k:v for k,v in request.query_params.items() if k not in ('buka','nilai','posisi_tiket')}
    if request.query_params.get('status',request.query_params.get('tab'))=='belum':
        q['halaman_menunggu']=request.query_params.get('halaman_menunggu',request.query_params.get('halaman','1'))
        q['halaman']=request.query_params.get('halaman_diterima','1')
    q.pop('tab',None);q.pop('halaman_diterima',None)
    q.update(status=status,cari=cari)
    konteks='/barang-masuk?'+urlencode(q)
    def detail(tid):
        kembali=konteks+('&' if '?' in konteks else '?')+'posisi_tiket='+str(tid)
        alamat='/barang-masuk/'+(str(tid) if tid>0 else 'manual/'+str(-tid))
        return alamat+'?'+urlencode(dict(kembali_kerja=kembali))
    from app.web.barang_masuk_detail_bertahap import katalog
    # Gunakan hanya hasil halaman yang telah digate reader native. Tiket
    # produk tanpa sumber aktif bisa beralih menjadi arsip: jangan ditebak.
    targets=[detail(t['id']) for t in d['riwayat'] if not t.get('historis') and not t.get('manual')]
    if antrean:
        targets += [detail(v['id']) for v in antrean['meta_tiket'].values() if v.get('jenis') in {'gabah_basah','gabah_kering','pk'}]
    catalog = await katalog(request, akun, targets[:100], navigasi=nav) if nav and not gagal else None
    def href(**changes):
        values={**q,**changes}
        return '/barang-masuk?'+urlencode({k:v for k,v in values.items() if v is not None and v!=''})
    # Satu pembaca/satu template untuk navigasi biasa maupun permintaan Cari.
    response = render(request,'barang_masuk_pencarian.html',status_code=503 if gagal else 200,
        layar='barang_masuk',status=status,jenis=jenis,pemilik=pemilik,gudang=gudang,
        jenis_barang=JENIS_BARANG,cari=cari,pemasok=pemasok,gagal=gagal,pelanggan_saring=pelanggan_saring,
        detail_tiket=detail,detail_penerimaan={k:detail(v['id']) for k,v in (antrean['meta_tiket'] if antrean else {}).items()},
        href=href,lama=berjalan._lama,buka='',nilai='', BM_SATU_HALAMAN=True, bm_query=q, antrean=antrean, mode_integrasi=mode,
        detail_catalog=catalog,**d,**metadata(request,akun),**nav)
    return selesai(response,gagal)
