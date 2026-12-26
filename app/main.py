"""Entrypoint HTTP PadiFlow. app.server memisahkan web dari pekerja latar.

Kantor AI berada di layanan sendiri; API internal produksi tetap tersedia.
"""
from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
import hmu_tampilan

from app.config import settings
from app.database import SessionLocal
from app.services.dashboard import dashboard_data
from app.presentasi.dashboard import render_dashboard_html
from app.web.auth import router as auth_router
from app.web.internal import router as internal_router
from app.web.internal_kledo import router as internal_kledo_router
from app.web.aksi_inventory import router as aksi_inventory_router
from app.web.aksi_undo import router as aksi_undo_router
from app.web.laporan import router as laporan_router
from app.web.laporan_navigasi import router as laporan_navigasi_router
from app.web.layar_audit import router as audit_router
from app.web.layar_berjalan import router as berjalan_router
from app.web.pengaturan import router as pengaturan_router
from app.web.perusahaan import router as perusahaan_router
from app.web.mode_uji import router as mode_uji_router
from app.web.layar_gudang import router as gudang_router
from app.web.layar_keputusan import router as keputusan_router
from app.web.layar_kabar import router as kabar_router
from app.web.serah_terima import router as serah_terima_router
from app.web.layar_jasa import router as jasa_router
from app.web.layar_keluar import router as keluar_router
from app.web.kemas_ulang import router as kemas_ulang_router
from app.web.draf_keluar import router as draf_keluar_router
from app.web.layar_retur import router as retur_router
from app.web.layar_retur_asal import router as retur_asal_router
from app.web.penerimaan_manual import router as penerimaan_manual_router
from app.web.retur_supplier import router as retur_supplier_router
from app.web.riwayat_retur_supplier import router as riwayat_retur_supplier_router
from app.web.retur_supplier_koreksi import router as retur_supplier_koreksi_router
from app.web.layar_produk import router as produk_router
from app.web.layar_riwayat import router as riwayat_router
from app.web.koreksi_gudang_penerimaan import router as koreksi_gudang_penerimaan_router
from app.web.penerimaan_ringkas import router as penerimaan_ringkas_router
from app.web.giling_ringkas import router as giling_ringkas_router
from app.web.sosoh_ringkas import router as sosoh_ringkas_router
from app.web.layar_sosoh import router as sosoh_router
from app.web.layar_stok import router as stok_router
from app.web.lihat_sebagai import router as lihat_sebagai_router
from app.web.api import router as api_router
from app.web.pengguna import router as pengguna_router
from app.web.security import (
    AksesDitolak,
    ButuhLogin,
    NAMA_COOKIE,
    akun_opsional,
    buat_token,
    klaim_console,
    umur_sesi_detik,
)
from app.web.tampilan import BASE_DIR, render

logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.monitoring import pengumpul
    pengumpul.mulai()
    from app.web import pelanggan_rust
    from app.web import riwayat_navigasi_bridge
    from app.web import jeda_kondisi_rust
    await pelanggan_rust.mulai()
    try:
        await riwayat_navigasi_bridge.mulai()
        await jeda_kondisi_rust.mulai()
        if settings.peran_proses == 'web':
            yield
        else:
            from app.services.proses_latar import hidup
            async with hidup(app):
                yield
    finally:
        await jeda_kondisi_rust.tutup()
        await riwayat_navigasi_bridge.tutup()
        await pelanggan_rust.tutup()
        await pengumpul.tutup()


