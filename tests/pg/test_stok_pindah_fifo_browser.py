"""Stock → Aksi/Pindah stok, ordinary keyboard, count/kg and native writes."""
import os
from pathlib import Path
from decimal import Decimal as D
import pytest
from sqlalchemy import select,func
from playwright.async_api import expect
from app.models import User,Peristiwa
from app.services import stok_pindah_fifo as s
from tests.pg.test_stok_pindah_fifo import setup,sosoh,customer
from tests.pg.test_barang_keluar import _klien
from tests.pg.test_pengeringan_desain_browser import browser
pytestmark=pytest.mark.asyncio

@pytest.mark.parametrize('kind',['broken','menir','reject'])
@pytest.mark.parametrize('role,width',[('operator',390),('operator',1280),('admin',390),('admin',1280)])
async def test_aksi_stok_jumlah_karung_dan_peran_existing(pg,sosoh,kind,role,width):
    f=await setup(pg,sosoh,kind)
    async with pg() as db:
        u=await db.get(User,sosoh['user']);u.role=role;dest=await customer(db);await db.commit()
    async with await _klien(pg,sosoh['user'],'fifo-'+kind+role,mode='operator' if role=='operator' else 'admin') as c:
        async with browser(c,width) as page:
            await page.goto('https://uji/stok-produk/detail?jenis='+kind+'&gudang=g2')
            sources=page.locator('section[aria-labelledby="judul-sumber-kepemilikan"] details')
            await expect(sources).to_be_visible();assert not await sources.evaluate('e=>e.open')
            row=page.locator('tr[data-bentuk-stok="Kemasan"]').first
            action=row.locator('details.produk-aksi>summary');await action.focus();await action.press('Enter')
            await expect(row).to_contain_text('Pindah stok')
            link=row.locator('[data-pindah-kepemilikan]');await link.focus();await link.press('Enter')
            await expect(page.locator('[data-kepemilikan-sumber]')).to_be_visible()
            await expect(page.locator('[data-kod-isi]')).to_contain_text('FIFO')
            if role=='operator':
                await expect(page.locator('[data-kod-isi]')).to_contain_text('Admin atau Super Admin')
                assert await page.locator('button',has_text='Konfirmasi pindah').count()==0
            else:
                await expect(page.locator('input[name=quantity]')).to_have_attribute('step','1')
                await page.get_by_label('Cari pelanggan tujuan').fill('FIFO sintetis')
                await page.get_by_role('button',name='Cari pelanggan',exact=True).click()
                await page.locator('select[name=destination]').select_option('jasa:'+str(dest))
                await page.locator('input[name=quantity]').fill('10')
                await page.locator('textarea').fill('Kesepakatan uji privat')
                await page.get_by_role('button',name='Periksa perpindahan',exact=True).focus();await page.keyboard.press('Enter')
                await expect(page.locator('[data-kod-isi]')).to_contain_text('499,00 kg')
                await expect(page.locator('[data-kod-isi]')).to_contain_text('20 → 10 karung')
                await page.get_by_role('checkbox').focus();await page.keyboard.press('Space')
                await page.get_by_role('button',name='Konfirmasi pindah kepemilikan',exact=True).focus();await page.keyboard.press('Enter')
                await expect(page.locator('[data-kod-status]')).to_contain_text('dipindahkan secara FIFO')
                await expect(page.locator('[data-kod-isi]')).to_contain_text('10 karung')
            assert not await page.evaluate('document.documentElement.scrollWidth>innerWidth')
            await page.screenshot(path=str(Path(os.environ['KARUNG_OUT'])/f'ownership-{kind}-{role}-{width}.png'),full_page=True)
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(Peristiwa).where(Peristiwa.jenis==s.OP))==(1 if role=='admin' else 0)

@pytest.mark.parametrize('form,shape,step,n,kg',[('otomatis','Kemasan otomatis','1','2','100.00'),('curah','Curah','0.01','0.55','0.55')])
async def test_alokasi_otomatis_dan_sisa_curah_satuan_terpisah(pg,sosoh,form,shape,step,n,kg):
    f=await setup(pg,sosoh,'menir')
    async with pg() as db:
        u=await db.get(User,sosoh['user']);u.role='admin';dest=await customer(db);await db.commit()
    async with await _klien(pg,sosoh['user'],'fifo-auto-'+form,mode='admin') as c:
        async with browser(c,390) as page:
            await page.goto('https://uji/stok-produk/detail?jenis=menir&gudang=g2')
            row=page.locator('tr[data-bentuk-stok="'+shape+'"]');await row.locator('details>summary').click()
            await row.locator('[data-pindah-kepemilikan]').click()
            await expect(page.locator('input[name=quantity]')).to_have_attribute('step',step)
            await page.get_by_label('Cari pelanggan tujuan').fill('FIFO sintetis');await page.get_by_role('button',name='Cari pelanggan',exact=True).click()
            await page.locator('select[name=destination]').select_option('jasa:'+str(dest))
            await page.locator('input[name=quantity]').fill(n)
            await page.get_by_role('button',name='Periksa perpindahan',exact=True).click()
            await page.get_by_role('checkbox').check();await page.get_by_role('button',name='Konfirmasi pindah kepemilikan',exact=True).click()
            await expect(page.locator('[data-kod-status]')).to_contain_text('dipindahkan secara FIFO')
    async with pg() as db:
        event=await db.scalar(select(Peristiwa).where(Peristiwa.jenis==s.s.AWAL))
        assert D(event.muatan['kg'])==D(kg)
