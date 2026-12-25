"""Pengganti TeraFlow di uji: menjalankan perintah akun pada tabel akun pos timbang uji."""
from sqlalchemy import text

_SASARAN = {"profil": "id = :nilai", "akun": "akun_id = :nilai", "mandiri": "id = :nilai AND akun_id IS NULL",
            "pengguna": "(user_id = :nilai OR akun_id IN (SELECT id FROM produksi_akun WHERE user_id = :nilai))"}


async def terapkan(db, sasaran, nilai, *, putus_sesi=False, aktifkan=False, sandi_hash=None):
    isi = [*(["token_version = token_version + 1"] if putus_sesi else []),
           *(["status = 'aktif'"] if aktifkan else []), *(["password_hash = :sandi"] if sandi_hash else [])]
    await db.execute(text(f"UPDATE timbangan_akun SET {', '.join(isi)} WHERE {_SASARAN[sasaran]}"),
                     {"nilai": nilai, **({"sandi": sandi_hash} if sandi_hash else {})})
