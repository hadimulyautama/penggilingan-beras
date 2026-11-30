"""Pembacaan berulang hanya selama menyusun kerangka navigasi netral.

Tidak aktif pada handler, GET isi, POST, atau lintas permintaan. Predicate
native tetap pemilik keputusan; pagar setiap transaksi DB tetap berjalan.
"""
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
from inspect import signature


@dataclass
class _Pembacaan:
    aktif: bool = False
    hasil: dict = field(default_factory=dict)


_pembacaan = ContextVar('metadata_kerangka_native', default=None)


def mulai():
    state = _Pembacaan()
    return state, _pembacaan.set(state)


def selesai(lingkup):
    state, token = lingkup
    # Task yang mewarisi context tidak boleh mempertahankan snapshot setelah
    # pembentuk registry selesai/gagal/dibatalkan.
    state.aktif = False
    state.hasil.clear()
    _pembacaan.reset(token)


def baca_sekali(fungsi):
    tanda = signature(fungsi)

    @wraps(fungsi)
    async def baca(*args, **kwargs):
        state = _pembacaan.get()
        if state is None or not state.aktif:
            return await fungsi(*args, **kwargs)
        bound = tanda.bind(*args, **kwargs)
        bound.apply_defaults()
        nilai = []
        for nama, value in bound.arguments.items():
            if nama == 'user':
                # Semua masukan aktor yang dibaca ketiga predicate ikut
                # kunci. Pergantian aktor, peran atau gudang membaca ulang.
                value = (type(value), getattr(value, 'id', None),
                         value.role, getattr(value, 'default_warehouse_id', None))
            elif value is not None and type(value) not in (str, int, bool):
                return await fungsi(*args, **kwargs)
            nilai.append((nama, value))
        key = (fungsi, tuple(nilai))
        if key not in state.hasil:
            hasil = await fungsi(*args, **kwargs)
            # Hanya nilai keputusan primitif; tidak menyimpan ORM, hak baru,
            # exception, saldo, data transaksi, atau hasil parsial.
            if type(hasil) is not bool or not state.aktif:
                return hasil
            state.hasil[key] = hasil
        return state.hasil[key]

    return baca
