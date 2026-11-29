"""Label bobot saja; tidak menghasilkan angka untuk transaksi."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def _desimal(nilai):
    if nilai is None or isinstance(nilai, bool):
        return None
    try:
        angka = Decimal(str(nilai))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return angka if angka.is_finite() else None


def status_bobot(nilai):
    """Klasifikasi tampilan saja. Negatif sekecil apa pun tetap anomali."""
    angka = _desimal(nilai)
    if angka is None:
        return 'tidak_tersedia'
    if angka < 0:
        return 'negatif'
    return 'kosong' if angka < Decimal('0.01') else 'terisi'


def peringatan_bobot(status):
    return {'negatif': 'Saldo negatif. Periksa catatan sumber dan pemakaian.',
            'tidak_tersedia': 'Bobot belum tersedia. Periksa catatan sumber.'}.get(status, '')


def label_bobot(nilai):
    angka = _desimal(nilai)
    if angka is None:
        return '—'
    if abs(angka) < Decimal('0.01'):
        angka = Decimal('0.00')
    else:
        angka = angka.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return format(angka, ',.2f').replace(',', '_').replace('.', ',').replace('_', '.')
