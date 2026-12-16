"""Pre-weigh click contract: HTTP entry, actor/session/replay, no peer mock acceptance."""
import asyncio
import pytest
from sqlalchemy import select,func
from app.models import OutgoingRecord,User
from app.models.siklus_timbang import SiklusTimbang,JejakSiklusTimbang
from app.config import settings
from app.web import csrf
from hmu_identitas.model import Akun
from tests.pg.test_barang_keluar import gudang,_stok,_tiket
from tests.pg.test_siklus_timbang_authority import world,admin_post
from tests.pg.test_siklus_operator import all_body
from uuid import uuid4
pytestmark=pytest.mark.asyncio

async def test_preweigh_page_then_click_replay_before_normative_load(pg,gudang,monkeypatch):
    monkeypatch.setenv('PADIFLOW_SIKLUS_OPERATOR_V2','1')
    monkeypatch.setattr(settings,'teraflow_web_url','https://tera.synthetic.invalid')
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=320)
    async with c:
        detail=await c.get('/barang-keluar/'+str(rec.rec.id))
        assert detail.status_code==200 and '/siklus-timbang' in detail.text
        for _ in range(2):
            page=await c.get(f'/barang-keluar/{rec.rec.id}/siklus-timbang')
            assert page.status_code==200,page.text
            assert 'data-siklus-submit' in page.text and rec.rec.kode in page.text
            assert 'siklus-timbang-mulai.js' in page.text
        async with pg() as db:assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==0
        assert await _stok(pg,gudang)==10000
        # Refreshing rendered pages refreshes the session-bound CSRF cap.
        from tests.pg.formulir import cap_formulir
        h={csrf.NAMA_HEADER:cap_formulir(c)}
        body=dict(kunci=str(uuid4()),perintah_id=rec.rec.id)
        responses=await asyncio.gather(*[c.post('/api/actions/siklus-timbang/mulai',headers=h,json=body) for _ in range(2)])
        assert all(r.status_code==200 for r in responses),[r.text for r in responses]
        state=responses[0].json();cid=state['siklus_id']
        assert all(r.json()['siklus_id']==cid and r.json()['receipt']==state['receipt'] for r in responses)
        assert state['sumber'] is None and state['tiket_id'] is None
        # An independent form intent resumes the same physical identity.
        resumed=await c.post('/api/actions/siklus-timbang/mulai',headers=h,json={**body,'kunci':str(uuid4())})
        assert resumed.status_code==200 and resumed.json()['siklus_id']==cid
        conflict=await c.post('/api/actions/siklus-timbang/mulai',headers=h,json={**body,'baru':True})
        assert conflict.status_code==409
        done=await c.post('/api/actions/muat-semua',headers=h,json=await all_body(c,rec.rec.id))
        assert done.status_code==200,done.text
        assert done.json()['siklus']['siklus_id']==cid
        assert done.json()['siklus']['sumber']['muatan'][0]['berat_kg']=='8000'
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==1
        assert await db.scalar(select(func.count()).select_from(JejakSiklusTimbang).where(JejakSiklusTimbang.operasi=='mulai'))==2
    assert await _stok(pg,gudang)==2000

async def test_no_auto_identity_from_save_or_old_draft(pg,gudang,monkeypatch):
    monkeypatch.setenv('PADIFLOW_SIKLUS_OPERATOR_V2','1')
    monkeypatch.setattr(settings,'teraflow_web_url','https://tera.synthetic.invalid')
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=320)
    async with c:
        done=await c.post('/api/actions/muat-semua',headers=h,json=await all_body(c,rec.rec.id))
        assert done.status_code==200 and 'siklus' not in done.json()
        before=await _stok(pg,gudang)
        page=await c.get(f'/barang-keluar/{rec.rec.id}/siklus-timbang')
        assert page.status_code==409 and 'manual' in page.text
        from tests.pg.formulir import cap_formulir
        denied=await c.post('/api/actions/siklus-timbang/mulai',headers={csrf.NAMA_HEADER:cap_formulir(c)},json=dict(kunci=str(uuid4()),perintah_id=rec.rec.id))
        assert denied.status_code==409 and 'manual' in denied.json()['detail']
    async with pg() as db:assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==0
    assert await _stok(pg,gudang)==before==2000

async def test_preweigh_session_role_csrf_and_config_fail_closed(pg,gudang,monkeypatch):
    monkeypatch.setenv('PADIFLOW_SIKLUS_OPERATOR_V2','1')
    monkeypatch.setattr(settings,'teraflow_web_url','https://tera.synthetic.invalid')
    rec,c,h,m=await world(pg,gudang,monkeypatch)
    async with c:
        body=dict(kunci=str(uuid4()),perintah_id=rec.rec.id)
        assert (await admin_post(c,'/api/actions/siklus-timbang/mulai',body)).status_code==403
        bad=await c.post('/api/actions/siklus-timbang/mulai',headers={csrf.NAMA_HEADER:'invalid'},json=body)
        assert bad.status_code==403
        monkeypatch.setattr(settings,'teraflow_web_url','javascript:unsafe')
        bad=await c.get(f'/barang-keluar/{rec.rec.id}/siklus-timbang')
        assert bad.status_code==409 and 'belum' in bad.text
        monkeypatch.setattr(settings,'teraflow_web_url','https://tera.synthetic.invalid')
        async with pg() as db:
            akun=await db.scalar(select(Akun).where(Akun.user_id==gudang['op']));akun.token_version+=1;await db.commit()
        assert (await c.post('/api/actions/siklus-timbang/mulai',headers=h,json=body)).status_code in (401,403)
    async with pg() as db:assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==0
    assert await _stok(pg,gudang)==10000

async def test_flag_off_and_manual_ticket_keep_preweigh_closed(pg,gudang,monkeypatch):
    monkeypatch.setattr(settings,'teraflow_web_url','https://tera.synthetic.invalid')
    rec,c,h,m=await world(pg,gudang,monkeypatch)
    async with c:
        monkeypatch.setenv('PADIFLOW_SIKLUS_OPERATOR_V2','0')
        assert (await c.get(f'/barang-keluar/{rec.rec.id}/siklus-timbang')).status_code==404
        page=await c.get('/barang-keluar/'+str(rec.rec.id));assert '/siklus-timbang' not in page.text
        monkeypatch.setenv('PADIFLOW_SIKLUS_OPERATOR_V2','1')
        tid=await _tiket(pg,'KLR-OLD-DRAFT-KEEP')
        async with pg() as db:
            (await db.get(OutgoingRecord,rec.rec.id)).timbangan_transaksi_id=tid;await db.commit()
        assert (await c.get(f'/barang-keluar/{rec.rec.id}/siklus-timbang')).status_code==409
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==0
        assert (await db.get(OutgoingRecord,rec.rec.id)).timbangan_transaksi_id==tid
    assert await _stok(pg,gudang)==10000
