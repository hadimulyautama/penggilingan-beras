"""Official ReturnOut issuer; borrowed canonical transaction, no stock writer.

The private feature is OFF unless explicitly configured server-side. Capturing
is permitted only at the new-record branch in retur_supplier.simpan. Reads never
capture a missing historical snapshot. Rust decides the weight requirement.
"""
import asyncio
import json
import os
from pathlib import Path
from decimal import Decimal
from sqlalchemy import select, text
from hmu_core import IntegrasiProdukPerusahaan
from hmu_identitas.produk import INTEGRASI, PADIFLOW, produk_lokal, integrasi_lokal, hak_lokal
from hmu_identitas.ruang_data import KUNCI, RuangData
from hmu_identitas import peran as P

FLAG = 'PADIFLOW_RETUR_SUPPLIER_LOCAL'
BINARY = Path(__file__).resolve().parents[2] / 'bin' / 'padiflow-return-out-local'


def enabled():
    return os.environ.get(FLAG) == '1'


async def _aturan(db, rec):
    """Aturan tiket yang dibekukan untuk pengajuan ini, atau None."""
    ruang = RuangData.lingkungan()
    if ruang is None:
        return None
    return await db.scalar(text("""SELECT rule FROM retur_supplier_threshold_snapshot
        WHERE company_id=:company AND flow='return_out' AND process_namespace='retur_supplier'
        AND process_id=:process"""), {'company': ruang.company_id, 'process': rec.id})


async def diizinkan(db, rec):
    """Boleh diperiksa tanpa tiket: fitur ambang aktif, atau pengajuan dibuat
    saat integrasi mati. Dibaca dari snapshot, bukan sakelar sekarang, supaya
    koreksinya tetap bisa sesudah integrasi menyala lagi."""
    return enabled() or await _aturan(db, rec) == 'standalone'


async def _scope(db, effective):
    # Recheck the persisted fence in this SAME session, even outside app startup.
    ruang = RuangData.lingkungan(wajib=True)
    stored = await db.scalar(text('SELECT nilai FROM setelan_pabrik WHERE kunci=:key'), {'key': KUNCI})
    ruang.cocokkan(stored)
    await produk_lokal(db, PADIFLOW)
    grant = await hak_lokal(db, produk=PADIFLOW, user_id=effective.id, peran_lama=effective.role)
    if (grant.company_id != ruang.company_id or not P.sah(effective.role)
        or P.peran_efektif(grant.peran, effective.role) != effective.role):
        raise PermissionError('Izin perusahaan atau peran efektif berubah. Buka ulang alur yang sah.')
    return ruang


async def capture_new(db, rec, user):
    from app.services import mode_timbang
    if not enabled() and not await mode_timbang.mandiri(db):
        return
    from app.services import retur_supplier as source
    effective = await source.pelaku(db, user, tulis=True)
    ruang = await _scope(db, effective)
    # Caller has just flushed this new ORM row, within canonical savepoint.
    # Replay returns BEFORE this hook. Never call from Periksa/Catat/GET.
    with db.no_autoflush:
        mode = await db.scalar(select(IntegrasiProdukPerusahaan).where(
            IntegrasiProdukPerusahaan.company_id == ruang.company_id,
            IntegrasiProdukPerusahaan.kode == INTEGRASI).with_for_update().execution_options(populate_existing=True))
    integrated = mode is not None and mode.aktif
    if integrated:
        await integrasi_lokal(db)  # interruption is not a switch to Standalone
    await db.scalar(text("SELECT capture_retur_supplier_thresholds(:company,:process,'new_at_canonical_creation',:rule)"),
        {'company': ruang.company_id, 'process': rec.id, 'rule': 'threshold' if integrated else 'standalone'})


