"""Pembatas percobaan masuk — per nama pengguna DAN per alamat IP.

Sampai 11 September 2026 halaman masuk menerima percobaan tanpa batas sama
sekali. Seluruh daftar sandi bisa dicoba satu per satu, dan tak ada satu baris
pun di mana pun yang mencatat bahwa itu sedang terjadi. Temuan QA P-S-04.

**Di berkas SQLite sementara, bukan di Postgres dan bukan di memori proses.**
`app/server.py` menjalankan sampai empat proses web dalam satu kontainer.
Hitungan di memori membuat batas 5 kali menjadi sampai 20 kali, tergantung
proses mana yang kebetulan menjawab. Berkasnya berada di direktori sementara
yang sama dengan penanda cache, jadi hilang saat kontainer berhenti; itu bukan
kerugian. Tanpa `HMU_GERBANG_MASUK` (lokal, uji) hitungannya di memori.

**Pasangan nama+IP, bukan salah satunya saja.** Mengunci berdasarkan nama saja
memberi penyerang cara mengunci orang lain: cukup salah ketik lima kali atas
nama korbannya, dan korbannya tak bisa bekerja. Mengunci berdasarkan IP saja
mengunci seluruh gudang, yang keluar lewat satu sambungan yang sama.

**Alamatnya dari `X-Real-IP`** (lihat `alamat`): di Railway `request.client`
adalah alamat proxy, sehingga pasangan di atas diam-diam menjadi nama saja.
"""
from __future__ import annotations

import ipaddress
import logging
import os
import sqlite3
import time

log = logging.getLogger("gerbang_masuk")

#: Percobaan gagal berturut-turut sebelum ditahan.
BATAS_GAGAL = 5

#: Lama penahanan (detik). Cukup panjang untuk membuat penebakan tak ada
#: gunanya, cukup pendek untuk tidak menghukum orang yang benar-benar lupa —
#: ia bisa menunggu sambil menelepon Super Admin.
JEDA_DETIK = 300

#: Hitungan dilupakan sesudah ini bila tak ada percobaan baru.
UMUR_DETIK = 900

#: Nama terpanjang yang disimpan; kolom akun paling panjang 80 huruf.
_NAMA_MAKS = 128

_SKEMA = """
CREATE TABLE IF NOT EXISTS gagal (nama TEXT NOT NULL, ip TEXT NOT NULL, waktu REAL NOT NULL);
CREATE INDEX IF NOT EXISTS gagal_kunci ON gagal (nama, ip, waktu);
CREATE INDEX IF NOT EXISTS gagal_waktu ON gagal (waktu);
CREATE TABLE IF NOT EXISTS generasi (nama TEXT PRIMARY KEY, versi INTEGER NOT NULL);
"""

_sambungan: dict[str, sqlite3.Connection] = {}


def alamat(request) -> str:
    """Alamat pengunjung untuk kunci pembatas.

    Di Railway hanya `X-Real-IP` yang dipakai: proxy menimpa salinan kiriman
    pengunjung. `X-Forwarded-For` tidak dijamin Railway, jadi tidak dibaca.
    Di luar Railway tak ada proxy yang menimpanya, jadi headernya diabaikan.
    Panggilan jaringan dalam tak membawa header ini dan memakai alamat soket.

    IPv6 dipotong ke /64: satu pelanggan internet memegang seluruh blok itu,
    dan tanpa potongan ini ia bisa berganti alamat di setiap percobaan.
    """
    soket = request.client.host if request.client else ""
    if not os.environ.get("RAILWAY_ENVIRONMENT_ID"):
        return soket
    nilai = request.headers.getlist("x-real-ip")
    if len(nilai) != 1:
        return soket
    try:
        ip = ipaddress.ip_address(nilai[0].strip())
    except ValueError:
        return soket
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network((int(ip), 64), strict=False))
    return str(ip)


def _nama(username: str) -> str:
    return (username or "").strip().lower()[:_NAMA_MAKS]


def _kunci(username: str, ip: str) -> tuple[str, str]:
    return (_nama(username), (ip or "").strip())


def _buka(lokasi: str) -> sqlite3.Connection:
    db = _sambungan.get(lokasi)
    if db is None:
        # Tunggu paling lama 0,5 detik: pemanggilnya event loop.
        db = sqlite3.connect(lokasi, timeout=0.5, isolation_level=None,
                             check_same_thread=False)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=OFF")
            db.executescript(_SKEMA)
        except sqlite3.Error:
            db.close()
            raise
        _sambungan[lokasi] = db
    return db


