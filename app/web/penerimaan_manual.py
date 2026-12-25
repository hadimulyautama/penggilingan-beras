"""Halaman satu penerimaan yang dicatat tanpa tiket. Hanya membaca.

Tidak memakai halaman tiket: di sana tahap, bobot timbang, dan formulir
penerimaannya berasal dari Pos Timbang, yang di sini memang tidak ada.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select

from app.database import SessionLocal
from app.web.security import butuh_akun
from app.web.tampilan import render_laci

router = APIRouter()


@router.get('/barang-masuk/manual/{eid:int}')
async def detail(eid: int, request: Request, akun=Depends(butuh_akun)):
    from app.models.retur_supplier import ReturSupplier
    from app.peran import can_see_financials
    from app.services import barang_masuk as masuk, penerimaan_manual_halaman as svc
    from app.web.api import _is_g2_operator, _is_gabah_operator
    from app.web.layar_pekerjaan import konteks_aman
    from app.web.portal.scope import is_customer_read

    if is_customer_read(request):
        raise HTTPException(403, 'Gunakan daftar penerimaan pada portal pelanggan.')
    if eid > 2**63 - 1:
        raise HTTPException(404, 'Penerimaan manual tidak ditemukan atau sudah dibatalkan.')
    async with SessionLocal() as db:
        t = await svc.satu(db, eid, g1=await _is_gabah_operator(akun.user),
                           g2=await _is_g2_operator(akun.user), user=akun.user)
        if t is None:
            raise HTTPException(404, 'Penerimaan manual tidak ditemukan atau sudah dibatalkan.')
        catatan = t['catatan'][0]
        lokasi, proses, petugas = await masuk.rincian_lokasi(db, t['catatan'])
        qc = await masuk.hasil_qc(db, t['catatan'])
        from app.web.penerimaan_ringkas import lengkapi_catatan
        await lengkapi_catatan(db, t['catatan'])
        retur = (await db.scalars(select(ReturSupplier).where(
            ReturSupplier.penerimaan_peristiwa_id == eid).order_by(ReturSupplier.id.desc()))).all()
    admin = can_see_financials(akun.user)
    response = await render_laci(
        request, 'barang_masuk_manual.html', layar='barang_masuk', t=t, c=catatan, jenis=t['jenis'],
        lokasi=lokasi, proses=proses, petugas=petugas, qc_penerimaan=qc, retur=retur, boleh_audit=admin,
        boleh_retur=admin and catatan['jasa_id'] is None and catatan['status'] != 'ditolak',
        kembali=konteks_aman(request.query_params.get('kembali_kerja')) or '/barang-masuk')
    response.headers['Cache-Control'] = 'private, no-store'
    return response
