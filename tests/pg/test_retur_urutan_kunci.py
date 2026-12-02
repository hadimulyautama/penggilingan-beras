"""Actual POST + receiving worker overlap; native locks and writes stay real."""
import asyncio
import pytest
from sqlalchemy import select,func,text
from app.models import CustomerReturn,CustomerReturnItem
from app.services import barang_keluar
from app.services.retur_penerimaan import periksa_dan_terima
from tests.pg.test_retur_pengajuan import asal,simpan,selesai
from tests.pg.test_barang_keluar import _klien

pytestmark=pytest.mark.asyncio


async def test_post_dan_pekerja_satu_pengiriman_tidak_saling_menunggu(pg,asal,monkeypatch):
    proposal=await simpan(pg,asal,1)
    await selesai(pg,asal,25)
    async with pg() as db:
        await db.execute(text("UPDATE timbangan_transaksi SET status_tiket='SELESAI',timbang2_kg=8975,berat_barang_kg=25 WHERE id=:id"),{'id':asal['tiket'][1]})
        await db.commit()
    original=barang_keluar._kunci_saldo_keluar
    worker_holds=asyncio.Event();post_attempts=asyncio.Event();release_worker=asyncio.Event()
    async def scheduled(db):
        if db.info.get('fixture_worker'):
            await original(db);worker_holds.set()
            await asyncio.wait_for(release_worker.wait(),5)
        else:
            post_attempts.set();await original(db)
    monkeypatch.setattr(barang_keluar,'_kunci_saldo_keluar',scheduled)
    async def worker():
        async with pg() as db:
            db.info['fixture_worker']=True
            receipt=await periksa_dan_terima(db,proposal.id)
            await db.commit();return receipt.id
    async with await _klien(pg,asal['uid'],'retur-lock-order') as client:
        token=(await client.get('/api/sesi-formulir')).json()['token']
        worker_task=asyncio.create_task(worker());post_task=None
        try:
            await asyncio.wait_for(worker_holds.wait(),5)
            post_task=asyncio.create_task(client.post(f'/barang-keluar/{asal["oid"]}/retur',
                data=dict(_csrf=token,item_id=str(asal['iid']),jumlah='1',tiket_id=str(asal['tiket'][1])),
                headers={'accept':'application/json'}))
            await asyncio.wait_for(post_attempts.wait(),5)
            # Old order holds the header while waiting for the worker's
            # advisory lock. Release makes the real PostgreSQL cycle visible.
            release_worker.set()
            results=await asyncio.wait_for(asyncio.gather(worker_task,post_task,return_exceptions=True),15)
            assert not any(isinstance(x,BaseException) for x in results),[type(x).__name__ for x in results]
            assert results[1].status_code==200,results[1].text[:200]
        finally:
            release_worker.set()
            for task in (worker_task,post_task):
                if task is not None and not task.done():task.cancel()
            await asyncio.gather(*[t for t in (worker_task,post_task) if t is not None],return_exceptions=True)
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(CustomerReturn))==2
        assert await db.scalar(select(func.sum(CustomerReturnItem.berat_total_kg)))==50
