from datetime import timedelta
import pytest
from sqlalchemy import select,update
from app.database import now_local
from app.models import Notification
from app.models.portal import PortalNotificationRead
from app.services import retensi_kabar as retensi
from tests.pg.test_portal_pelanggan import portal,client,token
from tests.pg.test_riwayat_qc_detail import qc
from tests.pg.test_halaman_bertahap import _sidik
pytestmark=pytest.mark.asyncio

async def test_portal_expiry_uses_same_cutoff_and_preserves_owner_scope(pg,portal,monkeypatch):
    now=now_local();monkeypatch.setattr(retensi,'now_local',lambda:now)
    async with pg() as db:
        await db.execute(update(Notification).where(Notification.id==portal.notices[0].id).values(created_at=now-timedelta(days=3)))
        n=Notification(tipe='hasil_proses',table_name='milling_process',record_id=portal.process[0]['giling'],pesan='Kabar tepat 48 jam',created_at=now-timedelta(hours=48));db.add(n);await db.commit();id_=n.id
    before=await _sidik(pg)
    async with client(portal.accounts[0]) as c:
        response=await c.get('/pelanggan/kabar');assert response.status_code==200
        assert 'Kabar tepat 48 jam' in response.text and 'Hasil milik A' not in response.text
        assert '2 hari (48 jam)' in response.text
        assert 'Rahasia seluruh pabrik' not in response.text and 'Kabar rahasia B' not in response.text
        r=await c.post('/pelanggan/kabar/status',data={'_csrf':token(response),'id':portal.notices[0].id,'status':'dibaca'})
        assert r.status_code==404
    assert await _sidik(pg)==before
    async with pg() as db:
        assert await db.get(Notification,portal.notices[0].id) is not None
        assert not list(await db.scalars(select(PortalNotificationRead)))
    async with pg() as db:
        async with db.begin():assert (await retensi.hapus_batch(db))['kabar']==1
    async with pg() as db:assert await db.get(Notification,id_) is not None
