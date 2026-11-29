"""Tautan filter kosong bukan ID; proyeksi Kabar tidak mengubah status baca."""
from urllib.parse import parse_qs, urlsplit

import pytest
from bs4 import BeautifulSoup
from fastapi import HTTPException

from app.web.portal.kabar import cursor, tautan
from app.web.portal.presentation import read_only


@pytest.mark.parametrize('value', [None, '', 'None'])
def test_cursor_kosong_termasuk_tautan_dokumen_lama(value):
    assert cursor(value) is None


def test_cursor_lain_tetap_ketat():
    assert cursor('42') == 42
    with pytest.raises(HTTPException) as exc:
        cursor('bukan-id')
    assert exc.value.status_code == 422


def test_tautan_tab_mempertahankan_jenis_dan_menghapus_cursor_kosong():
    url = tautan({'jenis': 'hasil_proses', 'sebelum': '12', 'pelanggan_id': '99',
                  'pemilik': 'jasa', 'aksi': 'lain'}, tab='belum', batas=30, sebelum=None)
    assert urlsplit(url).path == '/kabar'
    assert parse_qs(urlsplit(url).query) == {
        'jenis': ['hasil_proses'], 'tab': ['belum'], 'batas': ['30']}
    assert tautan({}, tab='', sebelum=None) == '/kabar'
    assert parse_qs(urlsplit(tautan({}, sebelum=10)).query) == {'sebelum': ['10']}


@pytest.mark.parametrize('query,title', [
    ('', 'Tidak ada kabar'), ('?tab=belum', 'Tidak ada kabar belum dibaca'),
    ('?jenis=hasil_proses&tab=belum', 'Tidak ada kabar yang cocok')])
def test_keadaan_kosong_dan_kontrol_baca_tetap_bermakna(query, title):
    html = '''<section class="kb"><nav class="kontrol-tab"><a href="/kabar">Semua</a>
      <a href="/kabar?tab=belum">Belum dibaca (0)</a></nav>
      <form method="get" action="/kabar" class="kb-kind"><input name="tab" type="hidden" value="belum">
      <label for="kb-jenis">Jenis</label><select id="kb-jenis" name="jenis"><option>Semua jenis</option></select><button>Terapkan</button></form>
      <form method="post" action="/kabar/status"><input type="hidden" name="status" value="dibaca"><button>Tandai semua dibaca</button></form>
      <div class="kb-empty"><h2>Tidak ada kabar</h2><p>Tidak ada kabar yang sesuai.</p></div></section>'''
    s = BeautifulSoup(read_only(html, '/kabar' + query), 'html.parser')
    assert s.h1.get_text() == 'Kabar' and s.select_one('.kb-empty h2').get_text() == title
    assert s.select_one('[data-portal-kabar-tabs] a')['href'] == '/pelanggan/kabar'
    form = s.select_one('.pelanggan-filter-catatan')
    assert form['action'] == '/pelanggan/kabar' and form.select_one('label select')
    post = s.select_one('form[method=post]')
    assert post['action'] == '/pelanggan/kabar/status'
    assert post.select_one('[name=status]')['value'] == 'dibaca'
    assert not s.select('script, [data-post]')
