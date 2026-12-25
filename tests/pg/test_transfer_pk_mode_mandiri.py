"""Sakelar integrasi mati: Transfer PK dan penolakan PK luar tanpa TeraFlow."""
import os
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text

from app.models import ActivityLog, InternalTransfer, PengirimanPk, PermintaanPk, User
from app.services import pengiriman_pk as s, transfer
from app.services.transfer_tindakan import lengkapi
from app.web.internal import perusahaan_integrasi
from app.web.pengiriman_pk import router
from tests.pg.test_barang_keluar import gudang
from tests.pg.test_keluar_mode_mandiri import sakelar
from tests.pg.test_pengiriman_pk_bertahap import buat, pabrik, siap, tiket
from tests.pg.test_pk_rejection import _status_tiket, _tiket, admin
from tests.pg.test_wajib_tiket_keluar import _klien

pytestmark = [pytest.mark.asyncio, pytest.mark.skipif(
    not os.getenv('HMU_COMPANY_ID'), reason='Memerlukan ruang perusahaan uji')]


async def test_perjalanan_lama_bertiket_dibatalkan_lalu_dicatat_sekali(pg, siap):
    w = siap
    async with await _klien(pg, w['admin'], 'pk-mandiri'):
        pass  # menyiapkan produk, hak dan integrasi aktif
    j = await buat(pg, w, '2000')
    tid = await tiket(pg, j['id'], 2000)

    async def batal():
        async with pg() as db:
            return await s.batalkan(db, pid=j['id'], user=await db.get(User, w['admin']), alasan='Tanpa timbang')

    with pytest.raises(s.PengirimanError, match='sudah memiliki tiket'):
        await batal()
    await sakelar(pg, False)
    async with pg() as db:  # hanya Admin
        with pytest.raises(PermissionError):
            await s.batalkan(db, pid=j['id'], user=await db.get(User, w['op1']), alasan='x')
    assert (await batal())['ok']
    async with pg() as db:
        await s.buat(db, user=await db.get(User, w['op1']), kunci='ulang-tanpa-tiket', pakai_kendaraan=False,
                     items=[dict(permintaan_id=w['rid'], berat_kg='1990')])
    # Integrasi hidup lagi: hasil timbang lama tidak boleh menambah stok kedua.
    await sakelar(pg, True)
    async with pg() as db:
        jawab = await s.sinkron(db, pid=j['id'], tid=tid)
        assert jawab == dict(ok=True, status='dibatalkan', ulang=True)
    async with pg() as db:  # keputusan Admin atas perjalanan batal tetap ditolak
        with pytest.raises(s.PengirimanError, match='tidak aktif'):
            await s.sinkron(db, pid=j['id'], tid=tid, user=await db.get(User, w['admin']), alasan='terima')
    async with pg() as db:
        assert await db.scalar(select(func.sum(InternalTransfer.berat_kg))) == Decimal('1990')
        assert await transfer.saldo_pk(db, w['proses_id']) == 4010
        assert (await db.get(PermintaanPk, w['rid'])).berat_kirim_kg == 1990
        assert (await db.get(PengirimanPk, j['id'])).status == 'dibatalkan'
        jejak = await db.scalar(select(ActivityLog.new_value).where(ActivityLog.aksi == 'pengiriman_pk_batal'))
        assert f'#{tid} tidak dipakai' in jejak


async def test_pintu_pk_untuk_teraflow_ikut_sakelar(pg, siap):
    async with await _klien(pg, siap['admin'], 'pk-pintu'):
        pass
    for r in router.routes:
        if r.path.startswith('/internal/pk/'):
            assert any(d.dependency is perusahaan_integrasi for d in r.dependencies)
    ruang = {'x-hmu-company': os.environ['HMU_COMPANY_ID'], 'x-hmu-ruang': os.environ['HMU_RUANG_DATA']}
    minta = SimpleNamespace(headers=ruang, url=SimpleNamespace(path='/internal/pk/pengiriman/1'))
    await perusahaan_integrasi(minta)
    await sakelar(pg, False)
    with pytest.raises(HTTPException) as e:
        await perusahaan_integrasi(minta)
    assert e.value.status_code == 403 and 'tidak diaktifkan' in e.value.detail


async def test_tolak_pk_luar_tidak_menyentuh_tiket_teraflow(pg, admin):
    from app.penggilingan.gudang2.service import create_pk_rejection_dari_timbang
    uid = admin if isinstance(admin, int) else admin.id
    async with await _klien(pg, uid, 'pk-tolak'):
        pass
    await sakelar(pg, False)
    async with pg() as db:
        tid = await _tiket(db, 'TT-TOLAK-M', nopol='K 1 M', t1=9000)
        await db.commit()
    async with pg() as db:
        r = await create_pk_rejection_dari_timbang(
            db, user=await db.get(User, uid), timbangan_transaksi_id=tid, alasan='Basah')
        assert r.tiket_dibiarkan and not r.tiket_ditutup and r.rejection.id
        assert await _status_tiket(db, tid) == {'status_tiket': 'TERBUKA', 'alasan': None, 'netto': None}


async def test_tombol_batal_hanya_dibuka_saat_mandiri():
    def aksi(pesan):
        j = dict(status='dalam_perjalanan', tiket_id=7, pakai_kendaraan=True, items=[])
        return lengkapi(dict(admin=True, pesan_mandiri=pesan, permintaan=[], pengiriman=[j]))['pengiriman'][0]['allowed_actions']
    assert aksi(None) == [] and aksi('mandiri') == ['batal']
