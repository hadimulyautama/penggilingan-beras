"""Batas tanggal pilihan baru tiket armada; riwayat dan tautan tetap utuh."""
from datetime import timedelta
from app.database import now_local


UMUR_PILIHAN_TIKET_HARI = 14


def tanggal_awal_pilihan_tiket():
    """Tepat 14 hari masih ditawarkan, memakai tanggal lokal aplikasi."""
    return now_local().date() - timedelta(days=UMUR_PILIHAN_TIKET_HARI)
