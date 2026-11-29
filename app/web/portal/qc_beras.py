"""Susun panel baca QC beras tanpa menjalankan pengikat/editor petugas."""
from urllib.parse import parse_qs, urlsplit


def ringkas(s, base):
    path = urlsplit(base).path.removeprefix('/pelanggan')
    if not path.startswith('/riwayat-qc/beras-hasil-sosoh/'):
        return s
    root = s.select_one('[data-rqd-beras]')
    nav = root.select_one('[data-rqd-beras-tabs]') if root else None
    data = root.select_one('[data-qc-sosoh]') if root else None
    if not nav or not data:
        return s
    root['class']=[*root.get('class',[]),'pelanggan-detail']
    if root.h1:root.h1.string='Pemeriksaan mutu beras'
    for action in root.select('[data-rqd-proses-aksi]'):action.decompose()
    active = parse_qs(urlsplit(base).query).get('tab_qc', ['ringkasan'])[0]
    panels = {}
    nav.attrs.pop('hidden', None)
    for a in nav.select('[role=tab]'):
        key = a['aria-controls'].removeprefix('qc-panel-')
        panel = s.new_tag('section', attrs={'id': a['aria-controls'],
            'role': 'tabpanel', 'aria-labelledby': a['id']})
        if key != active:
            panel['hidden'] = ''
        a['aria-selected'] = 'true' if key == active else 'false'
        a['tabindex'] = '0' if key == active else '-1'
        panels[key] = panel
        root.append(panel)
    if active not in panels:
        panels['ringkasan'].attrs.pop('hidden', None)
        first = nav.select_one('[aria-controls=qc-panel-ringkasan]')
        first['aria-selected'] = 'true'
        first['tabindex'] = '0'
    for section in list(data.find_all('section', recursive=False)):
        title = section.h2.get_text(' ', strip=True) if section.h2 else ''
        key = ('sampel' if title == 'Riwayat sampel dan hasil QC' else
               'sesi' if title == 'Estimasi waktu dan hasil tiap garapan' else 'ringkasan')
        panels[key].append(section.extract())
    data.decompose()
    origin = root.select_one('template[data-rqd-rice-origin]')
    if origin:
        for child in list(origin.contents):
            panels['asal'].append(child.extract())
        origin.decompose()
    for key, label in [('sampel', 'Belum ada sampel yang tercatat.'),
                       ('sesi', 'Pemetaan sesi belum tersedia dari catatan ini.')]:
        if not panels[key].get_text(strip=True):
            note = s.new_tag('p', attrs={'class': 'pelanggan-redup'})
            note.string = label
            panels[key].append(note)
    return s
