"""Kontrak presentasi pelanggan: panel baca dan arti catatan, tanpa writer."""
from types import SimpleNamespace as NS
from bs4 import BeautifulSoup
from jinja2 import Environment, FileSystemLoader
from app.web.portal.presentation import read_only
from app.web.portal.catatan_bobot import tampilkan
from app.web.portal.kerangka import DETAIL


def test_qc_beras_mempunyai_panel_sah_dan_pilihan_invalid_kembali_ringkasan():
    html='''<main data-rqd-beras><nav hidden data-rqd-beras-tabs role="tablist">'''+''.join(
        f'<a id="qc-tab-{k}" role="tab" aria-controls="qc-panel-{k}" href="?tab_qc={k}">{k}</a>'
        for k in ('ringkasan','sampel','sesi','asal'))+'''</nav>
        <div data-qc-sosoh><section id="qc-sosoh"><h2>Mutu</h2>MD 110,21</section>
        <section><h2>Riwayat sampel dan hasil QC</h2>LAB-1</section></div>
        <template data-rqd-rice-origin><p>POL-1</p></template></main>'''
    for tab,selected in [('sampel','sampel'),('invalid','ringkasan')]:
        s=BeautifulSoup(read_only(html,f'/riwayat-qc/beras-hasil-sosoh/POL-1?tab_qc={tab}'),'html.parser')
        assert len(s.select('[role=tabpanel]'))==4
        assert not s.select_one('[role=tablist]').has_attr('hidden')
        assert s.select_one('[aria-selected=true]')['id']=='qc-tab-'+selected
        assert s.select_one('[aria-selected=true]')['tabindex']=='0'
        assert 'LAB-1' in s.select_one('#qc-panel-sampel').get_text()
        assert 'POL-1' in s.select_one('#qc-panel-asal').get_text()
        assert not s.select_one('#qc-panel-'+selected).has_attr('hidden')


def test_template_kerangka_hanya_struktur_dan_kontrol_baca():
    env=Environment(loader=FileSystemLoader(['app/web/templates','hmu_tampilan/templates']))
    s=BeautifulSoup(env.get_template('portal/_rincian_kerangka.html').render(DETAIL_KERANGKA=DETAIL),'html.parser')
    assert len(s.select('template'))==len(DETAIL)
    for t in s.select('template'):
        assert t.h1 and t.table and t.select('thead th')
        assert not t.select('form,input,[data-post],[data-aksi]')
        for a in t.select('[role=tab]'):
            assert a['data-portal-tab-param'] in ('tab_detail','tab_qc')


def test_kosong_terfilter_mempertahankan_kolom_dan_catatan_bukan_angka():
    s=BeautifulSoup(read_only('<section><table><thead><tr><th>Kode</th><th>Berat</th></tr></thead><tbody></tbody></table><p class="pelanggan-kosong">Tidak cocok dengan filter</p></section>','/barang-keluar'),'html.parser')
    assert s.select_one('tbody td')['colspan']=='2'
    assert 'Tidak cocok dengan filter' in s.select_one('tbody').get_text()
    assert s.select('thead th') and not s.select('tbody td')[0].get_text().isdigit()


def test_catatan_bobot_tidak_menebak_kasus_atau_penyelesaian_dari_selisih():
    env=Environment(loader=FileSystemLoader(['app/web/templates','hmu_tampilan/templates']))
    values=dict(berat_acuan_kg=10000,berat_barang_kg=9750.25,selisih_kg=-249.75,
        keterangan='Catatan asli: periksa nota',catatan='Pembahasan dengan pelanggan')
    ctx=dict(request=NS(url=NS(path='/barang-masuk/1')),timbang=values,tiket=NS(sebab_bobot='Input manual'))
    s=BeautifulSoup(tampilkan('<div class="penerimaan-detail"><header class="penerimaan-kepala"></header></div>',ctx,env),'html.parser')
    section=s.select_one('.portal-catatan-bobot')
    assert section and 'Catatan asli: periksa nota' in section.get_text()
    assert 'belum tersedia sebagai catatan terstruktur' in section.get_text()
    assert '-249,75' in section.get_text() and values['selisih_kg']==-249.75
    assert not s.select('form,button')


def test_kembali_memilih_daftar_milik_keluarga_dan_dokumen_bukan_laporan_petugas():
    html='''<div><a class="riwayat-detail__back" href="/barang-saya">← Kembali ke Barang saya</a>
    <a class="rhs-back" href="/riwayat-qc/beras-hasil-sosoh">← Kembali ke daftar QC beras</a>
    <div class="rhs-tools"><a data-utuh href="/laporan">Laporan periode</a></div></div>'''
    s=BeautifulSoup(read_only(html,'/riwayat-qc/beras-hasil-sosoh/POL-1'),'html.parser')
    backs=[a for a in s.select('a') if a.get_text(strip=True).startswith('← Kembali')]
    assert len(backs)==1 and backs[0]['href']=='/pelanggan/riwayat-qc/beras-hasil-sosoh'
    assert s.select_one('.rhs-tools a').get_text()=='Dokumen'
    assert not s.select_one('.rhs-tools a').has_attr('data-utuh')
