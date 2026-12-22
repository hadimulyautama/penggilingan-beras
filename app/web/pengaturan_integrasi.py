"""Two per-company thresholds; operator workflow and stock writers unchanged."""
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from app.web.security import butuh_admin
from app.web.tampilan import render_laci, redirect
from app.services import ticket_threshold_settings_host as host

router = APIRouter()

def json_requested(request):
    return 'application/json' in request.headers.get('accept', '')

async def show(request, akun, *, data=None, form=None, error='', status=200, receipt=None):
    if data is None:
        try:
            result = await host.call(akun, 'read')
            if result['ok']:
                data = result['data']
            else:
                error = error or result['message']
                status = max(status, result['status'])
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except (host.SettingsUnavailable, RuntimeError, ValueError):
            error = error or 'Pengaturan belum dapat dibaca. Tidak ada perubahan yang diasumsikan tersimpan.'
            status = max(status, 503)
    values = dict(form or {})
    if data and not values:
        values = {'request_id': str(uuid4()), 'expected_revision': data['policy_revision'],
                  'outgoing_min_kg': data['outgoing_min_kg'], 'return_min_kg': data['return_min_kg']}
    return await render_laci(request, 'pengaturan_integrasi.html', layar='pengaturan',
        kembali='/pengaturan', integration=data, isian=values, pesan_err=error,
        receipt=receipt, status_code=status)

@router.get('/pengaturan/integrasi')
async def page(request: Request, akun=Depends(butuh_admin)):
    return await show(request, akun)

@router.post('/pengaturan/integrasi')
async def save(request: Request, akun=Depends(butuh_admin)):
    # Existing global middleware validates session-bound CSRF before this route.
    form = await request.form()
    fields = list(form.multi_items())
    try:
        result = await host.call(akun, 'save', fields)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None
    except (host.SettingsUnavailable, RuntimeError, ValueError):
        result = {'ok': False, 'status': 503,
                  'message': 'Hasil Simpan belum dapat dipastikan. Periksa status kiriman yang sama.', 'data': None}
    if json_requested(request):
        return JSONResponse(result, status_code=result['status'])
    if result['ok']:
        return await show(request, akun, data=result['data']['current'], receipt=result['data']['receipt'])
    return await show(request, akun, form=dict(fields), error=result['message'], status=result['status'])

@router.get('/pengaturan/integrasi/status/{request_id}')
async def status(request: Request, request_id: str, akun=Depends(butuh_admin)):
    try:
        result = await host.call(akun, 'status', [('request_id', request_id)])
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None
    except (host.SettingsUnavailable, RuntimeError, ValueError):
        result = {'ok': False, 'status': 503, 'message': 'Status kiriman belum dapat dipastikan.', 'data': None}
    if json_requested(request):
        return JSONResponse(result, status_code=result['status'])
    if result['ok'] and result['data']:
        return await show(request, akun, data=result['data']['current'], receipt=result['data']['receipt'])
    error = result['message'] if not result['ok'] else 'Kiriman belum tercatat. Hasil ini tidak mengirim ulang perubahan.'
    return await show(request, akun, error=error, status=result['status'])
