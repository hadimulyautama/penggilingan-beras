"""Riwayat QC beras memakai cakupan proses yang sama dengan riwayat sosoh."""
from urllib.parse import urlencode
from fastapi import HTTPException
from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import PolishingProcess, SampelQcSosoh
from app.web.qc_sosoh_detail_rust import data_proses, tandai
from app.services.cakupan_fasilitas import batas
from app.web.portal.scope import is_customer_read
from app.web.tampilan import render_laci


async def halaman(request, referensi=None):
    internal=not is_customer_read(request)
    from app.web.paginasi_daftar import ukuran, nomor, metadata
    size=ukuran(request.query_params.get("batas"))
    page=nomor(request.query_params.get("halaman"))
    cari=request.query_params.get("cari", "").strip()[:120] if internal else ""
    lingkup = (PolishingProcess.id.in_(request.state.portal_scope.ids(PolishingProcess))
               if is_customer_read(request) else batas(request.state.akun.user,PolishingProcess))
    from app.web import qc_rust
    qc_data = await qc_rust.baca(request,'beras-hasil-sosoh') if internal and referensi is None else None
    detail_context = None
    async with SessionLocal() as db:
        if internal and referensi is None and qc_data is None:
            # Hanya transaksi baca daftar ini. Count dan baris memakai
            # snapshot sama; opsi koneksi dikembalikan saat sesi ditutup.
            await db.connection(execution_options={"isolation_level":"REPEATABLE READ"})
        if referensi is not None:
            proc = await db.scalar(select(PolishingProcess).where(
                PolishingProcess.kode_proses == referensi, lingkup))
            if proc is None:
                raise HTTPException(404, "Catatan QC proses ini tidak ditemukan.")
            data = await data_proses(request, db, proc)
            if not data["sampel"]:
                raise HTTPException(404, "Catatan QC proses ini tidak ditemukan.")
            detail_context = dict(qc_sosoh=data,
                qc_kode=proc.kode_proses, layar="riwayat_qc",
                kembali_qc=("/riwayat-qc/beras-hasil-sosoh?"+urlencode(dict(batas=ukuran(request.query_params.get("daftar_batas")),halaman=nomor(request.query_params.get("daftar_halaman")),cari=request.query_params.get("daftar_cari", "")[:120],posisi_qc=proc.id))) if internal and request.query_params.get("daftar_halaman") is not None else None,
                proses_href=(f"/riwayat-sosoh/{proc.id}" if proc.status == "selesai" else f"/proses-aktif/sosoh/{proc.kode_proses}"))
        elif qc_data is not None:
            total=qc_data.total;pages=max(1,(total+size-1)//size);page=qc_data.page;rows=qc_data.hasil
        else:
            query=(select(PolishingProcess.id, PolishingProcess.kode_proses, PolishingProcess.status,
                func.count(SampelQcSosoh.id), func.count(SampelQcSosoh.id).filter(SampelQcSosoh.hasil_pada.is_(None), SampelQcSosoh.dibatalkan_pada.is_(None)), func.max(SampelQcSosoh.waktu_sampel).label("terakhir"))
                .join(SampelQcSosoh, SampelQcSosoh.polishing_process_id == PolishingProcess.id)
                .where(lingkup))
            if cari:
                pola='%'+cari.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
                query=query.where(PolishingProcess.kode_proses.ilike(pola,escape='\\'))
            query=query.group_by(PolishingProcess.id)
            total=await db.scalar(select(func.count()).select_from(query.subquery())) if internal else None
            pages=max(1,(total+size-1)//size) if internal else 1
            page=min(page,pages)
            rows=(await db.execute(query.order_by(func.max(SampelQcSosoh.waktu_sampel).desc(), PolishingProcess.id.desc())
                .limit(size if internal else 200).offset((page-1)*size if internal else 0))).all()
    # Navigation rendering opens its own read sessions. Release the detail
    # connection first so parallel GETs cannot exhaust the same Native pool.
    if detail_context is not None:
        return tandai(await render_laci(request, "qc_sosoh_riwayat.html", **detail_context), request)
    path='/riwayat-qc/beras-hasil-sosoh'
    def href(**changes):
        q={k:v for k,v in request.query_params.items() if k not in ('buka','nilai','posisi_qc')}
        q.update(batas=size,cari=cari);q.update(changes)
        return path+'?'+urlencode(q)
    def detail(pid,kode):
        return path+'/'+kode+('?' + urlencode(dict(daftar_batas=size,daftar_halaman=page,daftar_cari=cari)) if internal else '')
    return qc_rust.tandai(await render_laci(request, "qc_sosoh_riwayat.html", layar="riwayat_qc",
        proses_qc=[dict(id=pid,kode=kode,status=status,jumlah=n,menunggu=m,urutan=stamp.isoformat()+'|'+str(pid).zfill(20)) for pid,kode,status,n,m,stamp in rows],
        DL=metadata(request) if internal else None, dl_size=size,dl_page=page,dl_total=total,dl_pages=pages,dl_cari=cari,dl_href=href,qc_detail_href=detail),qc_data,enabled=internal)