app = FastAPI(title="Sistem Penggilingan Beras — Backend", lifespan=lifespan)
from app.web.riwayat_navigasi_frontend import pasang as pasang_riwayat_react
pasang_riwayat_react(app)
from app.web.riwayat_jeda_api import router as riwayat_jeda_api_router
app.include_router(riwayat_jeda_api_router)
from app import monitoring as monitoring_web
from hmu_identitas.monitoring import MonitoringHTTP
app.add_middleware(MonitoringHTTP,pengumpul=monitoring_web.pengumpul,pelaku=monitoring_web.pelaku_state,skrip='/monitoring/aktivitas.js?v='+monitoring_web.VERSI)
app.include_router(monitoring_web.router)
from app.web.pemulihan import router as pemulihan_router
app.include_router(pemulihan_router)
app.include_router(api_router)
# Service worker + halaman /luring (Tahap A rasa native) — dari paket tampilan.
app.include_router(hmu_tampilan.router_pwa(render))
app.include_router(aksi_inventory_router)
app.include_router(aksi_undo_router)
from app.web.aksi_qc_sosoh import router as qc_sosoh_router
app.include_router(qc_sosoh_router)
app.include_router(laporan_router)
app.include_router(laporan_navigasi_router)
from app.web.layar_pekerjaan import router as pekerjaan_router
app.include_router(pekerjaan_router)
from app.web.halaman_bertahap import router as halaman_bertahap_router
app.include_router(halaman_bertahap_router)
app.include_router(berjalan_router)
app.include_router(audit_router)
from app.web.fasilitas import router as fasilitas_router
app.include_router(fasilitas_router)
app.include_router(pengaturan_router)
from app.web.pengaturan_alat_simpan import router as alat_simpan_router
app.include_router(alat_simpan_router)
app.include_router(perusahaan_router)
app.include_router(mode_uji_router)
app.include_router(keputusan_router)
app.include_router(gudang_router)
app.include_router(produk_router)
app.include_router(draf_keluar_router)
app.include_router(kemas_ulang_router)
app.include_router(keluar_router)
from app.web.perbaikan_pengiriman import router as perbaikan_pengiriman_router
app.include_router(perbaikan_pengiriman_router)
from app.web.koreksi_pengiriman import router as koreksi_pengiriman_router
app.include_router(koreksi_pengiriman_router)
from app.web.muatan import router as muatan_router
app.include_router(muatan_router)
from app.web.selesai_muatan import router as selesai_muatan_router
app.include_router(selesai_muatan_router)
from app.web.verifikasi_pengiriman import router as verifikasi_pengiriman_router
app.include_router(verifikasi_pengiriman_router)
app.include_router(retur_router)
app.include_router(retur_asal_router)
app.include_router(penerimaan_manual_router)
app.include_router(retur_supplier_router)
app.include_router(riwayat_retur_supplier_router)
app.include_router(retur_supplier_koreksi_router)
app.include_router(jasa_router)
app.include_router(serah_terima_router)
app.include_router(penerimaan_ringkas_router)
app.include_router(koreksi_gudang_penerimaan_router)
app.include_router(giling_ringkas_router)
app.include_router(sosoh_ringkas_router)
app.include_router(sosoh_router)
from app.web.qc_giling_detail import router as qc_giling_detail_router
app.include_router(qc_giling_detail_router)
from app.web.qc_pk_luar_detail import router as qc_pk_luar_detail_router
app.include_router(qc_pk_luar_detail_router)
app.include_router(riwayat_router)
from app.web.layar_transfer import router as transfer_detail_router
app.include_router(transfer_detail_router)
app.include_router(kabar_router)
app.include_router(stok_router)
app.include_router(lihat_sebagai_router)
app.include_router(internal_router)
from app.web.internal_pengiriman_status import router as pengiriman_status_router
app.include_router(pengiriman_status_router)
app.include_router(internal_kledo_router)
app.include_router(auth_router)
from app.web.masuk_console import router as masuk_console_router
app.include_router(masuk_console_router)
from app.web.portal.auth import router as portal_auth_router
from app.web.portal.routes import router as portal_router
from app.web.portal.pwa import router as portal_pwa_router
app.include_router(portal_pwa_router)
app.include_router(portal_auth_router)
app.include_router(portal_router)
from app.web.portal.admin import router as portal_admin_router
app.include_router(portal_admin_router)
app.include_router(pengguna_router)
#: Berkas statis: milik aplikasi (manifest.json) di depan, paket tampilan
#: (app.css, aksi.js, pindah.js, ikon) di belakang. Aturan cache-nya — setahun
#: untuk alamat bercap `?v=`, sejam untuk yang tidak — kini hidup di paket;
#: dulu kelas `StatisTerCache` di sini. Nama lamanya dipertahankan sebagai
#: alias supaya uji yang membaca sumbernya tetap menemukan aturan itu.
StatisTerCache = hmu_tampilan.StatisBerlapis
app.mount("/static", hmu_tampilan.StatisBerlapis(BASE_DIR / "static"), name="static")


@app.middleware("http")
async def alamat_lama_miniapp(request: Request, call_next):
    """Alias peralihan: `/miniapp/*` dilayani sebagai `/api/*`.

    Awalan `/miniapp` warisan Mini App Telegram dibuang 14 Sep 2026. Halaman
    yang sudah terbuka di ponsel sebelum deploy masih memegang JS lama yang
    memanggil alamat lama; tanpa alias, denyut penandanya 404 sampai orangnya
    memuat ulang. Dibuang setelah Tahap A rasa native (service worker) jalan.
    """
    jalur = request.scope.get("path", "")
    if jalur.startswith("/miniapp/"):
        request.scope["path"] = "/api/" + jalur[len("/miniapp/"):]
    return await call_next(request)


# ── Sesi & penjaga halaman ──

