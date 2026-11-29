"""Satu label pelanggan; tidak mengganti DTO native atau angka transaksi."""
from decimal import Decimal,InvalidOperation
import re
from app.services.label_bobot_tampilan import label_bobot


def bahan_pengeringan(k,detail):
    rows=detail.get('statistik') or []
    teks=rows[0][1] if rows else None
    if detail.get('batch_jumlah')==0:
        return 'Belum tercatat'
    if not isinstance(teks,str) or not detail.get('batch_jumlah'):
        return teks
    # Jangan mengubah kalimat menunggu timbang menjadi nol. Angka mentah
    # sudah ada dari pembaca riwayat yang sama; keterangan sumber tetap utuh.
    try:
        nilai=Decimal(str(getattr(k,'bahan_kg',None)))
    except (InvalidOperation,ValueError,TypeError):
        return teks
    if not nilai.is_finite():
        return teks
    angka=label_bobot(nilai)
    if nilai<0 and not angka.startswith('-'):
        angka='-'+angka
    return re.sub(r'(?<![\w\d])[-+]?\d[\d.,]*(?=\s+kg\b)',lambda _:angka,teks,count=1)
