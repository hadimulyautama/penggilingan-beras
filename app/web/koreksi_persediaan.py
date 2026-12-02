"""Editor native persediaan: periksa tanpa tulis, konfirmasi, commit, receipt."""
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from app.database import SessionLocal
from app.models import Peristiwa
from app.web.security import butuh_akun
from app.web.koreksi_pengiriman import pekerja
from app.web.tampilan import render_laci
from app.services import koreksi_pembelian_karung, koreksi_kemas_ulang, koreksi_retur_pelanggan
from app.services.koreksi_pengiriman import cap

router = APIRouter()
LAYANAN = {'pembelian-karung':koreksi_pembelian_karung, 'kemas-ulang':koreksi_kemas_ulang,
    'retur-pelanggan':koreksi_retur_pelanggan}


def layanan(jenis):
    if jenis not in LAYANAN: raise HTTPException(404, 'Jenis koreksi tidak ditemukan.')
    return LAYANAN[jenis]


async def tampil(request, akun, jenis, ident, *, form=None, plan=None, error=None, status=200):
    svc = layanan(jenis)
    async with SessionLocal() as db:
        data = await svc.data(db, ident, akun.user)
        receipt = None
        claim = request.query_params.get('tersimpan')
        if claim:
            if not claim.isdigit(): raise HTTPException(404, 'Bukti operasi tidak ditemukan.')
            receipt = await db.scalar(select(Peristiwa).where(Peristiwa.id == int(claim),
                Peristiwa.jenis == svc.JENIS, Peristiwa.pelaku_id == akun.user.id,
                Peristiwa.muatan['ident'].as_integer() == ident))
            if receipt is None: raise HTTPException(404, 'Bukti operasi tidak ditemukan.')
    form = form or dict(aksi='ubah', alasan='', kunci=uuid4().hex, **data['values'])
    response = await render_laci(request, 'koreksi_persediaan.html', **data,
        jenis=jenis, ident=ident, form=form, plan=plan, receipt=receipt,
        dasar=cap(plan) if plan else '', pesan_gagal=error)
    response.status_code = status
    response.headers['Cache-Control'] = 'private, no-store'
    return response


@router.get('/koreksi-persediaan/{jenis}/{ident:int}')
async def halaman(jenis:str, ident:int, request:Request, akun=Depends(butuh_akun)):
    pekerja(request)
    try: return await tampil(request, akun, jenis, ident)
    except PermissionError as exc: raise HTTPException(403, str(exc)) from exc
    except ValueError as exc: raise HTTPException(404, str(exc)) from exc


async def tindakan(jenis, ident, request, akun, simpan):
    pekerja(request)
    svc = layanan(jenis)
    entries = await request.form()
    if len(entries.multi_items()) != len(entries):
        raise HTTPException(422, 'Kolom ganda tidak diterima.')
    form = dict(entries)
    try:
        async with SessionLocal() as db:
            # Scope is rechecked before deriving permitted fields; neither
            # hidden inputs nor a receipt confer access to an object.
            data = await svc.data(db, ident, akun.user)
            fields = set(data.get('request_fields',[f['name'] for f in data['fields']]))
            allowed = {'_csrf','aksi','alasan','kunci','dasar','konfirmasi'} | fields
            if set(form) - allowed: raise ValueError('Kolom koreksi tidak dikenal.')
            req = {k:form.get(k,'') for k in ({'aksi','alasan'} | fields) if k in form}
            if simpan:
                if form.get('konfirmasi') != 'ya': raise ValueError('Konfirmasi dampak wajib diisi.')
                event = await svc.simpan(db, ident, akun.user, req,
                    dasar=form.get('dasar',''), kunci=form.get('kunci',''))
                await db.commit()
                return RedirectResponse(f'/koreksi-persediaan/{jenis}/{ident}?tersimpan={event.id}',303)
            plan = await svc.rencana(db, ident, akun.user, req)
        return await tampil(request, akun, jenis, ident, form=form, plan=plan)
    except PermissionError as exc: raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        try: return await tampil(request, akun, jenis, ident, form=form, error=str(exc), status=422)
        except ValueError as missing: raise HTTPException(404, str(missing)) from missing
    except DBAPIError as exc:
        raise HTTPException(503, 'Status simpan belum pasti. Periksa rincian dan riwayat sebelum membuat kiriman baru; gunakan kiriman yang sama untuk mencoba kembali.') from exc


@router.post('/koreksi-persediaan/{jenis}/{ident:int}/periksa')
async def periksa(jenis:str, ident:int, request:Request, akun=Depends(butuh_akun)):
    return await tindakan(jenis, ident, request, akun, False)


@router.post('/koreksi-persediaan/{jenis}/{ident:int}/simpan')
async def simpan(jenis:str, ident:int, request:Request, akun=Depends(butuh_akun)):
    return await tindakan(jenis, ident, request, akun, True)