@app.middleware("http")
async def halaman_jangan_disimpan(request: Request, call_next):
    """Halaman TIDAK boleh disimpan peramban. Asetnya boleh; halamannya jangan.

    Aset bercap versi (`aksi.js?v=59`) sengaja disimpan setahun dan ditandai
    `immutable` — alamat baru untuk isi baru, jadi salinan lama tak pernah
    terpakai. Yang menentukan alamat mana yang diminta adalah HALAMANNYA.

    Dan halamannya selama ini tak membawa `Cache-Control` sama sekali. Tanpa
    itu peramban boleh menyimpannya menurut tebakannya sendiri — dan aplikasi
    yang dipasang di layar depan iPhone memang menyimpannya. Akibatnya halaman
    lama yang tersimpan tetap menunjuk `?v=58`, peramban dengan patuh
    menyajikan berkas v58 dari simpanannya karena memang ditandai `immutable`,
    dan pemakainya melihat aplikasi versi lama padahal servernya sudah lama
    menyajikan yang baru. Menutup aplikasi pun tak menolong; hanya memasang
    ulang yang menolong, dan tak ada yang terpikir melakukannya.

    Isinya juga memang tak layak disimpan: tiap halaman menampilkan keadaan
    pabrik pada detik itu dan berbeda untuk tiap orang.
    """
    balasan = await call_next(request)
    jenis = balasan.headers.get("content-type", "")
    if jenis.startswith("text/html"):
        balasan.headers["Cache-Control"] = "no-store, must-revalidate"
        balasan.headers["Pragma"] = "no-cache"
        from app.web.kerangka_langsung import lengkapi_dokumen
        balasan = await lengkapi_dokumen(request, balasan)
    return balasan


@app.middleware("http")
async def perpanjang_sesi_pendek(request: Request, call_next):
    """Sesi perangkat gudang dihitung dari pemakaian TERAKHIR, bukan dari jam
    masuk: cookie-nya diperbarui setiap permintaan. Efeknya sesi mati sendiri
    setelah ditinggal menganggur — bukan memutus orang yang sedang bekerja.

    **Tapi tidak bila rutenya sendiri sudah mengurus cookie itu.** `akun` di
    sini dimuat pada AWAL permintaan; bila rutenya menaikkan versi token di
    tengah jalan — ganti sandi, keluar dari semua perangkat — objek ini masih
    memegang versi yang lama. Header terbitan middleware terpasang SESUDAH
    milik rutenya, dan peramban memakai yang terakhir: token usang menimpa
    token yang benar, lalu orangnya terlempar ke halaman masuk persis sesudah
    berhasil mengganti sandinya sendiri. Temuan QA R-P-07.

    Yang diperiksa sengaja keberadaan headernya, bukan daftar alamat rute:
    daftar alamat harus diingat setiap kali ada rute baru yang menyentuh
    cookie sesi, dan yang harus diingat pada akhirnya terlupakan.
    """
    # Respons simpan A yang tiba sesudah login B tidak boleh menerbitkan
    # ulang cookie A. Halaman GET sesudah simpan memperpanjang sesi yang
    # benar-benar masih aktif di peramban; denyut pemeriksaan tidak dihitung.
    balasan = await call_next(request)
    akun = getattr(request.state, "akun", None)
    sudah_diurus = any(
        b.partition("=")[0].strip() == NAMA_COOKIE
        for b in balasan.headers.getlist("set-cookie")
    )
    if (akun is not None and akun.sesi_pendek
            and request.method == "GET"
            and not getattr(request.state, "jangan_perpanjang_sesi", False)
            and balasan.status_code < 400 and not sudah_diurus
            and not getattr(request.state, "lewat_meja", False)):
        balasan.set_cookie(
            NAMA_COOKIE, buat_token(akun, console=klaim_console(request)), max_age=umur_sesi_detik(akun),
            httponly=True, samesite="lax",
            secure=request.url.scheme == "https", path="/",
        )
    return balasan


