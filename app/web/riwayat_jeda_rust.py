"""Transport-only adapter for migrated canonical pause-history readers."""
import os,json,base64,hashlib,hmac,time
from fastapi import HTTPException
from app.web import riwayat_navigasi_bridge as nav
def aktif(jenis="giling"):
    flag={"giling":"PADIFLOW_RIWAYAT_JEDA_RUST","penyosohan":"PADIFLOW_RIWAYAT_JEDA_SOSOH_RUST","pengeringan":"PADIFLOW_RIWAYAT_JEDA_PENGERINGAN_RUST"}.get(jenis)
    return bool(flag and os.environ.get(flag,"0")=="1")
async def baca(request,akun,process_id,*,jenis="giling",rest=False):
    if jenis not in ("giling","penyosohan","pengeringan"):raise HTTPException(403,"Riwayat jeda tidak tersedia untuk konteks ini.")
    prefix,endpoint,ability=("/riwayat-sosoh/","/api/v1/riwayat/jeda-sosoh","riwayat-jeda-sosoh:baca") if jenis=="penyosohan" else ("/riwayat-giling/","/api/v1/riwayat/jeda","riwayat-jeda:baca")
    if rest:
        endpoint,ability=("/api/v1/riwayat/jeda-sosoh-rest","riwayat-jeda-sosoh-rest:baca") if jenis=="penyosohan" else ("/api/v1/riwayat/jeda-giling-rest","riwayat-jeda-rest:baca")
    if jenis=="pengeringan":
        prefix="/riwayat-pengeringan/"
        endpoint="/api/v1/riwayat/jeda-pengeringan-rest" if rest else "/api/v1/riwayat/jeda-pengeringan"
        ability="riwayat-jeda-pengeringan-rest:baca" if rest else "riwayat-jeda-pengeringan:baca"
    purpose="jeda-rest-v1" if rest else "jeda-v1"
    from hmu_identitas.ruang_data import klaim_sesi
    from hmu_identitas import peran
    from app.config import settings
    if nav._KLIEN is None or nav._KUNCI is None or nav._PROSES is None or nav._PROSES.returncode is not None:
        raise HTTPException(503,"Riwayat jeda belum dapat dibaca.")
    claims=klaim_sesi()
    if not claims:raise HTTPException(403,"Riwayat jeda tidak tersedia untuk konteks ini.")
    try:page=str(int(request.query_params.get("halaman_jeda","1")))
    except (TypeError,ValueError):page="1"
    user=akun.user
    payload=dict(actor=int(user.id),account_id=int(akun.id),session_version=int(akun.token_version or 1),process_id=int(process_id),halaman=page,zone=settings.app_timezone,admin=bool(peran.admin_keatas(user.role)),warehouse=user.default_warehouse_id,warehouse_filter=getattr(user,"stock_warehouse_filter",None))
    encoded=nav._b64(json.dumps(payload,ensure_ascii=False,separators=(",",":")).encode())
    path=f"{prefix}{process_id}#{purpose}:"+hashlib.sha256(encoded.encode()).hexdigest()
    proof=nav._b64(json.dumps({**claims,"actor":int(user.id),"exp":int(time.time())+2,"path":path,"contract":1,"ability":ability},separators=(",",":")).encode())
    headers={"x-reader-proof":proof,"x-reader-signature":nav._b64(hmac.new(nav._KUNCI,proof.encode(),hashlib.sha256).digest())}
    import httpx
    try:
        response=await nav._KLIEN.post(endpoint,json={"payload":encoded},headers=headers,follow_redirects=False)
        if response.status_code==403:raise HTTPException(403,"Riwayat jeda tidak tersedia untuk konteks ini.")
        if response.status_code!=200:raise ValueError("Reader failed")
        value=response.json()
        fields={"aksi","petugas","waktu","dicatat","sebab","catatan","alasan","dibatalkan"}
        if (not isinstance(value,dict) or set(value)!={"items","jumlah","halaman","halaman_total"} or not isinstance(value["items"],list)
            or any(type(value[k]) is not int or value[k]<(0 if k=="jumlah" else 1) for k in ["jumlah","halaman","halaman_total"])
            or any(not isinstance(i,dict) or set(i)!=fields or type(i["dibatalkan"]) is not bool or any(not isinstance(i[k],str) for k in fields-{"dibatalkan"}) for i in value["items"])):
            raise ValueError("Reader contract differs")
        request.state.jeda_rust=True
        rest_flag,react_flag,public_kind=("PADIFLOW_RIWAYAT_JEDA_SOSOH_REST","PADIFLOW_RIWAYAT_JEDA_SOSOH_REACT","sosoh") if jenis=="penyosohan" else ("PADIFLOW_RIWAYAT_JEDA_REST","PADIFLOW_RIWAYAT_JEDA_REACT","giling")
        if jenis=="pengeringan":
            rest_flag,react_flag,public_kind="PADIFLOW_RIWAYAT_JEDA_PENGERINGAN_REST","PADIFLOW_RIWAYAT_JEDA_PENGERINGAN_REACT","pengeringan"
        if not rest and os.environ.get(rest_flag)=="1" and os.environ.get(react_flag)=="1":
            request.state.jeda_rest_url=f"/api/padiflow/v1/riwayat/{public_kind}/{process_id}/jeda"
        return value
    except (httpx.HTTPError,ValueError,TypeError,KeyError):
        raise HTTPException(503,"Riwayat jeda belum dapat dibaca.")
def tandai(response,request):
    response.headers["X-PadiFlow-Jeda-Reader"]="laravel-rust/0.2.0" if getattr(request.state,"jeda_rust",False) else "native"
    return response
