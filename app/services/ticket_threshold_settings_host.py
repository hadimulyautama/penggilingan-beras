"""Authenticated private transport to the sole Rust configuration writer.

No request company/actor/role, config SQL write, stock writer or fallback Save.
The official session/product policy issues a repeatable-read fact snapshot;
the Rust writer locks and compares those exact facts in its transaction.
"""
import asyncio
import json
import os
from pathlib import Path
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from app.config import settings
from app.database import SessionLocal
from hmu_core import IntegrasiProdukPerusahaan
from hmu_identitas import peran as P
from hmu_identitas.produk import INTEGRASI, PADIFLOW, hak_lokal, produk_lokal, integrasi_lokal
from hmu_identitas.ruang_data import KUNCI, RuangData

FLAG = 'PADIFLOW_TICKET_THRESHOLDS'
BINARY = Path(__file__).resolve().parents[2] / 'bin' / 'padiflow-ticket-threshold-settings'
FACTS = Path(__file__).with_name('threshold_authority.sql').read_text()

class SettingsUnavailable(ValueError):
    pass

async def issue(akun):
    if not akun or not P.admin_keatas(akun.peran):
        raise PermissionError('Pengaturan ini hanya tersedia untuk Admin ke atas.')
    ruang = RuangData.lingkungan(wajib=True)
    async with SessionLocal() as db:
        # Isolation must be selected BEFORE the engine begin fence executes SQL.
        await db.connection(execution_options={'isolation_level': 'REPEATABLE READ'})
        stored = await db.scalar(text('SELECT nilai FROM setelan_pabrik WHERE kunci=:key'), {'key': KUNCI})
        ruang.cocokkan(stored)
        await produk_lokal(db, PADIFLOW)
        grant = await hak_lokal(db, produk=PADIFLOW, user_id=akun.user_id, peran_lama=akun.peran)
        if (grant.company_id != ruang.company_id or not P.sah(akun.peran)
            or P.peran_efektif(grant.peran, akun.peran) != akun.peran):
            raise PermissionError('Izin pengaturan perusahaan berubah. Buka ulang halaman.')
        mode = await db.scalar(select(IntegrasiProdukPerusahaan).where(
            IntegrasiProdukPerusahaan.company_id == ruang.company_id,
            IntegrasiProdukPerusahaan.kode == INTEGRASI))
        if mode is not None and mode.aktif:
            await integrasi_lokal(db)
        sql = FACTS.replace('$1', ':company').replace('$2', ':actor').replace('$3', ':account')
        facts = json.loads(await db.scalar(text(sql), {'company': ruang.company_id,
            'actor': akun.user_id, 'account': akun.id}))
        account = facts.get('account') or {}
        if (account.get('id') != akun.id or account.get('user_id') != akun.user_id
            or account.get('status') != 'aktif' or account.get('version') != akun.token_version):
            raise PermissionError('Sesi pengaturan berubah. Masuk kembali sebelum melanjutkan.')
        schema = await db.scalar(text('SELECT current_schema()'))
    return {'company': ruang.company_id, 'actor': akun.user_id, 'account': akun.id,
            'schema': schema, 'facts': facts}

async def call(akun, operation, fields=()):
    try:
        authority = await issue(akun)
    except PermissionError:
        raise  # Revocation stays denied, never a connection/Standalone fallback.
    except (SQLAlchemyError, OSError, RuntimeError, ValueError):
        raise SettingsUnavailable('Pengaturan belum dapat dibaca. Periksa status kiriman yang sama sebelum mencoba perubahan.') from None
    if not BINARY.is_file() or not os.access(BINARY, os.X_OK):
        raise SettingsUnavailable('Pengaturan integrasi belum tersedia; tidak ada perubahan yang dikirim.')
    raw = json.dumps({'authority': authority, 'operation': operation,
                      'fields': list(fields)}, separators=(',', ':')).encode()
    if len(raw) > 131072:
        raise SettingsUnavailable('Konteks pengaturan terlalu besar; perubahan tidak dikirim.')
    env = {k: os.environ[k] for k in ('PATH', 'LANG', 'SSL_CERT_FILE', 'SSL_CERT_DIR',
        'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY') if k in os.environ}
    env['DATABASE_URL'] = settings.database_url
    env[FLAG] = '1' if os.environ.get(FLAG) == '1' else '0'
    try:
        process = await asyncio.create_subprocess_exec(str(BINARY), stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, env=env,
            cwd=str(BINARY.parent))
    except OSError:
        raise SettingsUnavailable('Pemeriksa pengaturan belum dapat dijalankan. Periksa status kiriman yang sama.') from None
    try:
        output, _ = await asyncio.wait_for(process.communicate(raw), timeout=15)
    except BaseException as error:
        if process.returncode is None:
            process.kill()
        await process.wait()
        if isinstance(error, asyncio.TimeoutError):
            raise SettingsUnavailable('Hasil Simpan belum dapat dipastikan. Periksa status kiriman yang sama.') from None
        raise
    if process.returncode != 0 or len(output) > 16384:
        raise SettingsUnavailable('Hasil Simpan belum dapat dipastikan. Periksa status kiriman yang sama.')
    try:
        answer = json.loads(output)
        if (not isinstance(answer, dict) or set(answer) != {'ok', 'status', 'message', 'data'}
            or type(answer['ok']) is not bool or type(answer['status']) is not int
            or answer['status'] not in (200, 403, 409, 422, 503)
            or answer['ok'] != (answer['status'] == 200)
            or not isinstance(answer['message'], str)):
            raise ValueError()
    except (ValueError, UnicodeError, KeyError):
        raise SettingsUnavailable('Jawaban pengaturan belum sah. Periksa status kiriman yang sama.') from None
    return answer
