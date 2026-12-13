"""Pengelompokan pintu laporan; tidak membaca atau menghitung transaksi."""
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from app.web.security import butuh_akun

router = APIRouter(tags=["laporan"])
TAB = (("proses", "Riwayat proses"), ("qc", "Riwayat QC"),
       ("laporan", "Laporan periode"), ("audit", "Audit"))
PROSES = (
    ("sosoh", "Penyosohan", "/riwayat-sosoh", "g2"),
    ("giling", "Penggilingan", "/riwayat-giling", "g1"),
    ("pengeringan", "Pengeringan", "/riwayat-pengeringan", "g1"),
)
PROSES_PORTAL = (*PROSES, ("transfer", "Transfer", "/riwayat-transfer", "g1"))
QC = (
    ("gabah-basah", "Gabah basah", "/riwayat-qc/gabah-basah", "g1"),
    ("gabah-kering", "Gabah kering", "/riwayat-qc/gabah-kering", "g1"),
    ("pk-hasil-giling", "PK hasil giling", "/riwayat-qc/pk-hasil-giling", "g1"),
    ("pk-luar", "PK luar", "/riwayat-qc/pk-luar", "g2"),
    ("beras-hasil-sosoh", "Beras hasil sosoh", "/riwayat-qc/beras-hasil-sosoh", "g2"),
)


async def pilihan(akun):
    from app.web.portal.security import CustomerReader
    if isinstance(akun.user,CustomerReader):
        return {"laporan":[("laporan","Laporan","/laporan",None)],"proses":list(PROSES_PORTAL),"qc":list(QC),"audit":[("audit","Transfer kepemilikan","/audit",None)]}
    # Gerbang yang sama dengan halaman lama, memakai peran/gudang efektif.
    from app.web.api import _is_milling_operator, _is_polishing_operator,_is_drying_operator
    izin = {"g1": await _is_milling_operator(akun.user) or await _is_drying_operator(akun.user),
            "g2": await _is_polishing_operator(akun.user)}
    izin['semua']=izin['g1'] or izin['g2']
    return {"laporan": [("laporan", "Laporan", "/laporan", None)],
            "proses": [x for x in PROSES if izin[x[3]]],
            "qc": [x for x in QC if izin[x[3]]],
            "audit": [("audit", "Audit", "/audit", None)] if akun.is_admin else []}


def bagian(path):
    if path == "/laporan": return "laporan"
    if path == "/audit": return "audit"
    if path.startswith("/riwayat-qc/"): return "qc"
    if any(path == x[2] or path.startswith(x[2] + "/") for x in PROSES_PORTAL):
        return "proses"
    return None


async def siapkan(request: Request, konteks: dict):
    aktif = bagian(request.url.path)
    akun = getattr(request.state, "akun", None)
    if not aktif or not akun: return
    from app.web.portal.security import CustomerReader
    portal = isinstance(akun.user, CustomerReader)
    if request.url.path.startswith('/riwayat-transfer') and not portal:
        konteks['MENU_AKTIF'] = 'transfer_pk'
        return
    opsi = await pilihan(akun)
    judul = {"laporan": "Laporan periode", "proses": "Riwayat proses",
             "qc": "Riwayat QC", "audit": "Audit aktivitas"}
    jenis = next((x[0] for x in opsi[aktif] if request.url.path == x[2]
                  or request.url.path.startswith(x[2] + "/")), None)
    detail = any(request.url.path.startswith(x[2] + "/") for x in opsi[aktif])
    konteks["MENU_AKTIF"] = "laporan" if aktif=='laporan' else "laporan_riwayat"
    panduan='lk-panduan'
    if aktif=='qc':panduan='rqd-panduan'
    if aktif=='proses':
        panduan='rpd-panduan' if not detail else {'pengeringan':'rhp-panduan','giling':'rhs-panduan','sosoh':'rhs-panduan','transfer':'rht-panduan','retur-supplier':'rsd-panduan'}.get(jenis,'rpd-panduan')
    if detail:
        parent=next((x for x in opsi[aktif] if x[0]==jenis),None)
        if parent:konteks.setdefault('breadcrumb_induk',dict(nama=('Riwayat '+parent[1]),alamat=parent[2]))
    konteks["LAPORAN_NAV"] = {
        "aktif": aktif, "judul": judul[aktif], "jenis": jenis, "detail": detail,"panduan":panduan,
        "tab": [{"kunci": k, "nama": n, "href": opsi[k][0][2] if opsi[k] else "",
                 "boleh": bool(opsi[k]),"alamat":[x[2] for x in opsi[k]]} for k, n in TAB if k!='laporan'],
        "pilihan": list((PROSES_PORTAL if portal else PROSES) if aktif == "proses" else QC) if aktif in ("proses", "qc") else [],
        "boleh_alamat": [x[2] for x in opsi[aktif]],
    }


@router.get("/laporan-riwayat")
@router.get("/riwayat")
async def masuk(request: Request, tab: str | None = None, jenis: str = "",
                akun=Depends(butuh_akun)):
    """Pintu baru; URL lama tetap menjadi halaman sumber dan penjaga izin."""
    from app.web import riwayat_navigasi_bridge
    if riwayat_navigasi_bridge.aktif():
        return await riwayat_navigasi_bridge.dispatch(request, akun)
    opsi = await pilihan(akun)
    if tab == 'proses' and jenis == 'transfer':
        from app.web.portal.security import CustomerReader
        if not isinstance(akun.user, CustomerReader):
            return RedirectResponse('/transfer-bertahap?tab=riwayat', status_code=303)
    if tab == 'proses' and jenis == 'retur-supplier':
        params = [(k,v) for k,v in request.query_params.multi_items() if k not in ('tab','jenis')]
        return RedirectResponse('/riwayat-retur-supplier' + ('?' + urlencode(params) if params else ''), status_code=303)
    if tab is None:
        tab = next(k for k, _ in TAB if opsi[k])
    if tab not in opsi: raise HTTPException(404, "Bagian tidak ditemukan.")
    if not opsi[tab]: raise HTTPException(403, "Bagian ini tidak tersedia untuk peran Anda.")
    tujuan = next((x[2] for x in opsi[tab] if x[0] == jenis), None)
    if jenis and tujuan is None:
        raise HTTPException(403, "Jenis riwayat ini tidak tersedia untuk peran Anda.")
    tujuan = tujuan or opsi[tab][0][2]
    # Rentang audit, kursor, notifikasi, dan parameter lama tidak dibuang.
    params = [(k, v) for k, v in request.query_params.multi_items()
              if k not in ("tab", "jenis")]
    return RedirectResponse(tujuan + ("?" + urlencode(params) if params else ""), status_code=303)
