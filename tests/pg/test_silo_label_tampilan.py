"""Label/antrean saja; reader dan seluruh angka transaksi tetap baseline."""
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
import hashlib

from bs4 import BeautifulSoup
import pytest
from sqlalchemy import select,func

from app.models import Silo,User,PkGudang2Intake,PkPurchaseBatch,PkTumpukanToSilo,Peristiwa,ActivityLog
from app.penggilingan.gudang2 import service as g2
from app.services import berjalan,alur_beranda,jasa
from app.services.identitas_pekerjaan import lengkapi
from app.services.label_bobot_tampilan import label_bobot,status_bobot
from tests.pg.test_gudang2_operator_pg import gudang2
from tests.pg.test_pk_karung import dunia,batch_baru,pindah
from tests.pg.test_halaman_bertahap import _sidik

pytestmark=pytest.mark.asyncio


async def kartu(db,**kwargs):
    async def asal(sid):return await berjalan._isian_silo(db,sid)
    rows=await berjalan._kartu_silo_g2(db,asal,**kwargs)
    await lengkapi(db,rows)
    return {r.kode:r for r in rows}


def render_silo(rows):
    from app.web.tampilan import templates
    g=dict(id='g2',nama='Gudang 2',silos=rows,terisi=sum(r['terisi'] for r in rows),
           stok=dict(label='PK',nilai='0',sat='kg',ket='Fixture'),dryers=[],fungsi='Penyosohan',
           masuk=dict(label='PK masuk',nilai='0',sat='kg',ket='Fixture'),langkah=[])
    return templates.env.get_template('_beranda_alur.html').render(alur_gudang=[g],detail_gudang=True)


@pytest.mark.parametrize('kg',[Decimal('0'),Decimal('0.005'),Decimal('0.009'),Decimal('0.01'),Decimal('1.25')])
async def test_saldo_nyata_tampilan_tidak_mengubah_angka_dan_aksi(pg,gudang2,pemasok,kg):
    uid=gudang2['user'].id
    if kg:
        async with pg() as db:
            u,b,it=await batch_baru(db,(uid,pemasok.id),n=10,w=kg*10,kode='PKB-LABEL-FINITE')
            await pindah(db,u,it,1,'A',kunci_kiriman='uji-label-nyata')
    sebelum=await _sidik(pg)
    async with pg() as db:
        sid=await db.scalar(select(Silo.id).where(Silo.nama_silo=='Silo A'))
        raw=await g2.hitung_stok_silo(db,sid)
        rows=await kartu(db)
        home=next(r for r in await alur_beranda.daftar_silo(db,'g2') if r['id']==sid)
        assert raw==float(kg) and home['kg']==raw
        assert ('Silo A'in rows)==(kg>=Decimal('.01'))
        assert home['terisi']==(kg>=Decimal('.01'))
        assert home['status_tampilan']==('terisi' if kg>=Decimal('.01') else 'kosong')
        assert home['bobot']==label_bobot(kg)+' kg'
        if kg>=Decimal('.01'):
            row=rows['Silo A']
            assert row.utama==(label_bobot(kg),'kg')
            assert row.aksi=='mulai_penyosohan' and row.pilihan
            assert row.kepemilikan=='pabrik' and row.pemilik_ids==(None,)
        assert await g2.hitung_stok_silo(db,sid)==raw
    assert await _sidik(pg)==sebelum


@pytest.mark.parametrize('kg',[Decimal('-.005'),Decimal('-.01'),Decimal('-1.25'),None,float('nan'),float('inf')])
async def test_anomali_terlihat_kedua_daftar_dan_tidak_menawarkan_mulai(pg,gudang2,monkeypatch,kg):
    async with pg() as db:
        sid=await db.scalar(select(Silo.id).where(Silo.nama_silo=='Silo A'))
        asli=g2.hitung_stok_silo
        async def saldo(db,ident,**kw):return kg if ident==sid else await asli(db,ident,**kw)
        monkeypatch.setattr(g2,'hitung_stok_silo',saldo)
        monkeypatch.setattr(alur_beranda,'hitung_stok_silo',saldo)
        row=(await kartu(db))['Silo A']
        home=next(r for r in await alur_beranda.daftar_silo(db,'g2') if r['id']==sid)
        assert home['status_tampilan']==status_bobot(kg)
        assert row.aksi is None and row.pilihan==[] and row.nota
        assert 'mulai' not in row.keadaan.lower()
        from app.services.kelompok_kerja import bagi
        assert row in bagi(berjalan.Berjalan(transit=[row])).tindakan
        assert row.utama==(label_bobot(kg),'kg')
        html=BeautifulSoup(render_silo([home]),'html.parser')
        summary=html.select_one('summary')
        assert home['peringatan_bobot'] in summary.get_text()
        assert 'Kosong' not in summary.get_text()
        assert html.select_one('a[href*="/pekerjaan?"]')