def _di_semua(kerja) -> list:
    """Kerjakan di berkas bersama dan di memori proses; hasil yang berhasil saja.

    Memori hanya berisi kegagalan yang tak bisa ditulis ke berkas. Keduanya
    selalu dibaca dan dihapus bersama: berkas yang terkunci tulis masih bisa
    dibaca, dan membaca berkas saja berarti kegagalan itu tak pernah dihitung.
    Gangguan berkas tak boleh menutup pintu masuk seluruh pabrik.
    """
    hasil = []
    for lokasi in (os.environ.get("HMU_GERBANG_MASUK"), ":memory:"):
        if lokasi:
            try:
                hasil.append(kerja(_buka(lokasi)))
            except sqlite3.Error:
                log.exception("Hitungan masuk bersama terganggu")
    return hasil


def boleh_coba(username: str, ip: str) -> float | None:
    """None bila boleh mencoba; selain itu sisa detik penahanan."""
    # Jam monotonik berlaku untuk seluruh mesin, jadi sama di semua proses.
    kini = time.monotonic()
    baris = _di_semua(lambda db: db.execute(
        "SELECT COUNT(*), MAX(waktu) FROM gagal WHERE nama=? AND ip=? AND waktu>?",
        (*_kunci(username, ip), kini - UMUR_DETIK)).fetchone())
    if sum(jumlah for jumlah, _ in baris) < BATAS_GAGAL:
        return None
    sisa = JEDA_DETIK - (kini - max(waktu for _, waktu in baris if waktu is not None))
    return sisa if sisa > 0 else None


def catat_gagal(username: str, ip: str) -> None:
    kini = time.monotonic()

    def kerja(db):
        db.execute("DELETE FROM gagal WHERE waktu<=?", (kini - UMUR_DETIK,))
        db.execute("INSERT INTO gagal VALUES (?,?,?)", (*_kunci(username, ip), kini))

    lokasi = os.environ.get("HMU_GERBANG_MASUK")
    if lokasi:
        try:
            return kerja(_buka(lokasi))
        except sqlite3.Error:
            log.exception("Hitungan masuk bersama terganggu; dicatat di memori proses")
    kerja(_buka(":memory:"))


def _lupakan(username: str, ip: str) -> None:
    _di_semua(lambda db: db.execute(
        "DELETE FROM gagal WHERE nama=? AND ip=?", _kunci(username, ip)))


def catat_berhasil(username: str, ip: str) -> None:
    """Masuk yang berhasil menghapus hitungannya.

    Tanpa ini, orang yang salah ketik empat kali lalu berhasil masuk tetap
    membawa empat hitungan itu, dan satu salah ketik berikutnya di hari yang
    sama menguncinya.
    """
    _lupakan(username, ip)


def catat_sandi_benar(username: str, ip: str) -> None:
    """Sandinya BENAR tetapi masuknya tetap ditolak — pintu peran, bukan sandi.

    Hitungan di sini menjaga satu hal saja: penebakan sandi. Sandi yang sudah
    terbukti benar bukan tebakan, jadi penolakan sesudah itu tidak boleh
    menambah hitungan — dan hitungan yang sudah ada pun luruh, dengan alasan
    yang sama seperti `catat_berhasil`.

    QA 24 September 2026 (c) butir 1: operator Gudang 1 membuka app Meja lima
    kali, sandinya benar tiap kali, ditolak karena perannya — lalu Pos
    Produksi DAN app Gudang 2, kedua app yang sah baginya, menjawab "Terlalu
    banyak percobaan" selama lima menit. Ia tak pernah sekali pun salah ketik.
    """
    _lupakan(username, ip)


def bersihkan() -> None:
    """Kosongkan seluruh hitungan. Dipakai uji; tak dipanggil aplikasi."""
    _di_semua(lambda db: db.executescript("DELETE FROM gagal; DELETE FROM generasi;"))


def pakai_generasi(username: str, versi: int) -> None:
    """Buka penahanan nama ini bila admin menaikkan generasinya.

    Generasi terakhir dicatat bersama hitungannya. Bila dicatat per proses,
    tiap proses akan menghapus hitungan bersama sekali lagi.
    """
    nama = _nama(username)

    def sama(db) -> bool:
        baris = db.execute("SELECT versi FROM generasi WHERE nama=?", (nama,)).fetchone()
        return (baris[0] if baris else 0) == versi

    def kerja(db):
        if sama(db):
            return  # Jalan biasa: tanpa kunci tulis.
        # Diperiksa ulang di dalam kunci: proses lain mungkin baru menerapkannya,
        # dan hitungan yang tercatat sesudah itu tak boleh ikut terhapus.
        db.execute("BEGIN IMMEDIATE")
        try:
            if not sama(db):
                db.execute("DELETE FROM gagal WHERE nama=?", (nama,))
                db.execute("INSERT OR REPLACE INTO generasi VALUES (?,?)", (nama, versi))
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
    _di_semua(kerja)
