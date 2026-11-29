from bs4 import BeautifulSoup
from app.web.portal.navigation import MENU
from app.web.portal.transaksi_detail import ringkas_transaksi
from app.web.tampilan import templates


def test_semua_menu_punya_kerangka_tanpa_saldo_dan_filter_belum_diaktifkan():
    html=templates.env.get_template('portal/_kerangka.html').render(MENU=MENU)
    soup=BeautifulSoup(html,'html.parser')
    for path,label,key in MENU:
        shell=soup.select_one(f'template[data-portal-tujuan="/pelanggan/{path}"]')
        assert shell
        shell=BeautifulSoup(shell.decode_contents(),'html.parser')
        assert shell.h1.get_text()==label
        assert not shell.select('form[method=post],a[href],input[name=_csrf]')
        assert all(x.has_attr('disabled') for x in shell.select('input,select,button'))
        assert '0 kg' not in shell.get_text() and 'tidak ada barang' not in shell.get_text().lower()


def test_judul_penerimaan_hanya_diubah_pada_proyeksi_pelanggan():
    for kode,nama in [('GABAH_KERING','Gabah kering'),('GABAH_BASAH','Gabah basah'),('BERAS_PK','Beras pecah kulit (PK)')]:
        soup=BeautifulSoup(f'<div class="penerimaan-detail"><header class="penerimaan-kepala"><h1>{kode}</h1><p>TIKET-1</p></header></div>','html.parser')
        result=ringkas_transaksi(soup,'/barang-masuk/1')
        assert result.h1.get_text()==nama
        assert 'TIKET-1' in result.get_text()


def test_bacaan_mesin_tidak_disebut_hasil_tes_atau_mengubah_angka():
    macro=templates.env.get_template('portal/_bobot_proses.html').module.kemajuan
    text=BeautifulSoup(macro(dict(maju=.4,kadar_air='16%',target_air='13%'),'latihan'),'html.parser').get_text(' ',strip=True)
    assert 'Bacaan mesin 16%' in text and 'Target 13%' in text
    assert 'Saat ini' not in text and '15,5' not in text
