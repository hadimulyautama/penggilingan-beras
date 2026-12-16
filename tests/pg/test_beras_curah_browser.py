"""UI native, Chromium resmi Debian, API/PG asli dan fixture curah 25 kg."""
import os,re,json
from pathlib import Path
import pytest
from sqlalchemy import select
from app.models import OutgoingRecord,OutgoingItem
from tests.pg.test_stok_produk_jasa import sosoh_jasa
from tests.pg.test_beras_curah_keluar import siapkan,saldo
from tests.pg.test_barang_keluar import _klien
from tests.pg import test_pengeringan_desain_browser as harness
pytestmark=pytest.mark.asyncio

class ChromiumResmi:
    def __init__(self,pw):self.pw=pw
    async def launch(self):
        binary=os.environ['CURAH_CHROMIUM'];assert Path(binary).is_file()
        return await self.pw.chromium.launch(executable_path=binary)

@pytest.mark.parametrize('width',[390,1280])
async def test_menu_sampai_konfirmasi16_retry_tetap9(pg,sosoh_jasa,monkeypatch,width):
    from playwright.async_api import expect
    g=sosoh_jasa;sku,std,fid=await siapkan(pg,g);key=f'bc:{sku}|{std or ""}'
    monkeypatch.setattr(harness,'mesin',ChromiumResmi)
    out=Path(os.environ['BUKTI_CURAH']);out.mkdir(parents=True,exist_ok=True)
    posts=[]
    def tahap(nama):
        print('CURAH_UI_STAGE '+json.dumps({'width':width,'stage':nama}),flush=True)
    async with await _klien(pg,g['user'],'ui_curah_'+str(width)) as c:
        async with harness.browser(c,width) as page:
            page.on('request',lambda r: posts.append(r.post_data_json) if r.method=='POST' and r.url.endswith('/api/actions/konfirmasi-keluar-cepat') else None)
            await page.goto('https://uji/barang-keluar')
            tahap('entry_loaded')
            await page.locator('[data-bk-buat]>summary').click()
            await page.get_by_role('link',name='Buat perintah barang keluar',exact=True).click()
            await expect(page.get_by_role('heading',name='Buat perintah pengiriman',exact=True)).to_be_visible()
            await page.locator('#draf-pelanggan').fill('Bu Sri')
            await page.locator('#draf-pelanggan-saran button').filter(has_text='Bu Sri').click()
            sel=page.locator('.draf-item select').first
            await sel.locator('option[value="'+key+'"]').wait_for(state='attached')
            await sel.select_option(key)
            await page.locator('.draf-item input[type=number]').fill('16')
            await expect(page.locator('.draf-satuan')).to_have_text('kg')
            await expect(page.locator('#draf-saldo-status')).to_have_text('Saldo diperiksa ulang saat perintah dibuat.')
            await page.screenshot(path=str(out/f'curah-form-{width}.png'),full_page=True)
            await page.locator('#draf-terbitkan').click()
            await page.wait_for_url(re.compile(r'/barang-keluar/\d+$'))
            async with pg() as db:
                rs=list((await db.scalars(select(OutgoingRecord))).all());assert len(rs)==1
                rec=rs[0];rid=rec.id;kode=rec.kode
                assert rec.status=='perintah' and rec.timbangan_transaksi_id is None and rec.kiriman_id is None
            assert await saldo(pg,sku,std)==9
            tahap('order_reserved_16_remaining_9')
            await page.get_by_role('link',name='Konfirmasi barang keluar',exact=True).click()
            actual=page.locator('#aktual_cepat input');await actual.wait_for(state='visible')
            await actual.fill('16')
            await page.locator('#simpan').click()
            await expect(page.get_by_text('Konfirmasi penyerahan',exact=True)).to_be_visible()
            async with page.expect_response(lambda r:r.url.endswith('/api/actions/konfirmasi-keluar-cepat')) as pending:
                await page.get_by_role('button',name='Jumlah benar, barang sudah diserahkan',exact=True).click()
            response=await pending.value;assert response.status==200
            assert len(posts)==1 and posts[0]['baris'][0]['jumlah']==16
            assert await saldo(pg,sku,std)==9
            tahap('actual_committed_16_remaining_9')
            # The native Save flow closes the modal, consumes its history entry,
            # and refreshes the canonical completed-shipment view after the POST.
            # Wait for that contract before testing a separate user reload.
            await page.locator('#lembar').wait_for(state='hidden')
            await page.wait_for_function("""() => {
                const l = document.getElementById('lembar');
                return l && !l.open && !l._menyimpan && !l._riwayat && !l._abaikanBalik;
            }""")
            await page.wait_for_url(re.compile(r'/barang-keluar/'+str(rid)+r'$'))
            await expect(page.locator('[data-riwayat-kiriman] .rk-status')).to_have_text('Terverifikasi')
            await expect(page.locator('[data-riwayat-kiriman] h1')).to_have_text(kode)
            await expect(page.locator('[data-riwayat-kiriman] .rk-number')).to_have_text('16 kg')
            await expect(page.locator(f'#pelanggan-{rid} .rk-item')).to_have_count(1)
            tahap('native_refresh_completed')
            await page.reload()
            await expect(page.locator('[data-riwayat-kiriman] .rk-status')).to_have_text('Terverifikasi')
            await expect(page.locator('[data-riwayat-kiriman] h1')).to_have_text(kode)
            await expect(page.locator('[data-riwayat-kiriman] .rk-number')).to_have_text('16 kg')
            await expect(page.locator(f'#pelanggan-{rid} .rk-item')).to_have_count(1)
            tahap('explicit_refresh_completed')
            await page.screenshot(path=str(out/f'curah-selesai-{width}.png'),full_page=True)
            browser_version=page.context.browser.version
        from app.web import csrf
        from tests.pg.formulir import cap_formulir
        retry=await c.post('/api/actions/konfirmasi-keluar-cepat',json=posts[0],headers={csrf.NAMA_HEADER:cap_formulir(c)})
        assert retry.status_code==400 and await saldo(pg,sku,std)==9
        tahap('replay_rejected_remaining_9')
    async with pg() as db:
        rec=await db.get(OutgoingRecord,rid);it=await db.scalar(select(OutgoingItem).where(OutgoingItem.outgoing_record_id==rid))
        assert rec.status=='selesai' and rec.timbangan_transaksi_id is None
        assert float(it.berat_kg)==16 and it.item_type=='fg_curah' and not it.jumlah_karung
    (out/f'ui-{width}.json').write_text(json.dumps({'engine':os.getenv('CURAH_BROWSER_DIST','official Debian Chromium'),'version':browser_version,'width':width,'start_kg':25,'actual_kg':16,'remaining_kg':9,'replay_status':400,'weighing_ticket':False,'entry':'Barang Keluar → Buat pengiriman → Buat perintah barang keluar → Konfirmasi barang keluar'},indent=2)+'\n')
