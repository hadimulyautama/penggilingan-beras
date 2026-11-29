"""Kontrak baca Kabar pelanggan; status baca tetap ditulis jalur asalnya."""
from urllib.parse import parse_qsl, urlencode, urlsplit
from fastapi import HTTPException


def tautan(query, **params):
    # Request native membawa identitas scope dari server. Tautan filter hanya
    # membawa pilihan baca, bukan mengulang identitas itu sebagai input URL.
    values = {k: v for k, v in {**dict(query), **params}.items()
              if k in ('tab', 'jenis', 'batas', 'sebelum') and v not in (None, '')}
    return '/kabar' + ('?' + urlencode(values) if values else '')


def cursor(value):
    # Template lama pernah menulis urlencode(None). Dokumen/tab yang sudah
    # terbuka harus tetap bisa membaca setelah upgrade; ID lain tetap ketat.
    if value in (None, '', 'None'):
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        raise HTTPException(422, 'Identitas tidak valid.')


def ringkas(s, base):
    if urlsplit(base).path.removeprefix('/pelanggan') != '/kabar':
        return s
    root = s.select_one('.kb')
    if root is None:
        return s
    root['class'] = [*root.get('class', []), 'pelanggan-halaman']
    header = s.new_tag('header', attrs={'class': 'pelanggan-sapaan'})
    heading = s.new_tag('h1'); heading.string = 'Kabar'; header.append(heading)
    root.insert(0, header)
    nav = root.select_one('.kontrol-tab')
    if nav:
        nav['class'] = [*nav.get('class', []), 'portal-tabs']
        nav['data-portal-kabar-tabs'] = ''
    form = root.select_one('form.kb-kind')
    if form:
        form['class'] = [*form.get('class', []), 'pelanggan-filter-catatan']
        label, select = form.select_one('label'), form.select_one('select')
        if label and select:
            label.append(select.extract())
        button = form.select_one('button')
        if button:
            button['class'] = [*button.get('class', []), 'btn']
    empty = root.select_one('.kb-empty')
    if empty:
        query = dict(parse_qsl(urlsplit(base).query))
        if query.get('jenis'):
            empty.h2.string = 'Tidak ada kabar yang cocok'
            empty.p.string = 'Coba jenis lain atau buka Semua jenis.'
        elif query.get('tab') == 'belum':
            empty.h2.string = 'Tidak ada kabar belum dibaca'
            empty.p.string = 'Kabar yang sudah dibaca tetap tersedia pada tab Semua.'
        else:
            empty.h2.string = 'Tidak ada kabar'
            empty.p.string = 'Kabar terkait barang Anda akan tampil setelah dicatat.'
    return s