async def _rust(payload):
    if not BINARY.is_file() or not os.access(BINARY, os.X_OK):
        raise ValueError('Pemeriksa Retur Keluar resmi belum tersedia; transaksi tidak dilanjutkan.')
    wire = json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()
    if len(wire) > 262144:
        raise ValueError('Rincian pemeriksaan terlalu besar.')
    process = await asyncio.create_subprocess_exec(str(BINARY), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'})
    try:
        out, _ = await asyncio.wait_for(process.communicate(wire), timeout=3)
    except asyncio.TimeoutError:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise ValueError('Pemeriksa Retur Keluar belum merespons; stok belum dicatat. Periksa ulang.') from None
    except BaseException:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    if process.returncode != 0 or len(out) > 4096:
        raise ValueError('Pemeriksaan Retur Keluar belum berhasil; tidak ada pencatatan keluar.')
    try:
        answer = json.loads(out)
    except (ValueError, UnicodeError):
        raise ValueError('Jawaban pemeriksa Retur Keluar tidak sah.') from None
    if not isinstance(answer, dict) or set(answer) != {'ok', 'basis', 'error'}:
        raise ValueError('Jawaban pemeriksa Retur Keluar tidak lengkap.')
    if answer['ok'] is not True:
        if answer['error'] == 'ticket_required':
            raise ValueError('Bobot retur mencapai ambang wajib tiket. Hubungkan tiket Retur ke Supplier yang sah.')
        raise ValueError('Konteks atau bukti Retur Keluar belum sah; periksa ulang tanpa mengubah stok.')
    if answer['error'] is not None:
        raise ValueError('Jawaban pemeriksa Retur Keluar tidak konsisten.')
    return answer['basis']


def _rust_context(effective, bound):
    # Use the official role policy; never enumerate Native roles in this host.
    # The private ABI keeps its old field name, but carries a Rust capability.
    # Original effective role stays in bound and in the returned binding check.
    if P.admin_keatas(effective.role):
        capability = 'admin'
    elif P.operator_saja(effective.role):
        capability = 'operator'
    else:
        raise PermissionError('Peran efektif tidak dapat memeriksa retur.')
    return dict(bound, actor_role=capability)


async def decide(db, rec, effective, *, bound, rows, weight, previous):
    if not await diizinkan(db, rec):
        raise ValueError('Hubungkan tiket Retur ke Supplier terlebih dahulu.')
    ruang = await _scope(db, effective)
    if (bound['company_id'] != ruang.company_id or bound['record_id'] != rec.id
        or bound['actor_id'] != effective.id or bound['actor_role'] != effective.role
        or bound['actor_warehouse_id'] != effective.default_warehouse_id
        or bound['origin_id'] != (rec.penerimaan_tiket_id or rec.penerimaan_peristiwa_id) or bound['supplier_id'] != rec.supplier_id
        or bound['linked_ticket_id'] != rec.timbangan_transaksi_id):
        raise PermissionError('Konteks retur tidak sesuai penulis kanonis.')
    row = (await db.execute(text("""SELECT snapshot_id::text,company_id,process_namespace,process_id,
        flow,policy_revision,rule,minimum_cents FROM retur_supplier_threshold_snapshot
        WHERE company_id=:company AND process_namespace='retur_supplier' AND flow='return_out' AND process_id=:process"""),
        {'company': ruang.company_id, 'process': rec.id})).mappings().one_or_none()
    if row is None:
        raise ValueError('Snapshot kebijakan pengajuan belum tersedia. Retur lama tetap melalui tiket.')
    basis = await _rust({'context': _rust_context(effective, bound), 'snapshot': dict(row),
        'weights': [format(x[weight], 'f') if isinstance(x[weight], Decimal) else str(x[weight]) for x in rows]})
    if previous is not None and basis != previous:
        raise ValueError('Snapshot kebijakan retur berbeda dari riwayat awal.')
    from app.services.retur_supplier_basis_lokal import VerifiedLocalDecision
    return VerifiedLocalDecision(bound=bound, basis=basis)


async def inspection_available(db, rec, user):
    """Existing inspection link only; not an optional-ticket/business decision.

    A new, scoped frozen record can be inspected. The Rust decision still runs
    on actual quantities before any verification or stock write. No lazy capture.
    """
    if rec.timbangan_transaksi_id is not None or rec.wajib_manual or rec.status != 'diajukan':
        return False
    if not await diizinkan(db, rec):
        return False
    from app.services import retur_supplier as source
    effective = await source.pelaku(db, user)
    ruang = await _scope(db, effective)
    return bool(await db.scalar(text("""SELECT EXISTS(SELECT 1 FROM retur_supplier_threshold_snapshot
        WHERE company_id=:company AND flow='return_out' AND process_namespace='retur_supplier'
        AND process_id=:process)"""), {'company': ruang.company_id, 'process': rec.id}))
