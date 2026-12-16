"""Fingerprint canonicalization across the real PostgreSQL commit boundary."""
from uuid import uuid4
from decimal import Decimal
import pytest
from sqlalchemy import select
from app.models import User,OutgoingItem
from app.services import barang_keluar as bk,siklus_timbang as cycle
from tests.pg.test_barang_keluar import gudang,_stok
from tests.pg.test_siklus_timbang_authority import world,start,BASE
from tests.pg.test_siklus_operator import all_body

def test_exact_decimal_spelling_without_business_rounding():
    assert {cycle.decimal_text(v) for v in ('8000.0','8000.00',8000,Decimal('8E+3'))}=={'8000'}
    assert cycle.decimal_text('8000.01')!='8000'
    assert cycle.decimal_text('123456789012345678901234567890.1234500')=='123456789012345678901234567890.12345'
    assert cycle.decimal_text('-0.000')=='0'
    assert cycle.decimal_text(None) is None

@pytest.mark.asyncio
async def test_normal_save_commit_read_same_fingerprint_real_change_stale_rejected(pg,gudang,monkeypatch):
    monkeypatch.setenv('PADIFLOW_SIKLUS_OPERATOR_V2','1')
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=320)
    async with c:
        first=await start(c,h,rec.rec.id);cid=first['siklus_id']
        done=await c.post('/api/actions/muat-semua',headers=h,json=await all_body(c,rec.rec.id));assert done.status_code==200,done.text
        saved=done.json()['siklus'];fresh=(await c.get(BASE+'/'+cid)).json()
        assert saved['sidik_konteks']==fresh['sidik_konteks'] and saved['sidik_sumber']==fresh['sidik_sumber']
        assert saved['muatan_siklus_sah'] and fresh['muatan_siklus_sah'] and fresh['versi_sumber']==1
        stale=dict(kunci=str(uuid4()),versi_sumber=1,preview_simpan=fresh['preview_simpan'],muatan=[dict(item_id=rec.baris[0].id,berat_kg='8000.00',jumlah_karung=320)])
        async with pg() as db:
            item=await db.get(OutgoingItem,rec.baris[0].id);assert str(item.berat_kg)=='8000.00'
            item.berat_kg=Decimal('7999.99');await db.commit()
        altered=(await c.get(BASE+'/'+cid)).json()
        assert altered['sidik_konteks']!=fresh['sidik_konteks'] and not altered['muatan_siklus_sah']
        denied=await c.post(BASE+'/'+cid+'/konfirmasi-muatan',headers=h,json=stale);assert denied.status_code==409
        async with pg() as db:
            (await db.get(OutgoingItem,rec.baris[0].id)).berat_kg=Decimal('8000.0');await db.commit()
            await bk.tambah_baris(db,user=await db.get(User,gudang['adm']),rec_id=rec.rec.id,baris=bk.BarisPerintah(tipe='finished_goods',sku_id=gudang['sku'],std_id=gudang['std'],jumlah_karung=80))
        done=await c.post('/api/actions/muat-semua',headers=h,json=await all_body(c,rec.rec.id));assert done.status_code==200,done.text
        new=done.json()['siklus'];fresh=(await c.get(BASE+'/'+cid)).json()
        assert new['versi_sumber']==2 and fresh['muatan_siklus_sah'] and new['sidik_konteks']==fresh['sidik_konteks']
        assert new['sidik_sumber']!=saved['sidik_sumber']
        stale['kunci']=str(uuid4());assert (await c.post(BASE+'/'+cid+'/konfirmasi-muatan',headers=h,json=stale)).status_code==409
    assert await _stok(pg,gudang)==0

@pytest.mark.asyncio
async def test_admin_ui_exact_uuid_binding_without_operator_overgrant(pg,gudang,monkeypatch):
    import httpx
    from app.main import app
    from app.config import settings
    from app.web import csrf
    from tests.pg.formulir import cap_formulir
    from tests.pg.test_siklus_timbang_authority import ticket_for
    monkeypatch.setenv('PADIFLOW_SIKLUS_OPERATOR_V2','1')
    monkeypatch.setattr(settings,'teraflow_web_url','https://tera.synthetic.invalid')
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=320)
    async with c:
        cid=(await start(c,h,rec.rec.id))['siklus_id']
        tid=await ticket_for(pg,cid)
        page=await c.get(f'/barang-keluar/{rec.rec.id}/siklus-timbang')
        assert page.status_code==200 and 'data-siklus-bind' not in page.text
        body=dict(kunci=str(uuid4()),versi_sumber=0,tiket_id=tid)
        assert (await c.post(BASE+'/'+cid+'/tautkan-tiket',headers=h,json=body)).status_code==403
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://uji',cookies=c._cycle_admin_cookies) as admin:
            detail=await admin.get('/barang-keluar/'+str(rec.rec.id));assert detail.status_code==200 and f'/barang-keluar/{rec.rec.id}/siklus-timbang' in detail.text
            page=await admin.get(f'/barang-keluar/{rec.rec.id}/siklus-timbang')
            assert page.status_code==200,page.text
            assert 'data-siklus-bind' in page.text and 'data-siklus-submit' not in page.text
            assert f'data-cycle="{cid}"' in page.text and f'data-ticket="{tid}"' in page.text
            done=await admin.post(BASE+'/'+cid+'/tautkan-tiket',headers={csrf.NAMA_HEADER:cap_formulir(admin)},json=body)
            assert done.status_code==200 and done.json()['tiket_id']==tid
            page=await admin.get(f'/barang-keluar/{rec.rec.id}/siklus-timbang')
            assert 'Tautan identitas terkonfirmasi' in page.text and 'data-siklus-bind' not in page.text

@pytest.mark.asyncio
async def test_flag_rollback_blocks_new_ids_but_keeps_resume_and_receipts(pg,gudang,monkeypatch):
    rec,c,h,m=await world(pg,gudang,monkeypatch,bags=320)
    async with c:
        first_body=dict(kunci=str(uuid4()),perintah_id=rec.rec.id)
        first=await c.post(BASE+'/mulai',headers=h,json=first_body);assert first.status_code==200
        monkeypatch.setenv('PADIFLOW_SIKLUS_OPERATOR_V2','0')
        replay=await c.post(BASE+'/mulai',headers=h,json=first_body);assert replay.status_code==200 and replay.json()['receipt']==first.json()['receipt']
        body=dict(kunci=str(uuid4()),perintah_id=rec.rec.id,baru=True,siklus_sebelumnya=first.json()['siklus_id'])
        denied=await c.post(BASE+'/mulai',headers=h,json=body);assert denied.status_code==409
        assert (await c.get(BASE+'/'+first.json()['siklus_id'])).status_code==200
    from app.models.siklus_timbang import SiklusTimbang
    from sqlalchemy import func
    async with pg() as db:assert await db.scalar(select(func.count()).select_from(SiklusTimbang))==1
    assert await _stok(pg,gudang)==10000