@app.middleware("http")
async def penjaga_csrf(request: Request, call_next):
    """Formulir POST wajib membawa token yang cocok dengan cookie-nya.

    Cookie sesi sudah bertanda `SameSite=Lax`, dan itu memang menahan sebagian
    besar kiriman dari situs lain. Tetapi ia menahannya DI PERAMBAN: yang
    menjaga adalah pengaturan di sisi pengunjung, bukan pemeriksaan di sisi
    kita. Temuan QA P-S-15.

    Halaman masuk ikut dipagari. Tanpa itu, situs lain bisa memaksa peramban
    seseorang masuk sebagai akun milik penyerang, dan pekerjaan yang ia catat
    sesudahnya tercatat atas nama orang lain.
    """
    from app.web import csrf as _csrf

    if _csrf.perlu_periksa(request.method, request.url.path):
        di_kuki = request.cookies.get(_csrf.NAMA_COOKIE)
        dikirim = request.headers.get(_csrf.NAMA_HEADER)
        if not dikirim:
            # ── Badan permintaan DIBACA lalu DIKEMBALIKAN ──
            #
            # Middleware memegang objek `Request` sendiri, terpisah dari yang
            # nanti diterima rutenya. Membaca formulir di sini tanpa
            # mengembalikan badannya membuat rute menunggu aliran yang sudah
            # habis — dan yang terlihat orang adalah SETIAP kiriman formulir
            # menggantung, bukan galat.
            badan = await request.body()

            async def _terima() -> dict:
                return {"type": "http.request", "body": badan, "more_body": False}

            request._receive = _terima
            try:
                formulir = await request.form()
                dikirim = formulir.get(_csrf.NAMA_FIELD)
            except Exception:  # noqa: BLE001 — badan JSON, bukan formulir
                dikirim = None
            request._receive = _terima
        from app.web.security import baca_token, NAMA_COOKIE
        sesi = baca_token(request.cookies.get(NAMA_COOKIE))
        namespace = request.cookies.get("produksi_lihat", "")
        if request.url.path.startswith('/pelanggan'):
            from app.web.portal.security import COOKIE as portal_cookie, key as portal_key
            from hmu_identitas.token import baca_token as baca_portal
            portal = baca_portal(portal_key(), request.cookies.get(portal_cookie))
            sesi = (portal['akun_id'], portal['versi']) if portal else None
            namespace = 'portal-pelanggan'
        diharapkan = _csrf.untuk_sesi(di_kuki or "", sesi, namespace) if di_kuki else None
        if not _csrf.cocok(diharapkan, dikirim):
            log.warning("Token CSRF tak cocok pada %s %s",
                        request.method, request.url.path)
            return render(
                request, "error.html",
                pesan=("Sesi kedaluwarsa atau identitas pembuka formulir berubah. Isian belum disimpan. "
                       "Kembali ke tab formulir untuk menyalin isian, lalu masuk dengan akun "
                       "yang benar dan buka formulir baru."),
                status_code=403,
            )

    balasan = await call_next(request)
    # Terbitkan sekali per peramban, lalu biarkan. Token yang diganti tiap
    # permintaan membuat dua tab yang terbuka bersamaan saling membatalkan.
    # Pemeriksaan pembaruan worker dapat datang tanpa kredensial meski
    # browser mempunyai formulir aktif. Skrip publik tidak memerlukan nonce;
    # Set-Cookie di sini akan menimpa nonce formulir itu. Validasi POST dan
    # penerbitan pada halaman/formulir tetap memakai aturan yang sama.
    if request.url.path != "/sw.js" and not request.cookies.get(_csrf.NAMA_COOKIE):
        secure_csrf = request.url.scheme == "https"
        if request.url.path.startswith('/pelanggan'):
            from app.web.portal.security import secure_cookie
            secure_csrf = secure_cookie(request)
        nilai = getattr(request.state, "csrf", None) or _csrf.terbitkan_baru()
        balasan.set_cookie(
            _csrf.NAMA_COOKIE, nilai, max_age=365 * 24 * 3600,
            httponly=False,   # dibaca skrip halaman untuk permintaan JSON
            samesite="lax", secure=secure_csrf, path="/",
        )
    return balasan


@app.middleware("http")
async def periksa_sesi_console(request: Request, call_next):
    """Sesi berhenti saat Console mencabut aksesnya, paling lama 5 menit kemudian.

    Di SINI, bukan di `akun_opsional`: sebagian kerangka halaman membaca token
    langsung, dan pencabutan yang hanya berlaku di sebagian layar bukan
    pencabutan. Akun yang belum dihubungkan ke Console tidak terpengaruh.
    """
    jalur = request.url.path
    if jalur.startswith(("/health", "/internal/", "/static/", "/pelanggan", "/masuk")) or jalur in ("/sw.js", "/keluar"):
        return await call_next(request)
    from app.services import masuk_console as mc
    from app.web.security import baca_token
    sesi = baca_token(request.cookies.get(NAMA_COOKIE)) if mc.aktif() else None
    if sesi is None or await mc.masih_berlaku(klaim_console(request), sesi[0]):
        return await call_next(request)
    if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
        balasan = RedirectResponse("/masuk?pesan=console-berakhir", status_code=303)
        balasan.delete_cookie(NAMA_COOKIE, path="/")
    else:
        # Kuki DITAHAN: permintaan latar sering tiba lebih dulu, dan bila ia
        # menghapusnya, halaman berikutnya tak tahu lagi kenapa sesinya
        # berakhir. Kukinya sendiri tak membuka apa pun; tiap permintaan ditolak.
        balasan = JSONResponse({"detail": "Akses Anda berakhir. Masuk kembali."}, status_code=401)
    balasan.headers["Cache-Control"] = "no-store"
    return balasan


@app.middleware("http")
async def wajib_ganti_sandi_dulu(request: Request, call_next):
    """Selama sandi awal belum diganti, TIDAK ADA tulisan yang diterima.

    Sebelumnya `harus_ganti_sandi` hanya mengarahkan orangnya ke formulir
    saat login. Pengalihan itu soal tampilan; POST ke alamat mana pun tetap
    diterima apa adanya. Jadi sandi awal yang diberikan lisan oleh Super
    Admin — dan karenanya dipegang dua orang — tetap bisa dipakai bekerja
    tanpa batas. Temuan QA P-S-07.
    """
    if request.url.path.startswith('/pelanggan'):
        return await call_next(request)
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return await call_next(request)
    if request.url.path in ("/ganti-sandi", "/keluar", "/keluar-semua"):
        return await call_next(request)
    if request.url.path.startswith(("/health", "/internal/")):
        return await call_next(request)

    from app.web.security import akun_opsional as _akun

    akun = await _akun(request)
    if akun is not None and akun.harus_ganti_sandi:
        return render(
            request, "error.html",
            pesan=("Ganti kata sandi awal Anda dulu sebelum mencatat apa pun. "
                   "Buka menu Ganti sandi."),
            status_code=403,
        )
    return await call_next(request)


