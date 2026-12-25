"""Frozen optional-ticket policy; shares the sole canonical return receiver."""
import json,os
from uuid import UUID
from decimal import Decimal
from sqlalchemy import select,text
from app.services import ticket_process_policy as policy
from app.services.retur_pemeriksaan import HasilPemeriksaan

def intent_payload(*,jumlah,catatan,catatan_item,kemasan_item,karung_item,bentuk_item):
    # Stable form values, never an identity inferred from weights/names/dates.
    def mapping(value):return {str(k):str(v) if v is not None else None for k,v in sorted((value or {}).items())}
    return dict(jumlah=mapping(jumlah),catatan=catatan or None,catatan_item=mapping(catatan_item),kemasan_item=mapping(kemasan_item),karung_item=mapping(karung_item),bentuk_item=mapping(bentuk_item))

def intent_key(value):
    try:return str(UUID(str(value)))
    except (ValueError,TypeError,AttributeError):raise ValueError('Kunci Simpan belum tersedia. Buka ulang formulir sebelum mengirim.') from None

async def replay(db,co,key,actor,source,payload):
    from app.penggilingan.inventory.models import ReturRincian
    found=(await db.execute(text('SELECT actor_id,outgoing_record_id,payload,retur_rincian_id FROM return_in_local_intent WHERE company_id=:co AND request_id=CAST(:key AS uuid)'),dict(co=co,key=key))).mappings().one_or_none()
    if found is None:return None
    if found['actor_id']!=actor or found['outgoing_record_id']!=source or found['payload']!=payload:raise ValueError('Kunci Simpan sudah dipakai dengan rincian berbeda. Muat ulang status penerimaan.')
    return await db.get(ReturRincian,found['retur_rincian_id'])

async def record_intent(db,co,key,rincian,payload):
    await db.execute(text('INSERT INTO return_in_local_intent(company_id,request_id,actor_id,outgoing_record_id,payload,retur_rincian_id) VALUES(:co,CAST(:key AS uuid),:actor,:source,CAST(:payload AS jsonb),:rid)'),dict(co=co,key=key,actor=rincian.input_by,source=rincian.outgoing_record_id,payload=json.dumps(payload),rid=rincian.id))

async def diizinkan(db,rincian):
    """Retur tanpa tiket boleh ditulis: fitur ambang aktif, atau retur ini
    memang dicatat saat integrasi mati. Aturannya dibaca dari snapshot, bukan
    sakelar sekarang, supaya koreksinya tetap bisa sesudah integrasi menyala."""
    if os.environ.get(policy.FLAG)=='1':return True
    _,snapshot=await policy.read(db,'retur_rincian',rincian.id,'return_in')
    return snapshot['rule']=='standalone'

async def result(db,rincian,muatan,*,actor):
    from app.peran import can_see_financials
    if not await diizinkan(db,rincian):raise ValueError('Penulisan retur lokal sementara dihentikan. Periksa status penerimaan yang sama.')
    if not actor or not can_see_financials(actor):raise ValueError('Bukti retur lokal hanya dapat diperiksa pengguna berwenang.')
    co=await policy.authorize(db,actor)
    if rincian.timbangan_transaksi_id is not None or rincian.wajib_manual:raise ValueError('Kewajiban tiket atau pemeriksaan lama tidak boleh dilepas.')
    intent=await db.scalar(text('SELECT retur_rincian_id FROM return_in_local_intent WHERE company_id=:co AND retur_rincian_id=:rid AND outgoing_record_id=:oid AND actor_id=:actor'),dict(co=co,rid=rincian.id,oid=rincian.outgoing_record_id,actor=rincian.input_by))
    if intent!=rincian.id:raise ValueError('Bukti Simpan retur lokal belum lengkap.')
    guard=await policy.return_in(db,rincian,muatan,linked=False)
    if guard['ticket_required']:raise ValueError('Bobot retur mencapai batas wajib tiket pada kebijakan proses ini. Pilih tiket retur yang sah.')
    total=sum((Decimal(m['berat_kg']) for m in muatan),Decimal(0))
    if not total.is_finite() or total<=0:raise ValueError('Bobot retur lokal belum sah.')
    proof=dict(jenis='rincian_barang_lokal',company_id=co,rincian_id=rincian.id,pengiriman_id=rincian.outgoing_record_id,snapshot_id=guard['snapshot_id'],policy_revision=guard['policy_revision'])
    return HasilPemeriksaan('sesuai','Tiket opsional menurut kebijakan tersimpan; bobot berasal dari rincian barang yang diterima, bukan bacaan Pos Timbang.',total,None,None,False),proof
