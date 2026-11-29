"""QC milik sendiri dan seluruh panel baca tetap di bawah pagar pelanggan."""
from datetime import timedelta
from decimal import Decimal
import pytest
from bs4 import BeautifulSoup
from sqlalchemy import select,text
from app.database import now_local
from app.models import PolishingProcess,PolishingSiloUsage,SampelQcSosoh,PkPurchaseBatch,PkGudang2Intake
from tests.pg.test_portal_pelanggan import portal,client
from tests.pg.test_riwayat_qc_detail import qc
from tests.pg.test_portal_transaksi_detail import transaksi

pytestmark=pytest.mark.asyncio

async def samples(pg,portal):
    async with pg() as db:
        for i in (0,1):
            proc=await db.get(PolishingProcess,portal.process[i]['sosoh'])
            for selesai in (False,True):
                db.add(SampelQcSosoh(polishing_process_id=proc.id,jenis='medium',
                    waktu_sampel=proc.waktu_mulai,dicatat_pada=now_local(),pengambil_id=proc.created_by,
                    pemeriksa_id=proc.created_by if selesai else None,hasil_pada=now_local() if selesai else None,
                    md=Decimal('110.21') if selesai else None,catatan_lab=f'LAB-MILIK-{i}' if selesai else None))
        await db.commit()

async def test_qc_beras_own_foreign_pending_and_all_panels(pg,portal):
    await samples(pg,portal)
    async with client(portal.accounts[0]) as c:
        for tab in ('ringkasan','sampel','sesi','asal'):
            r=await c.get('/pelanggan/riwayat-qc/beras-hasil-sosoh/POL-PORTAL-0?tab_qc='+tab)
            assert r.status_code==200
            s=BeautifulSoup(r.text,'html.parser');main=s.select_one('#isi-pelanggan')
            assert len(main.select('[role=tabpanel]'))==4
            assert 'LAB-MILIK-0' in main.get_text() and 'LAB-MILIK-1' not in main.get_text()
            assert not main.select('[data-qc-editor],[data-qc-baru],form[method=post]')
            assert not main.select_one('#qc-panel-'+tab).has_attr('hidden')
        assert (await c.get('/pelanggan/riwayat-qc/beras-hasil-sosoh/POL-PORTAL-1')).status_code==404

async def test_qc_beras_mixed_source_stays_denied(pg,portal):
    await samples(pg,portal)
    async with pg() as db:
        proc=await db.get(PolishingProcess,portal.process[0]['sosoh'])
        usage=await db.scalar(select(PolishingSiloUsage).where(PolishingSiloUsage.polishing_process_id==proc.id))
        when=proc.waktu_mulai-timedelta(seconds=1)
        batch=PkPurchaseBatch(kode_batch='PKB-FOREIGN-MIX',jasa_id=portal.orders[1].id,berat_total_kg=100,
            tanggal_pembelian=when.date(),waktu_pembelian=when,input_by=proc.created_by)
        db.add(batch);await db.flush()
        db.add(PkGudang2Intake(sumber_tipe='beli_luar',pk_purchase_batch_id=batch.id,tujuan='silo',silo_id=usage.silo_id,
            berat_kg=100,hpp_per_kg=0,tanggal_masuk=when.date(),waktu_masuk=when,input_by=proc.created_by,jasa_id=portal.orders[1].id))
        await db.commit()
    async with client(portal.accounts[0]) as c:
        assert (await c.get('/pelanggan/riwayat-qc/beras-hasil-sosoh/POL-PORTAL-0')).status_code==404
        assert 'POL-PORTAL-0' not in (await c.get('/pelanggan/riwayat-qc/beras-hasil-sosoh')).text