@app.exception_handler(Exception)
async def _galat_tak_terduga(request: Request, exc: Exception):
    """Halaman galat NETRAL — tanpa nama tabel, tanpa pesan asyncpg.

    Galat asyncpg mentah dulu tampil apa adanya ke pengguna: nama tabel, nama
    kolom, dan potongan SQL. Itu peta bagi siapa pun yang membacanya, dan bagi
    operator ia sekadar layar yang menakutkan. Yang lengkap tetap masuk log —
    di sanalah tempatnya. Temuan QA P-S-12.
    """
    log.exception("Galat tak tertangani pada %s %s", request.method, request.url.path)
    return render(
        request, "error.html",
        pesan=("Ada gangguan di sistem. Catatan Anda mungkin belum tersimpan — "
               "coba lagi sebentar lagi, dan beri tahu Super Admin bila "
               "berulang."),
        status_code=500,
    )


@app.exception_handler(ButuhLogin)
async def _belum_masuk(request: Request, exc: ButuhLogin):
    from urllib.parse import quote

    from app.web.security import tujuan_aman

    # Path-nya sendiri sudah relatif, tetapi disaring lewat jalur yang sama
    # dengan yang dari luar: satu fungsi yang menentukan apa itu "tujuan yang
    # boleh", bukan dua aturan yang bisa berbeda.
    return RedirectResponse(
        f"/masuk?next={quote(tujuan_aman(request.url.path))}", status_code=303)


@app.exception_handler(AksesDitolak)
async def _akses_ditolak(request: Request, exc: AksesDitolak):
    return render(request, "error.html", pesan=exc.pesan, status_code=403)


