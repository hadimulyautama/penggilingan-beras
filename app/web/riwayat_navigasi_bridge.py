"""Adaptor transisi HTTP saja; keputusan URL milik Rust, auth tetap kanonis.

Belum diregistrasikan pada file bersama. Tidak ada route/writer/aturan izin baru.
"""
from __future__ import annotations
import asyncio,base64,hashlib,hmac,json,os,secrets,socket,time
from contextlib import suppress
from pathlib import Path
import httpx
from fastapi.responses import Response,JSONResponse
_PROSES=None
_KLIEN=None
_KUNCI=None
_INSTANCE=None

def aktif():
    return os.environ.get("PADIFLOW_RIWAYAT_RUST","0")=="1"

def _b64(value):
    return base64.urlsafe_b64encode(value).decode().rstrip("=")

def _proof(payload,actor,entry_path):
    from hmu_identitas.ruang_data import klaim_sesi
    claims=klaim_sesi()
    if not claims or _KUNCI is None:raise ValueError("Ruang/reader tidak siap")
    path=entry_path+"#riwayat-v1:"+hashlib.sha256(payload.encode()).hexdigest()
    data={**claims,"actor":actor,"exp":int(time.time())+2,"path":path,
          "contract":1,"ability":"riwayat-navigasi:baca"}
    encoded=_b64(json.dumps(data,separators=(",",":")).encode())
    return {"x-reader-proof":encoded,"x-reader-signature":_b64(hmac.new(_KUNCI,encoded.encode(),hashlib.sha256).digest())}

def _port_tetap():
    value=os.environ.get("PADIFLOW_RIWAYAT_RUST_PORT")
    if not value:return None
    if int(os.environ.get("WEB_CONCURRENCY","1"))!=1:
        raise RuntimeError("Port Riwayat tetap hanya untuk satu web worker; gunakan port otomatis")
    port=int(value)
    if not 1024<=port<=65535:raise ValueError("Port Riwayat tidak sah")
    return port

async def mulai():
    global _PROSES,_KLIEN,_KUNCI,_INSTANCE
    if not aktif() or _PROSES is not None:return
    from app.config import settings
    from app.web.security import _kunci
    from hmu_identitas.ruang_data import klaim_sesi
    binary=Path(os.environ.get("PADIFLOW_RIWAYAT_RUST_BIN","/app/bin/padiflow-riwayat-navigasi"))
    claims=klaim_sesi()
    if not binary.is_file() or not claims:return
    port=_port_tetap()
    if port is None:
        with socket.socket() as s:
            s.bind(("127.0.0.1",0));port=s.getsockname()[1]
    if not 1024<=port<=65535:return
    secret=hmac.new(_kunci(),b"padiflow:rust:riwayat-navigasi:v1",hashlib.sha256).hexdigest()
    _KUNCI=secret.encode();_INSTANCE=secrets.token_hex(16)
    env={**os.environ,"PADIFLOW_RUST_SECRET":secret,"PADIFLOW_RUST_INSTANCE":_INSTANCE,
         "HMU_COMPANY_ID":str(claims["company_id"]),"HMU_RUANG_DATA":claims["ruang_id"],
         "DATABASE_URL":settings.database_url,"APP_ENV":"production","APP_DEBUG":"false",
         "APP_KEY":"base64:"+base64.b64encode(hashlib.sha256((secret+":app-key").encode()).digest()).decode(),
         "APP_URL":f"http://127.0.0.1:{port}","TOKIO_WORKER_THREADS":"2","SERVER_SHUTDOWN_TIMEOUT":"2"}
    try:
        _PROSES=await asyncio.create_subprocess_exec(str(binary),"serve","--host","127.0.0.1","--port",str(port),env=env)
        _KLIEN=httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}",trust_env=False,timeout=3,limits=httpx.Limits(max_connections=4,max_keepalive_connections=2))
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            if _PROSES.returncode is not None:break
            try:
                r=await _KLIEN.get("/api/riwayat/readiness",headers={"x-reader-instance":_INSTANCE})
                d=r.json()
                if r.status_code==200 and d.get("instance")==_INSTANCE and d.get("database")=="read-only-ready" and d.get("framework")=="laravel-rust/0.2.0":return
            except (httpx.HTTPError,ValueError):pass
            await asyncio.sleep(.1)
    except (OSError,ValueError):pass
    await tutup()

async def tutup():
    global _PROSES,_KLIEN,_KUNCI,_INSTANCE
    p,c=_PROSES,_KLIEN
    _PROSES=_KLIEN=_KUNCI=_INSTANCE=None
    if c is not None:await c.aclose()
    if p is not None and p.returncode is None:
        with suppress(ProcessLookupError):p.terminate()
        try:await asyncio.wait_for(p.wait(),3)
        except asyncio.TimeoutError:
            with suppress(ProcessLookupError):p.kill()
            await p.wait()

async def dispatch(request,akun):
    # Caller existing tetap Depends(butuh_akun). Jangan panggil dengan akun dari input.
    from app.web.portal.security import CustomerReader
    from app.web.laporan_navigasi import pilihan
    if isinstance(akun.user,CustomerReader):
        return JSONResponse({"detail":"Gateway portal belum dimigrasikan."},status_code=403)
    if (not aktif() or _KLIEN is None or _KUNCI is None or _PROSES is None or _PROSES.returncode is not None):
        return JSONResponse({"detail":"Navigasi riwayat belum tersedia."},status_code=503)
    if request.url.path not in ("/riwayat","/laporan-riwayat"):
        return JSONResponse({"detail":"Bukti aktor tidak sah."},status_code=403)
    opsi=await pilihan(akun)
    allowed={x[0] for x in opsi["proses"]}
    data={"entry_path":request.url.path,"actor":int(akun.user.id),"account_id":int(akun.id),
          "session_version":int(akun.token_version or 1),
          "capability":{"portal":False,"admin":bool(akun.is_admin),"g1":"giling" in allowed,"g2":"sosoh" in allowed},
          "pairs":list(request.query_params.multi_items())}
    encoded=_b64(json.dumps(data,ensure_ascii=False,separators=(",",":")).encode())
    try:
        r=await _KLIEN.post("/api/v1/riwayat/navigasi",json={"payload":encoded},
                            headers=_proof(encoded,data["actor"],data["entry_path"]),follow_redirects=False)
        if r.status_code==303:
            location=r.headers.get("location","")
            if not location.startswith("/") or location.startswith("//"):raise ValueError("Tujuan tidak sah")
            return Response(status_code=303,headers={"location":location,"cache-control":"private, no-store","x-padiflow-riwayat-reader":"laravel-rust/0.2.0"})
        if r.status_code in (403,404,503):
            value=r.json()
            if set(value)!={"detail"} or not isinstance(value["detail"],str):raise ValueError("Kontrak galat tidak sah")
            return JSONResponse(value,status_code=r.status_code,headers={"cache-control":"private, no-store","x-padiflow-riwayat-reader":"laravel-rust/0.2.0"})
    except (httpx.HTTPError,ValueError,TypeError):pass
    return JSONResponse({"detail":"Navigasi riwayat belum tersedia."},status_code=503)
