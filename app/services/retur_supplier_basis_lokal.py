"""Thin Native adapter only; business/authorization decision belongs to Rust.

Official local host reauthorizes and reads the frozen policy in the caller
transaction; the private feature remains OFF by default.
Unit fixtures are NOT a real company/session grant. Never parse user allow flags.
"""
from app.services import retur_supplier as sumber
from hmu_identitas.ruang_data import RuangData

LOCAL = 'padi_lokal_v1'
from app.services.retur_supplier_threshold_host import decide as _official_port, diizinkan

class VerifiedLocalDecision:
    __slots__ = ('_bound','_basis')
    def __init__(self, *, bound, basis):
        # Only the official authenticated Rust authority may return this object.
        # This constructor validates shape/binding, it does NOT create authority.
        self._bound = dict(bound)
        self._basis = dict(basis)

def local(snap):
    return isinstance(snap,dict) and snap.get('basis_jenis') == LOCAL

async def require_port(db,rec):
    if _official_port is None or not await diizinkan(db,rec):
        raise ValueError('Hubungkan tiket Retur ke Supplier terlebih dahulu.')

async def prepare(db,rec,user,*,operation,rows,source_basis,version,previous=None,history_manual=False,weight='bobot_kg'):
    await require_port(db,rec)
    if operation not in ('prepare','correct_quantity','metadata','cancel') or weight not in ('bobot_kg','bobot_baru'):
        raise ValueError('Jenis pemeriksaan lokal tidak sah.')
    # Canonical active/effective role is re-read using the WRITER's session.
    # Keep the request's effective-role restriction; never recover the base Admin role.
    effective=await sumber.pelaku(db,user,tulis='muat' if operation=='prepare' else True)
    company=RuangData.lingkungan(wajib=True).company_id
    bound=dict(company_id=company,record_id=rec.id,actor_id=effective.id,
        actor_role=effective.role,actor_warehouse_id=effective.default_warehouse_id,supplier_id=rec.supplier_id,
        origin_id=rec.penerimaan_tiket_id or rec.penerimaan_peristiwa_id,operation=operation,version=version,
        source_basis=source_basis,items_digest=sumber.sidik(rows),
        linked_ticket_id=rec.timbangan_transaksi_id,history_manual=bool(history_manual))
    answer=await _official_port(db,rec,effective,bound=bound,rows=rows,weight=weight,previous=previous)
    if type(answer) is not VerifiedLocalDecision or answer._bound != bound:
        raise ValueError('Bukti lokal atau konteks berubah. Periksa ulang data yang sah.')
    basis=answer._basis
    if set(basis)!={'company_id','namespace','record_id','policy_snapshot','policy_revision'}:
        raise ValueError('Bukti kebijakan lokal belum lengkap.')
    if type(basis['company_id']) is not int or basis['company_id']<=0 or basis['company_id']!=company or basis['namespace']!='retur_supplier' or basis['record_id']!=rec.id:
        raise ValueError('Ruang bukti lokal tidak sesuai.')
    if not isinstance(basis['policy_snapshot'],str) or not basis['policy_snapshot'] or type(basis['policy_revision']) is not int or basis['policy_revision']<0:
        raise ValueError('Snapshot kebijakan lokal belum tersedia.')
    if previous is not None and basis!=previous:
        raise ValueError('Dasar kebijakan retur berubah. Periksa riwayat dan data terbaru.')
    # Linked work and sticky discrepancy cannot be bypassed even by bad replies.
    if rec.timbangan_transaksi_id is not None or history_manual:
        raise ValueError('Tiket tertaut atau pemeriksaan selisih lama harus diselesaikan melalui jalur yang sama.')
    return dict(basis_jenis=LOCAL,basis_lokal=basis,tiket_id=None,kode_tiket=None,
        revisi_tiket=None,versi_tiket=None,bobot_tiket={k:None for k in ('timbang1_kg','timbang2_kg','berat_barang_kg')},
        hasil_kg=None,selisih_kg=None,toleransi_kg=None)

def assert_saved_plan(fresh,stored,*,manual_required=False):
    if not local(fresh) or not local(stored) or stored.get('metode')!='lokal' or manual_required:
        raise ValueError('Pemeriksaan lokal terbaru yang sah diperlukan.')
    if fresh.get('basis_lokal')!=stored.get('basis_lokal'):
        raise ValueError('Dasar pemeriksaan lokal berubah. Periksa ulang.')
    if any(fresh.get(k) is not None or stored.get(k) is not None for k in ('tiket_id','hasil_kg','selisih_kg','toleransi_kg')):
        raise ValueError('Bukti lokal tidak boleh berisi hasil timbang rekaan.')