@app.get("/", response_class=HTMLResponse)
async def beranda(request: Request):
    """Pintu masuk webapp: keadaan pabrik hari ini + pintu ke halaman lain.

    Angkanya diambil dari `dashboard_data` — bagian `operasional` saja, yang
    murni jumlah dan tak memuat data uang, sehingga aman dilihat operator.
    """
    akun = await akun_opsional(request)
    if akun is None:
        return RedirectResponse("/masuk", status_code=303)

    from app.web.beranda_bertahap import memakai, kerangka
    if memakai(request):
        return await kerangka(request, akun)

    from app.services import berjalan as svc

    # Benda yang berjalan diambil dari daftar yang SAMA dengan layar Sedang
    # berjalan, bukan disusun ulang di sini. Beranda yang menghitung sendiri
    # apa yang berjalan adalah Beranda yang cepat atau lambat menyebut angka
    # yang berbeda dari layar sebelahnya — dan yang berbeda diam-diam justru
    # tak akan ada yang menyadarinya.
    from app.web.layar import MEJA as V_MEJA
    from app.web.layar import gudang1, petak_beranda

    view = getattr(request.state, "view", "tamu")
    o, jalan, petak = {}, svc.Berjalan(), []
    alur_gudang = None
    papan = None
    # Sesi terpisah: kegagalan satu kueri tidak membatalkan pembacaan
    # bagian lain, dan hasil gagal tidak boleh dianggap angka nol.
    muat = dict(pekerjaan=False, ringkasan=False, pengiriman=False, perhatian=False)
    pengiriman_n = None
    masuk_n = informasi_n = None
    try:
        async with SessionLocal() as db:
            jalan = await svc.untuk(db, akun.user)
            from app.services.kelompok_kerja import bagi
            kerja = bagi(jalan)
            masuk_n, informasi_n = len(kerja.masuk), len(kerja.informasi)
            muat['pekerjaan'] = True
    except Exception:
        log.exception("Beranda: pekerjaan gagal dimuat")
    angka = None
    try:
        async with SessionLocal() as db:
            if gudang1(view):
                from app.services.dashboard import ringkasan_beranda
                o = await ringkasan_beranda(db)
            if view in V_MEJA:
                from app.services import beranda as svc_beranda
                angka = await svc_beranda.angka_gudang(db)
            petak = await petak_beranda(db, view, o, angka=angka)
            from app.services.alur_beranda import bangun as bangun_alur
            alur_gudang = await bangun_alur(db, view, o)
            # Bentuk mengikuti tampilan induk, tanpa menanyakan data gudang
            # yang tidak diizinkan untuk peran efektif ini.
            from app.web.layar import GUDANG
            isi_alur = {g['id']: g for g in alur_gudang}
            alur_gudang = [isi_alur.get(gid, dict(
                id=gid, nama=nama, fungsi=fungsi, terkunci=True))
                for gid, nama, fungsi in GUDANG] if view != 'tamu' else []
            muat['ringkasan'] = True
    except Exception:
        log.exception("Beranda: ringkasan gagal dimuat")
    if view in V_MEJA and muat['pekerjaan'] and muat['ringkasan']:
        try:
            async with SessionLocal() as db:
                papan = await svc_beranda.papan(db, jalan.berjalan + jalan.transit,
                                                jalan.meja, angka=angka)
                muat['perhatian'] = True
        except Exception:
            log.exception("Beranda: peringatan pabrik gagal dimuat")
    try:
        from app.services import barang_keluar as svc_keluar
        async with SessionLocal() as db:
            pengiriman_n = len(await svc_keluar.menunggu_muat(db, akun.user))
            muat['pengiriman'] = True
    except Exception:
        log.exception("Beranda: pengiriman gagal dimuat")
    lencana = jalan.lencana()
    if not muat['pekerjaan']:
        for k in ('MENUNGGU','BERJALAN','BARANG_MASUK','PEKERJAAN','KEPUTUSAN','MUTU','PRODUK','KABAR'):
            lencana[k] = None
    # Hitungan Beranda mengikuti daftar tujuan, tanpa mengubah lencana global.
    lencana['BARANG_MASUK'] = masuk_n

    # Hanya kunci yang dikenal yang jadi pesan — teks bebas dari URL tak
    # pernah ditampilkan, supaya halaman ini tak bisa dipakai menitipkan
    # kalimat palsu lewat tautan.
    _PESAN = {"sandi-diganti": "Kata sandi berhasil diganti."}

    from app.services.beranda import sapaan_dan_tanggal
    sapaan, tanggal_tampil = sapaan_dan_tanggal(akun.user.nama if akun.user else None)

    return render(
        request, "beranda.html",
        sapaan=sapaan, tanggal_tampil=tanggal_tampil,
        PENGIRIMAN=pengiriman_n, MUAT_BERANDA=muat, INFORMASI=informasi_n,
        # Cakupan "Semua gudang" & pintu "Pesanan Jasa" (Akses cepat) — dari
        # SINI, bukan templat bersama membandingkan `VIEW in V_MEJA` sendiri.
        # `beranda.html` dipakai lebih dari satu app; templat yang menebak
        # peran adalah templat yang bisa menebak salah di app sebelah
        # (`tests/test_paket.py::test_beranda_gudang_menyerahkan_pintu_keputusan_ke_app`).
        semua_gudang=view in V_MEJA,
        # Susunan dua gudang sama; data tanpa izin menjadi placeholder.
        petak=petak, alur_gudang=alur_gudang,
        berjalan=jalan.berjalan, transit=jalan.transit,
        lama=svc._lama,
        # Membuka lembar aksi DI LAYAR INI, bukan melemparkan orang ke
        # antrean untuk menekan tombol yang tadi ia lihat di sini.
        buka=request.query_params.get("buka") or "",
        nilai=request.query_params.get("nilai") or "",
        # Keempat angka laci + pintu yang padam, dari satu tempat: layar yang
        # menyalin tiga kata kunci cepat atau lambat lupa yang keempat.
        **lencana,
        # ── Pintu "Menunggu keputusan" (Tahap 2, beranda.html naik ke paket) ──
        #
        # Kerja meja berdiri sejajar kerja gudang, dan hanya untuk yang punya
        # meja — gerbangnya `V_MEJA`, persis seperti dulu di templat. Di
        # Operasi Gudang 2 bendera ini SELALU mati: layar Menunggu keputusan
        # hidup di Meja Administrasi, jadi di sana pintunya akan jadi tautan
        # mati ke rute yang tak ada.
        blok_keputusan=view in V_MEJA,
        # Pintu "Mutu & QC" — gerbang yang sama (kerja meja), tetapi padam saat
        # pencatatan mutu dimatikan di Pengaturan: pintu yang isinya pasti nol
        # mengajari orang mengabaikan pintu. Benderanya dari daftar yang sudah
        # di tangan, bukan kueri kedua.
        blok_mutu=view in V_MEJA and jalan.mutu_aktif,
        # Blok "Perlu perhatian" & baris gudang: hanya bila papannya dihitung.
        # `papan` bisa None karena kueri gagal (halaman ini sengaja tetap tampil
        # tanpa angka), jadi bendanya dibaca dari satu tempat — bukan dari
        # `view in V_MEJA` lagi, yang akan menggambar blok kosong saat gagal.
        blok_perhatian=papan is not None,
        perhatian=(papan.perhatian if papan else []),
        gudang=(papan.gudang if papan else []),
        rinci_keputusan=papan is not None,
        n_permintaan=(papan.n_permintaan if papan else 0),
        n_output=(papan.n_output if papan else 0),
        n_mutu=(papan.n_mutu if papan else 0),
        pesan_ok=_PESAN.get(request.query_params.get("pesan", "")),
    )


