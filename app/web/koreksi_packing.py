"""Form native: baca -> periksa -> konfirmasi -> satu commit -> redirect."""
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from app.models import Peristiwa
from app.database import SessionLocal
from app.web.security import butuh_akun
from app.web.koreksi_pengiriman import pekerja
from app.web.tampilan import render_laci
from app.services import koreksi_packing as svc
from app.services.koreksi_pengiriman import cap

router = APIRouter()


async def tampil(request, akun, ident, *, form=None, plan=None, error=None, status=200):
    async with SessionLocal() as db:
        data = await svc.data(db, ident, akun.user)
        receipt = None
        claim = request.query_params.get('tersimpan')
        if claim:
            if not claim.isdigit(): raise HTTPException(404, 'Bukti operasi tidak ditemukan.')
            receipt = await db.scalar(select(Peristiwa).where(Peristiwa.id == int(claim),
                Peristiwa.jenis == svc.KOREKSI, Peristiwa.pelaku_id == akun.user.id,
                Peristiwa.muatan['stok_id'].as_integer() == ident))
            if not receipt: raise HTTPException(404, 'Bukti operasi tidak ditemukan.')
    response = await render_laci(request, 'koreksi_packing.html', **data,
        ident=ident, receipt=receipt, actor_id=akun.user.id, form=form or {'aksi':'ubah', 'jumlah':str(data['stok'].berat_total_kg if data['stok'].curah_kemas_ulang else data['stok'].jumlah_karung),
            'alasan':'', 'kunci':uuid4().hex}, plan=plan, dasar=cap(plan) if plan else '',
        pesan_gagal=error, kembali=f'/koreksi-catatan/packing/{ident}')
    response.status_code = status
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@router.get('/koreksi-catatan/packing/{ident:int}/koreksi')
async def halaman(ident:int, request:Request, akun=Depends(butuh_akun)):
    pekerja(request)
    try: return await tampil(request, akun, ident)
    except PermissionError as e: raise HTTPException(403, str(e)) from e
    except ValueError as e: raise HTTPException(404, str(e)) from e


async def tindakan(ident, request, akun, simpan):
    pekerja(request)
    form = dict(await request.form())
    allowed = {'_csrf','aksi','jumlah','alasan','kunci','dasar','konfirmasi'}
    try:
        if set(form)-allowed: raise ValueError('Kolom permintaan tidak dikenal.')
        req = {k:form.get(k,'') for k in ('aksi','jumlah','alasan')}
        async with SessionLocal() as db:
            if simpan:
                if form.get('konfirmasi') != 'ya': raise ValueError('Konfirmasi dampak wajib diisi.')
                event = await svc.simpan(db, ident, akun.user, req, dasar=form.get('dasar',''), kunci=form.get('kunci',''))
                await db.commit()
                return RedirectResponse(f'/koreksi-catatan/packing/{ident}/koreksi?tersimpan={event.id}', status_code=303)
            plan = await svc.rencana(db, ident, akun.user, req)
        return await tampil(request, akun, ident, form=form, plan=plan)
    except PermissionError as e: raise HTTPException(403, str(e)) from e
    except ValueError as e:
        try: return await tampil(request, akun, ident, form=form, error=str(e), status=422)
        except ValueError as missing: raise HTTPException(404, str(missing)) from missing
    except DBAPIError as e:
        # No automatic retry: browser can resend the exact confirmed key; the
        # service returns the already committed receipt if the reply was lost.
        raise HTTPException(503, 'Status simpan belum pasti. Buka ulang rincian untuk memeriksa riwayat; jangan membuat kiriman baru sebelum hasilnya jelas.') from e


@router.post('/koreksi-catatan/packing/{ident:int}/periksa')
async def periksa(ident:int, request:Request, akun=Depends(butuh_akun)):
    return await tindakan(ident, request, akun, False)


@router.post('/koreksi-catatan/packing/{ident:int}/simpan')
async def simpan(ident:int, request:Request, akun=Depends(butuh_akun)):
    return await tindakan(ident, request, akun, True)
