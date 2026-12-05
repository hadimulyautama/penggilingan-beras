"""Retensi permanen tidak boleh memindahkan/menghapus transaksi atau audit."""
import asyncio
from datetime import timedelta
import pytest
from sqlalchemy import select,func,text,delete
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException
from app.database import now_local
from app.models import Notification,NotificationRead,User
from app.models.portal import PortalAccount,PortalNotificationRead
from app.services import kabar as svc,retensi_kabar as retensi
from tests.pg.test_kabar import orang,_tulis
from tests.pg.test_barang_keluar import _pelanggan
from tests.pg.test_halaman_bertahap import _sidik
pytestmark=pytest.mark.asyncio

async def seed(pg,uid,now):
    async with pg() as db:
        notes=[]
        for i,age in enumerate((timedelta(hours=48,microseconds=1),timedelta(hours=48),timedelta(hours=47),timedelta(days=30))):
            n=Notification(tipe='kedaluwarsa' if i in (0,3) else 'aktif',pesan=f'KABAR-RETENSI-{i}',target_role='admin',status='baru',prioritas='merah',created_at=now-age);db.add(n);notes.append(n)
        await db.flush()
        for n in notes:db.add(NotificationRead(user_id=uid,notification_id=n.id,dibaca=False))
        await db.commit();return [n.id for n in notes]

async def test_cutoff_all_readers_badges_and_marks(pg,orang,monkeypatch):
    now=now_local();monkeypatch.setattr(retensi,'now_local',lambda:now);ids=await seed(pg,orang['admin'],now)
    async with pg() as db:
        user=await db.get(User,orang['admin'])
        assert [r.id for r in await svc.daftar(db,user,hari=365)]==[ids[2],ids[1]]
        assert await svc.jumlah_baru(db,user)==2
        assert await svc.jumlah_hasil(db,user)==2 and await svc.ada_merah(db,user)
        assert await svc.jenis_tersedia(db,user)==['aktif']
        assert await svc.batas_histori(db,user)==ids[2]
        with pytest.raises(HTTPException) as e:await svc.ambil(db,user,ids[0])
        assert e.value.status_code==404
        await svc.tandai(db,user,dibaca=True);await db.commit()
        old=await db.get(NotificationRead,(user.id,ids[0]));assert old.dibaca is False
        assert await svc.jumlah_baru(db,user)==0
        # GET/filter tidak menghapus; penghapusan hanya pada pekerja.
        assert await db.scalar(select(func.count()).select_from(Notification))==4

async def test_permanent_delete_children_only_and_repeat_safe(pg,orang,monkeypatch):
    now=now_local();monkeypatch.setattr(retensi,'now_local',lambda:now);ids=await seed(pg,orang['admin'],now)
    pid=await _pelanggan(pg,'(UJI) Kontak retensi')
    async with pg() as db:
        account=PortalAccount(pelanggan_id=pid,username='uji-retensi',password_hash='fixture-not-usable');db.add(account);await db.flush()
        for id_ in ids:db.add(PortalNotificationRead(account_id=account.id,notification_id=id_,dibaca=True))
        await db.commit()
    before=await _sidik(pg)
    async with pg() as db:
        async with db.begin():result=await retensi.hapus_batch(db)
    assert result['kabar']==result['pribadi']==result['portal']==2
    async with pg() as db:
        assert list(await db.scalars(select(Notification.id).order_by(Notification.id)))==ids[1:3]
        assert set(await db.scalars(select(NotificationRead.notification_id)))==set(ids[1:3])
        assert set(await db.scalars(select(PortalNotificationRead.notification_id)))==set(ids[1:3])
        async with db.begin_nested():assert (await retensi.hapus_batch(db))['kabar']==0
    after=await _sidik(pg)
    changed={k for k in before if before[k]!=after[k]};assert changed=={'notifications','notification_reads','portal_notification_reads'}

async def test_failure_rolls_back_parent_and_children(pg,orang,monkeypatch):
    now=now_local();monkeypatch.setattr(retensi,'now_local',lambda:now);await seed(pg,orang['admin'],now);before=await _sidik(pg);original=AsyncSession.execute
    async def fail(self,statement,*a,**kw):
        if str(statement).startswith('DELETE FROM notifications'):raise RuntimeError('UJI gagal sebelum parent')
        return await original(self,statement,*a,**kw)
    monkeypatch.setattr(AsyncSession,'execute',fail)
    with pytest.raises(RuntimeError,match='UJI gagal'):
        async with pg() as db:
            async with db.begin():await retensi.hapus_batch(db)
    assert await _sidik(pg)==before

async def test_mark_read_lock_survives_expiry_then_cleanup(pg,orang,monkeypatch):
    now=now_local();monkeypatch.setattr(retensi,'now_local',lambda:now)
    id_=await _tulis(pg,tipe='uji',pesan='Belum kedaluwarsa',untuk='admin')
    async with pg() as reader:
        reached=asyncio.Event();release=asyncio.Event();original=AsyncSession.commit
        async def commit(self):
            if self is reader:reached.set();await release.wait()
            return await original(self)
        monkeypatch.setattr(AsyncSession,'commit',commit)
        user=await reader.get(User,orang['admin'])
        task=asyncio.create_task(svc.tandai(reader,user,dibaca=True,id_=id_))
        try:
            await asyncio.wait_for(reached.wait(),5)
            monkeypatch.setattr(retensi,'now_local',lambda:now+timedelta(days=3))
            async with pg() as worker:
                async with worker.begin():assert (await retensi.hapus_batch(worker))['kabar']==0
        finally:release.set();await task
    async with pg() as db:
        async with db.begin():assert (await retensi.hapus_batch(db))['kabar']==1
        assert await db.scalar(select(func.count()).select_from(NotificationRead))==0