@app.get("/health")
async def health(response: Response = None) -> dict:
    """Kesehatan, termasuk apakah SKEMA-nya selaras dengan kode ini.

    Sebelumnya jawabannya "ok" tanpa pernah melihat basis datanya. Layanan
    yang menyala di atas skema yang tertinggal satu migrasi menerima
    pencatatan dan menyimpannya salah — dan tak ada satu tanda pun yang
    menyebut sebabnya. Temuan QA X-04.
    """
    if response is not None:
        response.headers['Cache-Control']='no-store'
        from app.services.klaim_tiket import ringkasan
        try:response.headers['X-PadiFlow-Klaim']=await ringkasan()
        except Exception:response.headers['X-PadiFlow-Klaim']='tak-terbaca'
        from app.services.salinan.layanan import ringkasan_kesehatan
        try:response.headers['X-PadiFlow-Salinan']=await ringkasan_kesehatan()
        except Exception:response.headers['X-PadiFlow-Salinan']='tak-terbaca'
        from app.services.kontak_console import ringkasan as ringkasan_kontak
        response.headers['X-PadiFlow-Kontak']=await ringkasan_kontak()
    from app.services.console_kesehatan import lokal
    return dict(await lokal(), model=settings.claude_model)


def _pintasan_aksi(view: str) -> tuple[tuple[str, str], ...]:
    """Tombol kecil di bawah antrean, per view.

    Membatalkan adalah satu-satunya aksi operator yang tak berwujud benda di
    gudang — yang dibatalkan bukan gabah melainkan catatan yang baru saja
    dibuat — jadi ia tak punya kartu, dan bersama katalog yang dicabut dari
    laci operator ia akan hilang sama sekali.

    Polesan kehilangan katalognya 21 September 2026, jadi dua aksinya yang
    juga tak punya kartu ikut ke sini: packing dan bekatul curah lahir SESUDAH
    proses ditutup. Admin ke atas masih mendapat katalognya di laci, jadi
    baginya daftar ini kosong — dua pintu untuk satu pekerjaan hanya membuat
    orang ragu pintu mana yang benar.
    """
    from app.web.layar import POLESAN, SELEPAN

    if view == POLESAN:
        return (("catat_packing", "Catat packing"),
                ("catat_bekatul", "Catat bekatul"),
                ("undo", "Batalkan input terakhir"))
    if view == SELEPAN:
        return (("undo", "Batalkan input terakhir"),)
    return ()


@app.get("/aksi", response_class=HTMLResponse)
async def halaman_aksi(request: Request):
    from app.web.security import butuh_akun
    from app.web.layar_pekerjaan import halaman_pekerjaan, halaman_barang_masuk
    from app.services.kelompok_kerja import PENERIMAAN
    akun = await butuh_akun(request)
    buka = request.query_params.get('buka','')
    if buka == 'perintah_keluar':
        return RedirectResponse('/barang-keluar/baru',303)
    # Grup lama bahan memuat penerimaan dan penempatan. Deep-link tindakan
    # menentukan tujuan; bookmark grup tanpa tindakan membuka tiket masuk,
    # dengan pintu ke penempatan pada Pekerjaan tetap terlihat di sana.
    if buka in PENERIMAAN or (request.query_params.get('grup')=='bahan' and not buka):
        return await halaman_barang_masuk(request,akun)
    return await halaman_pekerjaan(request,akun)