async def test_peringatan_pemilik_positif_tidak_dihilangkan(pg,gudang2,monkeypatch):
    async with pg() as db:
        sid=await db.scalar(select(Silo.id).where(Silo.nama_silo=='Silo A'))
        asli=g2.hitung_stok_silo
        async def saldo(db,ident,**kw):return .01 if ident==sid else await asli(db,ident,**kw)
        async def tidak_jelas(db,ident):return set()
        monkeypatch.setattr(g2,'hitung_stok_silo',saldo)
        monkeypatch.setattr(jasa,'pemilik_silo_g2',tidak_jelas)
        row=(await kartu(db))['Silo A']
        assert row.kepemilikan=='periksa' and row.pemilik_ids==()
        assert row.utama==('0,01','kg')


async def test_mode_portal_mempertahankan_kartu_dan_label_lama(pg,gudang2,pemasok):
    async with pg() as db:
        u,b,it=await batch_baru(db,(gudang2['user'].id,pemasok.id),n=10,w=Decimal('.09'),kode='PKB-PORTAL-PARITY')
        await pindah(db,u,it,1,'A')
        staff=await kartu(db)
        portal=await kartu(db,tampilan_staf=False)
        assert 'Silo A'not in staff and 'Silo A'in portal
        assert portal['Silo A'].utama==('0','kg')
        assert portal['Silo A'].isi=='Bahan campuran · 0 kg'


async def test_customer_caller_mematikan_mode_staf_meski_scope_none(pg,monkeypatch):
    calls=[]
    async def empty(*a,**kw):return berjalan.Berjalan()
    async def g2empty(*a,**kw):calls.append(kw);return berjalan.Berjalan()
    monkeypatch.setattr(berjalan,'untuk_gudang1',empty)
    monkeypatch.setattr(berjalan,'untuk_gudang2',g2empty)
    async with pg() as db:await berjalan.untuk_pelanggan(db,999,scope=None)
    assert calls[0]['tampilan_silo_staf'] is False


async def test_tiga_simpan_native_identik_dengan_atau_tanpa_baca_tampilan_lalu_koreksi(pg,dunia):
    async with pg() as db:
        u,b,it=await batch_baru(db,dunia,n=3,w=100,kode='PKB-LABEL-SAVE')
        a=await g2.get_g2_silo(db,'A');db.add(Silo(nama_silo='Silo C',warehouse_id=a.warehouse_id))
        await db.commit();uid,iid,bid=u.id,it.id,b.id
    async def jejak(db,baca):
        u,it=await db.get(User,uid),await db.get(PkGudang2Intake,iid)
        hasil=[]
        for nama in ('A','B','C'):
            r=await pindah(db,u,it,1,nama,commit=False,kunci_kiriman='uji-label:'+nama)
            hasil.append((r.berat_kg,r.sisa_tumpukan_intake,r.sisa_karung))
            if baca:await kartu(db);await alur_beranda.daftar_silo(db,'g2')
        stok=[await g2.hitung_stok_silo(db,(await g2.get_g2_silo(db,n)).id) for n in ('A','B','C')]
        jumlah=[await db.scalar(select(func.count()).select_from(t)) for t in (Peristiwa,PkTumpukanToSilo,ActivityLog)]
        return hasil,stok,jumlah
    async with pg() as db:asli=await jejak(db,False);await db.rollback()
    async with pg() as db:
        assert await jejak(db,True)==asli
        await db.commit()
        b=await db.get(PkPurchaseBatch,bid);b.berat_total_kg=Decimal('99.99');await db.commit()
        await g2.resinkron_intake_g2(db)
        values=(await db.scalars(select(PkTumpukanToSilo.berat_kg).where(PkTumpukanToSilo.pk_gudang2_intake_id==iid))).all()
        assert [float(v)for v in values]==[33.33]*3
    sebelum=await _sidik(pg)
    async with pg() as db:await kartu(db);await alur_beranda.daftar_silo(db,'g2')
    assert await _sidik(pg)==sebelum
