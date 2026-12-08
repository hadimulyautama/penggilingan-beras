"""Satu pembaca pelanggan per permintaan; sesi/hak pengguna tetap di pintu native."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import socket
import time
from contextlib import suppress
from pathlib import Path

import httpx

log = logging.getLogger(__name__)
_PROSES: asyncio.subprocess.Process | None = None
_KLIEN: httpx.AsyncClient | None = None
_KUNCI: bytes | None = None
_TERPAKAI = False


def _aktif() -> bool:
    return os.environ.get("PADIFLOW_RUST_PELANGGAN", "1") == "1"


def _rahasia() -> str:
    from app.web.security import _kunci
    return hmac.new(_kunci(), b"padiflow:rust:pelanggan:v1", hashlib.sha256).hexdigest()


async def mulai() -> None:
    global _PROSES, _KLIEN, _KUNCI
    binary = Path(os.environ.get("PADIFLOW_RUST_BIN", "/app/bin/padiflow-pelanggan-reader"))
    if not _aktif() or not binary.is_file() or _PROSES is not None:
        return
    from hmu_identitas.ruang_data import klaim_sesi
    try:
        claims = klaim_sesi()
        if not claims:
            return
        if "PADIFLOW_RUST_PORT" in os.environ:
            port = int(os.environ["PADIFLOW_RUST_PORT"])
        else:
            # Setiap worker native punya anak/pool terbatas sendiri. Nonce
            # kesiapan menolak proses asing bila port direbut sesudah reserve.
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
        secret = _rahasia()
    except (ValueError, RuntimeError):
        return
    if not 1024 <= port <= 65535:
        return
    from app.config import settings
    instance = secrets.token_hex(16)
    env = {**os.environ, "PADIFLOW_RUST_SECRET": secret, "TOKIO_WORKER_THREADS": "2",
           "HMU_COMPANY_ID": str(claims["company_id"]), "HMU_RUANG_DATA": claims["ruang_id"],
           "DB_MAX_CONNECTIONS":"2", "APP_ENV": "production", "APP_DEBUG": "false", "PADIFLOW_RUST_INSTANCE": instance,
           "DATABASE_URL": settings.database_url,"APP_TIMEZONE":settings.app_timezone,
           "APP_URL":f"http://127.0.0.1:{port}","SERVER_SHUTDOWN_TIMEOUT":"2",
           "APP_KEY":"base64:"+base64.b64encode(hashlib.sha256((secret+":app-key").encode()).digest()).decode()}
    try:
        _PROSES = await asyncio.create_subprocess_exec(
            str(binary), "serve", "--host", "127.0.0.1", "--port", str(port), env=env,
        )
        _KLIEN = httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=3,
                                  trust_env=False, limits=httpx.Limits(max_connections=4))
        _KUNCI = secret.encode()
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if _PROSES.returncode is not None:
                break
            try:
                response = await _KLIEN.get("/api/readiness", headers={"x-reader-instance":instance}, timeout=min(3, max(.01, deadline-time.monotonic())))
                data = response.json()
                if (response.status_code == 200 and data.get("instance") == instance
                        and data.get("contract") == 1 and data.get("database") == "read-only-ready"
                        and data.get("framework") == "laravel-rust/0.2.0"):
                    log.info("Pembaca pelanggan Laravel Rust siap; database baca-saja, pool maksimal 2")
                    return
            except (httpx.HTTPError, ValueError, AttributeError):
                pass
            await asyncio.sleep(.1)
    except (OSError, ValueError):
        log.warning("Pembaca Rust belum siap; pelanggan memakai pembaca native")
    await tutup()


async def tutup() -> None:
    global _PROSES, _KLIEN, _KUNCI
    proses, klien = _PROSES, _KLIEN
    _PROSES = _KLIEN = _KUNCI = None
    if klien is not None:
        await klien.aclose()
    if proses is not None and proses.returncode is None:
        with suppress(ProcessLookupError):
            proses.terminate()
        try:
            await asyncio.wait_for(proses.wait(), timeout=3)
        except asyncio.TimeoutError:
            with suppress(ProcessLookupError):
                proses.kill()
            await proses.wait()




def _pilihan(data):
    if not isinstance(data,list):raise ValueError("Daftar berbeda")
    seen=set()
    for row in data:
        if (not isinstance(row,dict) or set(row)!={"value","label"}
                or not isinstance(row["value"],str) or not row["value"].isascii()
                or not row["value"].isdigit() or not 0<int(row["value"])<=2147483647
                or row["value"] in seen or not isinstance(row["label"],str)):
            raise ValueError("Pilihan berbeda")
        seen.add(row["value"])
    return data

async def baca(user):
    global _TERPAKAI
    # Pintu sesi dan can_see_financials diperiksa dahulu oleh route native.
    if not _aktif() or _KLIEN is None or _KUNCI is None or _PROSES is None or _PROSES.returncode is not None:return None
    from hmu_identitas.ruang_data import klaim_sesi
    claims=klaim_sesi()
    if not claims:return None
    from app.peran import can_see_financials
    if not can_see_financials(user):return None
    proof={**claims,"actor":user.id,"exp":int(time.time())+2,"path":"/api/actions/pelanggan-kledo","contract":1,"ability":"pelanggan-kledo:baca"}
    encoded=base64.urlsafe_b64encode(json.dumps(proof,separators=(",",":")).encode()).decode().rstrip("=")
    sig=base64.urlsafe_b64encode(hmac.new(_KUNCI,encoded.encode(),hashlib.sha256).digest()).decode().rstrip("=")
    try:
        response=await _KLIEN.get("/api/v1/pelanggan-kledo",headers={"x-reader-proof":encoded,"x-reader-signature":sig})
        if response.status_code!=200:return None
        rows = _pilihan(response.json())
        if not _TERPAKAI:
            log.info("GET pilihan pelanggan dijawab Laravel for Rust; izin native tetap diperiksa")
            _TERPAKAI = True
        return rows
    except (httpx.HTTPError,ValueError,TypeError,KeyError,OverflowError):return None


def _acuan(data):
    if (not isinstance(data, dict)
            or set(data) != {"pemasok", "pelanggan", "silo", "pengering"}
            or any(not isinstance(rows, list) or any(not isinstance(x, str) for x in rows)
                   for rows in data.values())):
        raise ValueError("Kontrak acuan berbeda")
    return data


async def baca_acuan(user):
    # pengguna_aksi memeriksa sesi, produk dan ruang sebelum fungsi ini.
    # Acuan memang tersedia bagi operator juga; jangan memakai izin finansial
    # milik pemilih pelanggan. Kegagalan satu kelompok mengembalikan seluruh
    # pembacaan ke native, bukan menghasilkan daftar kosong atau gabungan basi.
    if (not _aktif() or os.environ.get("PADIFLOW_RUST_ACUAN", "1") != "1"
            or _KLIEN is None or _KUNCI is None or _PROSES is None
            or _PROSES.returncode is not None):
        return None
    from hmu_identitas.ruang_data import klaim_sesi
    claims = klaim_sesi()
    if not claims:
        return None
    proof = {**claims, "actor": user.id, "exp": int(time.time()) + 2,
             "path": "/api/acuan", "contract": 1, "ability": "acuan:baca"}
    encoded = base64.urlsafe_b64encode(json.dumps(proof, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = base64.urlsafe_b64encode(hmac.new(_KUNCI, encoded.encode(), hashlib.sha256).digest()).decode().rstrip("=")
    try:
        response = await _KLIEN.get("/api/v1/acuan", headers={"x-reader-proof": encoded, "x-reader-signature": sig})
        if response.status_code != 200:
            return None
        return _acuan(response.json())
    except (httpx.HTTPError, ValueError, TypeError, KeyError, OverflowError):
        return None


def _lini(data):
    if not isinstance(data, list):
        raise ValueError("Daftar lini berbeda")
    previous = 0
    for row in data:
        if (not isinstance(row, dict) or set(row) != {"value", "label", "warehouse_id"}
                or type(row["value"]) is not int or not previous < row["value"] <= 2147483647
                or type(row["warehouse_id"]) is not int or not 0 < row["warehouse_id"] <= 2147483647
                or not isinstance(row["label"], str)):
            raise ValueError("Kontrak lini berbeda")
        previous = row["value"]
    return data


async def baca_lini(user, jenis):
    # Jenis baru/kustom tetap melalui pembaca native. Jenis+gudang diperiksa
    # oleh route sebelum capability diterbitkan dan sebelum hasil menuju UI.
    if (jenis not in {"pengeringan", "penggilingan", "penyosohan"} or not _aktif()
            or os.environ.get("PADIFLOW_RUST_LINI", "1") != "1"
            or _KLIEN is None or _KUNCI is None or _PROSES is None
            or _PROSES.returncode is not None):
        return None
    from hmu_identitas.ruang_data import klaim_sesi
    claims = klaim_sesi()
    if not claims:
        return None
    proof = {**claims, "actor": user.id, "exp": int(time.time()) + 2,
             "path": "/api/actions/lini-produksi?jenis=" + jenis,
             "contract": 1, "ability": "lini-produksi:baca"}
    encoded = base64.urlsafe_b64encode(json.dumps(proof, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = base64.urlsafe_b64encode(hmac.new(_KUNCI, encoded.encode(), hashlib.sha256).digest()).decode().rstrip("=")
    try:
        response = await _KLIEN.get("/api/v1/lini-produksi", headers={
            "x-reader-proof": encoded, "x-reader-signature": sig, "x-reader-jenis": jenis})
        if response.status_code != 200:
            return None
        return _lini(response.json())
    except (httpx.HTTPError, ValueError, TypeError, KeyError, OverflowError):
        return None