@app.get("/pekerjaan/catat-lain", response_class=HTMLResponse)
@app.get("/aksi-lain", response_class=HTMLResponse)
async def halaman_aksi_lain(request: Request):
    """Katalog aksi lengkap — yang tak berwujud benda di gudang.

    Dulu ia menggantung di bawah antrean sebagai `<details>`. Antrean adalah
    daftar BENDA; daftar kata kerja di bawahnya cuma menawarkan pintu kedua
    untuk pekerjaan yang sudah punya pintu, dan membuat antrean berhenti
    berarti apa yang ia namai.
    """

    akun = await akun_opsional(request)
    if akun is None:
        return RedirectResponse("/masuk", status_code=303)
    # Semua peran memakai katalog yang sama; kontrolnya mengikuti izin.
    from urllib.parse import urlencode
    from app.web.layar_pekerjaan import konteks_aman, siapkan_daftar_pekerjaan, daftar_tab_pekerjaan, pilihan
    from app.services.kelompok_kerja import JENIS_KERJA
    from app.web.katalog_navigasi import tujuan_duplikat

    kembali = konteks_aman(request.query_params.get("kembali")) or "/pekerjaan"
    if not kembali.startswith("/pekerjaan?") and kembali != "/pekerjaan":
        kembali = "/pekerjaan"
    buka = request.query_params.get("buka") or ""
    nilai = request.query_params.get("nilai") or ""
    tujuan, petunjuk, asal, nama = await tujuan_duplikat(buka, nilai, request.query_params)
    if tujuan:
        return RedirectResponse(tujuan, status_code=303)
    if request.url.path == "/aksi-lain":
        return RedirectResponse("/pekerjaan/catat-lain?" + urlencode(dict(request.query_params)), status_code=303)
    from urllib.parse import parse_qsl, urlsplit
    konteks_tab = dict(parse_qsl(urlsplit(kembali).query))
    for k in ('buka', 'nilai', 'halaman', 'asal', 'kategori', 'grup', 'informasi'):
        konteks_tab.pop(k, None)
    tab_tindakan = '/pekerjaan?' + urlencode({**konteks_tab, 'tab': 'tindakan'})
    tab_berjalan = '/pekerjaan?' + urlencode({**konteks_tab, 'tab': 'berjalan'})
    permintaan_tab = Request({**request.scope, 'query_string': urlencode(konteks_tab).encode()})
    b, kelompok, _ = await siapkan_daftar_pekerjaan(permintaan_tab, akun.user)
    _, _, _, total_tindakan, total_jalan = daftar_tab_pekerjaan(
        kelompok, pilihan(permintaan_tab, 'kepemilikan', {'jasa', 'pabrik'}),
        pilihan(permintaan_tab, 'gudang', {'g1', 'g2'}),
        pilihan(permintaan_tab, 'jenis', dict(JENIS_KERJA)))
    # Katalog biasa memiliki pulau kontrol sendiri. Deep link tindakan lama
    # tetap memakai mesin native supaya acuan/draf tidak berubah.
    ekstra = {}
    template = "aksi_lain.html"
    from app.web.retur_supplier_kerangka import pembaca as pembaca_internal
    if not buka and not petunjuk and pembaca_internal(request, akun):
        from app.web.pekerjaan_lain_kerangka import katalog, aset
        from app.web.halaman_bertahap import penanda_konteks
        template = "pekerjaan_lain.html"
        ekstra = dict(pl_katalog=await katalog(akun.user), pl_aset=aset(),
                      pl_shell=False, pl_context=penanda_konteks(request, akun))
    return render(request, template, layar="pekerjaan", kembali="", **ekstra,
                  tab_tindakan=tab_tindakan, tab_berjalan=tab_berjalan,
                  total_tindakan=total_tindakan, total_jalan=total_jalan,
                  breadcrumb_induk={"alamat": kembali, "nama": "Pekerjaan"},
                  petunjuk=petunjuk, asal_tindakan=asal, nama_asal=nama,
                  buka="" if petunjuk else buka, nilai=nilai,
                  **b.lencana())


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request, token: str = Query("")) -> HTMLResponse:
    """Dashboard produksi staff (web). Dilindungi token rahasia.

    **Tokennya lebih baik dikirim sebagai header `X-Dashboard-Token`.** Yang
    ada di query string ikut tertulis di log akses, di riwayat peramban, dan
    di header Referer saat halamannya menaut ke mana pun — tiga tempat yang
    tak satu pun dianggap rahasia oleh siapa pun. Query string tetap diterima
    karena tautan yang sudah beredar masih dipakai; header didahulukan.
    Temuan QA P-S-14.

    Perbandingannya konstan-waktu: `!=` berhenti di huruf pertama yang
    berbeda, dan selisih waktunya cukup untuk menebak token huruf demi huruf.
    """
    if not settings.dashboard_token:
        raise HTTPException(status_code=404, detail="Dashboard web tidak aktif.")
    dikirim = request.headers.get("x-dashboard-token") or token or ""
    if not hmac.compare_digest(dikirim, settings.dashboard_token):
        raise HTTPException(status_code=403, detail="Token tidak valid.")
    async with SessionLocal() as db:
        data = await dashboard_data(db)
    return HTMLResponse(render_dashboard_html(data))


# Memo GET dan pengukuran berlaku juga pada detail, formulir, API, serta laporan.
from app.performa import PerformaMiddleware
app.add_middleware(PerformaMiddleware)
from app.web.portal.security import PortalSessionMiddleware
app.add_middleware(PortalSessionMiddleware)
# Terakhir didaftarkan = terluar: semua lapisan di dalamnya melihat skema asli.
from app.web.skema_asli import SkemaAsli
app.add_middleware(SkemaAsli)

from app.web.koreksi_bahan_berjalan import router as koreksi_bahan_berjalan_router
app.include_router(koreksi_bahan_berjalan_router)

from app.web.kepemilikan import router as kepemilikan_router
app.include_router(kepemilikan_router)
from app.web.kepemilikan_detail import router as kepemilikan_detail_router
app.include_router(kepemilikan_detail_router)
from app.web.kepemilikan_fifo import router as kepemilikan_fifo_router
app.include_router(kepemilikan_fifo_router)

from app.web.pengemasan_otomatis import router as pengemasan_otomatis_router
app.include_router(pengemasan_otomatis_router)
from app.web.koreksi_packing import router as koreksi_packing_router
app.include_router(koreksi_packing_router)
from app.web.koreksi_persediaan import router as koreksi_persediaan_router
app.include_router(koreksi_persediaan_router)


from app.web.spesifikasi_beras import router as spesifikasi_beras_router
app.include_router(spesifikasi_beras_router)

from app.web.jenis_hasil_samping import router as jenis_hasil_samping_router
app.include_router(jenis_hasil_samping_router)

from app.web.pengiriman_pk import router as pengiriman_pk_router
app.include_router(pengiriman_pk_router)

from app.web.organisasi import router as organisasi_router
app.include_router(organisasi_router)
from app.web.console import router as console_router
app.include_router(console_router)

from app.web.perusahaan_sendiri import router as perusahaan_sendiri_router
app.include_router(perusahaan_sendiri_router)