async def test_two_workers_and_bounded_batches(pg,orang,monkeypatch):
    now=now_local();monkeypatch.setattr(retensi,'now_local',lambda:now);monkeypatch.setattr(retensi,'UKURAN_BATCH',10)
    async with pg() as db:
        db.add_all([Notification(tipe='uji',pesan=str(i),created_at=now-timedelta(days=3)) for i in range(27)]);await db.commit()
    async def work():
        async with pg() as db:
            async with db.begin():return await retensi.hapus_batch(db)
    pair=await asyncio.gather(work(),work());assert all(0<=r['kabar']<=10 for r in pair)
    total=sum(r['kabar'] for r in pair)
    while True:
        r=await work();total+=r['kabar']
        if not r['kabar']:break
    assert total==27

async def test_unknown_cascade_refuses_delete(pg,orang,monkeypatch):
    now=now_local();monkeypatch.setattr(retensi,'now_local',lambda:now);ids=await seed(pg,orang['admin'],now)
    async with pg() as db:
        await db.execute(text('CREATE TABLE uji_kabar_foreign(id int REFERENCES notifications(id) ON DELETE CASCADE)'))
        await db.execute(text('INSERT INTO uji_kabar_foreign VALUES (:id)'),{'id':ids[0]});await db.commit()
    try:
        with pytest.raises(RuntimeError,match='Relasi Kabar berubah'):
            async with pg() as db:
                async with db.begin():await retensi.hapus_batch(db)
        async with pg() as db:assert await db.scalar(select(func.count()).select_from(Notification))==4
    finally:
        async with pg() as db:await db.execute(text('DROP TABLE uji_kabar_foreign'));await db.commit()

async def test_cycle_starts_immediately_and_recovers_after_failure(monkeypatch):
    calls=[]
    async def cycle():
        calls.append('cycle')
        if calls.count('cycle')==1:raise RuntimeError('UJI sementara')
    async def sleep(seconds):
        calls.append(seconds)
        if calls.count('cycle')==2:raise asyncio.CancelledError()
    monkeypatch.setattr(retensi,'satu_siklus',cycle);monkeypatch.setattr(retensi.asyncio,'sleep',sleep)
    with pytest.raises(asyncio.CancelledError):await retensi.jalankan()
    assert calls==['cycle',60,'cycle',60]

@pytest.mark.parametrize('status',['baru','dibaca','selesai'])
async def test_expired_all_statuses_are_deleted(pg,orang,status):
    async with pg() as db:
        n=Notification(tipe='uji',pesan='hapus permanen',status=status,created_at=now_local()-timedelta(days=3));db.add(n);await db.commit();id_=n.id
    async with pg() as db:
        async with db.begin():assert (await retensi.hapus_batch(db))['kabar']==1
    async with pg() as db:assert await db.get(Notification,id_) is None

@pytest.mark.parametrize('physical',[False,True])
async def test_expired_or_deleted_pagination_anchor_is_empty_not_404(pg,orang,monkeypatch,physical):
    from bs4 import BeautifulSoup
    from tests.pg.test_grup_keputusan_http import _klien
    now=now_local();monkeypatch.setattr(retensi,'now_local',lambda:now)
    async with pg() as db:
        notes=[Notification(tipe='uji',pesan=f'ANCHOR-{i}',target_role='admin',created_at=now-timedelta(hours=47)) for i in range(21)]
        db.add_all(notes+[Notification(tipe='uji',pesan='MASIH-BARU',target_role='admin',created_at=now)]);await db.commit()
    async with await _klien(pg,orang['admin']) as c:
        first=BeautifulSoup((await c.get('/kabar?batas=10',headers={'X-Pindah':'1'})).text,'html.parser');href=first.select_one('[data-kb-older]')['href']
        monkeypatch.setattr(retensi,'now_local',lambda:now+timedelta(hours=2))
        if physical:
            async with pg() as db:
                async with db.begin():assert (await retensi.hapus_batch(db))['kabar']==21
        response=await c.get(href,headers={'X-Pindah':'1'});assert response.status_code==200
        doc=BeautifulSoup(response.text,'html.parser');assert not doc.select('[data-kabar-id]')
        assert doc.select_one('.kb')['data-kabar-anchor-hilang']=='1'
        latest=doc.select_one('[data-kb-latest]')['href'];assert 'sebelum=' not in latest and 'sampai=' not in latest
        assert 'MASIH-BARU' in (await c.get(latest,headers={'X-Pindah':'1'})).text
        async with pg() as db:
            with pytest.raises(HTTPException) as e:await svc.ambil(db,await db.get(User,orang['admin']),notes[-1].id)
            assert e.value.status_code==404
