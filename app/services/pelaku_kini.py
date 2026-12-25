"""Siapa yang sedang bekerja, untuk dicantumkan pada permintaan ke TeraFlow.

Diisi di satu titik saat sesi pengguna dibaca. Pekerja latar tidak mengisinya;
di sana pelakunya diambil dari catatan yang disampaikan.
"""
from __future__ import annotations

from contextvars import ContextVar

_kini: ContextVar[dict | None] = ContextVar("pelaku_kini", default=None)


def setel(user) -> None:
    _kini.set({"id": user.id, "nama": (user.nama or "")[:120] or None} if user is not None else None)


def baca() -> dict | None:
    return _kini.get()
