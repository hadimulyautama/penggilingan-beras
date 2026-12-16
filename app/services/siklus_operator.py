"""Hook catatan barang dimuat; satu transaksi dengan writer existing.

Flag off tidak menambah baca/tulis siklus. Tidak memanggil TeraFlow.
"""
import os
from uuid import uuid4
from decimal import Decimal
from sqlalchemy import select
from app.models import OutgoingItem
from app.models.siklus_timbang import SiklusTimbang
from app.services import barang_keluar as bk, siklus_timbang as cycle


def aktif():
    return os.environ.get('PADIFLOW_SIKLUS_OPERATOR_V2','0')=='1'


async def catat(db,user,perintah_id):
    if not aktif():
        return None
    await db.flush()
    rec=await cycle.anchor(db,perintah_id)
    members=[r for r in await bk.anggota_kiriman(db,rec) if r.status!='batal']
    if any(r.timbangan_transaksi_id is not None or r.jasa_id is not None for r in members):
        return None  # tautan manual/histori dan barang jasa tidak diisi ulang
    ids=[r.id for r in members]
    items=list(await db.scalars(select(OutgoingItem).where(OutgoingItem.outgoing_record_id.in_(ids)).order_by(OutgoingItem.id)))
    if not items or any(i.item_type!='finished_goods' or i.jasa_id is not None for i in items):
        return None
    if sum(Decimal(str(i.berat_perintah_kg or 0)) for i in items)<Decimal(str(bk.MUATAN_KECIL_TANPA_TIKET_KG)):
        return None  # jalur kecil tanpa tiket tetap berjalan seperti semula
    cycles=list(await db.scalars(select(SiklusTimbang).where(SiklusTimbang.company_id==cycle.company(),SiklusTimbang.perintah_id.in_(ids)).order_by(SiklusTimbang.urutan)))
    if len(cycles)>1:
        # Jangan menebak siklus atau membagi ulang acuan antar perjalanan.
        return dict(status='alokasi_siklus_eksplisit',otomatis=False)
    if cycles:
        row=cycles[0]
    else:
        return None  # UUID hanya dari klik /mulai sebelum timbang pertama; bukan Save aktual.
    state=await cycle.view(db,row,user)
    if not state['aktual_siap']:
        return state
    allocation=[dict(item_id=i.id,berat_kg=str(i.berat_kg),jumlah_karung=i.jumlah_karung) for i in items if Decimal(str(i.berat_kg or 0))>0]
    if not allocation:
        return state
    return await cycle.konfirmasi_muatan(db,user,str(row.id),dict(kunci=str(uuid4()),versi_sumber=state['versi_sumber'],preview_simpan=state['preview_simpan'],muatan=allocation),simpan=False)


async def sesudah_aktual(db,user,perintah_id):
    try:
        return await catat(db,user,perintah_id)
    except (cycle.Konflik,cycle.Dilarang) as exc:
        await db.rollback()
        raise bk.MuatanBerubah(str(exc)) from exc