async def test_filter_empty_retains_tables_and_receiving_provenance(pg,portal,transaksi):
    # Fixture pembanding yang nyata: baseline resep punya tara 249,75 tetapi
    # tidak punya nota. Tara tidak boleh dipakai sebagai selisih nota.
    async with pg() as db:
        await db.execute(text('UPDATE timbangan_transaksi SET berat_acuan_kg=10000,selisih_kg=-249.75 WHERE id=:id'),
            {'id':transaksi['masuk']['GABAH_KERING']})
        await db.commit()
    async with client(portal.accounts[0]) as c:
        for path in ('/pelanggan/barang-masuk?cari=NIHIL-TEST','/pelanggan/barang-keluar?q=NIHIL-TEST'):
            r=await c.get(path);assert r.status_code==200
            s=BeautifulSoup(r.text,'html.parser');main=s.select_one('#isi-pelanggan')
            assert 'cocok dengan filter' in main.get_text()
            assert main.select('table thead th,.masuk-kepala')
        r=await c.get('/pelanggan/barang-masuk/'+str(transaksi['masuk']['GABAH_KERING']))
        s=BeautifulSoup(r.text,'html.parser');card=s.select_one('.portal-catatan-bobot')
        assert card and '9.750,25 kg' in card.get_text() and '249,75 kg' in card.get_text()
        assert 'Sumber bobot:' in s.select_one('.penerimaan-kepala').get_text()
        assert 'tidak otomatis berarti' in card.get_text()

async def modern_return(pg,portal,transaksi):
    """Resep tiket retur pada tabel timbangan tiruan, memakai pemilik existing."""
    from app.models import OutgoingItem
    from app.penggilingan.inventory.models import ReturRincian
    from tests.pg.test_jasa_ketaatan import _tiket
    async with pg() as db:
        # Tabel timbangan tiruan resep lama memakai varchar(10). Ini hanya
        # penyesuaian fixture fresh seperti test_retur_pengajuan; bukan DDL app.
        await db.execute(text('ALTER TABLE timbangan_transaksi ALTER COLUMN arah TYPE varchar(16)'))
        tid=await _tiket(db,kode='RTP-PORTAL-OWN',berat=10,pelanggan_id=portal.owners[0].id,
            jasa_id=portal.orders[0].id,jenis='BERAS_PK')
        await db.execute(text("UPDATE timbangan_transaksi SET arah='RETUR_MASUK' WHERE id=:id"),{'id':tid})
        oid=transaksi['keluar']['selesai']
        item=await db.scalar(select(OutgoingItem).where(OutgoingItem.outgoing_record_id==oid))
        row=ReturRincian(timbangan_transaksi_id=tid,outgoing_record_id=oid,input_by=1,
            muatan=[dict(outgoing_item_id=item.id,item_type=item.item_type,jasa_id=portal.orders[0].id,
                jumlah_karung=0,berat_kg='10',catatan_item='Catatan barang asli')],
            status_pemeriksaan='menunggu_timbang',catatan='Catatan pengembalian asli',
            hasil_pemeriksaan=dict(alasan='Menunggu timbang kedua.',berat_rincian_kg='10',berat_tiket_kg=None,selisih_kg=None,toleransi_kg=None))
        db.add(row);await db.flush();ident=row.id;await db.commit()
    return {'ticket':f'/pelanggan/retur/tiket/{tid}','application':f'/pelanggan/retur/pengajuan/{ident}'}

async def test_modern_return_reads_keep_original_data_and_no_staff_workflow(pg,portal,transaksi):
    paths=await modern_return(pg,portal,transaksi)
    async with client(portal.accounts[0]) as own,client(portal.accounts[1]) as other:
        for path in paths.values():
            r=await own.get(path);assert r.status_code==200
            s=BeautifulSoup(r.text,'html.parser');main=s.select_one('main')
            assert main.h1 and not main.select('form[method=post],input,select,textarea,[data-post]')
            assert 'Isi 0 untuk barang' not in main.get_text() and 'Tindakan saat ini' not in main.get_text()
            assert (await other.get(path)).status_code==404
        assert 'Catatan pengembalian asli' in (await own.get(paths['application'])).text
