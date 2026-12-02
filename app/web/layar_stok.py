"""Layar Stok — PK yang masih ada, dan gudangnya mengikuti VIEW pembacanya.

Satu alamat, dua isi. Operator selepan melihat lot giling Gudang 1; operator
polesan melihat silo dan tumpukan Gudang 2; Admin ke atas melihat keduanya,
Gudang 1 lebih dulu. Sebelum ini semua orang melihat Gudang 1 — termasuk
operator yang bekerja di Gudang 2, yang halaman Stoknya seluruhnya berisi
barang gudang sebelah.

Operator hanya membaca. Yang boleh mengoreksi hanya Admin ke atas, dan yang
dikoreksi adalah HASIL GILINGNYA — bukan angka stoknya.

Bedanya penting. Stok = hasil − dikirim − dijual; membolehkan orang mengetik
stok berarti membolehkan salah satu dari ketiganya dibengkokkan tanpa jejak,
dan selisih yang ditutupi berhenti jadi pertanyaan. Yang dibuka di sini justru
aksi yang sudah ada dan sudah tercatat: verifikasi output giling. Ia menulis
`berat_output_final_kg`, masuk log aktivitas, bisa dibatalkan lewat List audit,
dan karena rendemen serta stok adalah TURUNAN dari angka itu, keduanya berubah
sendiri — tak ada angka kedua yang bisa berselisih.
"""
from __future__ import annotations
from app.web.portal.scope import is_customer_read

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request

from app.database import SessionLocal
from app.services import stok as svc
from app.web.security import butuh_akun
from app.web.tampilan import render_laci

router = APIRouter(tags=["webapp"])


async def _pk_tidak_tersedia(request: Request, pesan: str):
    """Detail yang kedaluwarsa tetap punya jalan ke stok terbaru.

    Stok aktif memang menghilang setelah habis/dipindahkan. HTTP 404 tetap
    berlaku, tetapi halaman web tidak boleh berubah menjadi JSON mentah.
    Penanda eksplisit membolehkan PINDAH memasang halaman pemulihan ini
    tanpa menyimpan galat dalam cache atau menampilkan kartu lama lagi.
    """
    from app.web.stok_navigasi import alamat, kembali_aman

    q = request.query_params
    kembali = kembali_aman(q.get("kembali_stok")) or alamat(
        pemilik="jasa" if q.get("jasa") == "1" else "pabrik",
        gudang=q.get("gudang_filter") if q.get("gudang_filter") in {"g1", "g2"} else "",
    )
    response = await render_laci(
        request, "stok_pk_tidak_tersedia.html", status_code=404,
        layar="stok", pesan=pesan, kembali=kembali, stok_terbaru=kembali,
    )
    response.headers["X-Pindah-Halaman"] = "1"
    response.headers["Cache-Control"] = "private, no-store"
    return response


@router.get("/stok")
async def halaman_stok(request: Request, akun=Depends(butuh_akun)):
    from app.web.halaman_bertahap import memakai_kerangka, kerangka
    if memakai_kerangka(request, 'stok'):
        return await kerangka(request, akun, 'stok')
    # Satu pintu navigasi, tetapi tetap memakai pembaca dan gerbang lama.
    tab = request.query_params.get("tab", "bahan")
    pemilik = request.query_params.get("pemilik", "semua")
    if tab not in {"bahan", "produk", "karung"} or pemilik not in {"semua", "pabrik", "jasa"}:
        raise HTTPException(422, "Pilihan stok tidak dikenal.")
    if tab != "bahan":
        from app.web import layar_produk
        if pemilik == "semua":
            return await layar_produk.halaman_stok_semua(request, akun, tab)
        tujuan = {
            ("produk", "pabrik"): layar_produk.halaman_stok_produk,
            ("produk", "jasa"): layar_produk.halaman_stok_produk_jasa,
            ("karung", "pabrik"): layar_produk.halaman_stok_karung,
            ("karung", "jasa"): layar_produk.halaman_stok_karung_jasa,
        }[tab, pemilik]
        return await tujuan(request, akun=akun)
    if pemilik == "jasa":
        return await halaman_stok_pk_jasa(request, akun=akun)
    from app.services.setelan import fitur_mutu

    from app.web.layar import GUDANG, MEJA, NAMA_GUDANG, POLESAN, SUPER, gudang1, gudang2

    view = getattr(request.state, "view", "tamu")
    # Susunan filter sama untuk semua pengguna. Tiap pembaca di bawah
    # tetap memeriksa cakupan gudang sebelum menanyakan data.
    saring = GUDANG
    gudang = request.query_params.get("gudang") or ""
    if gudang not in {g for g, _, _ in saring}:
        gudang = ""                       # nilai karangan dari URL diabaikan
    async with SessionLocal() as db:
        from app.services.cakupan_fasilitas import konteks_baca_gudang,pilihan_filter_stok,boleh_baca_stok
        saring=await pilihan_filter_stok(db,akun.user)
        gudang=request.query_params.get('gudang') or ''
        if gudang not in {g for g,_,_ in saring}:gudang=''
        baca_user=None if is_customer_read(request) else await konteks_baca_gudang(db,akun.user,gudang)
        # Awalnya semua kepemilikan ditampilkan. Filter pabrik tetap memakai
        # pembaca yang sama; filter jasa menuju halaman khusus di atas.
        #
        # ── PK Gudang 1 TERLIHAT oleh operator Gudang 2 ──
        #
        # Keputusan pemilik 24 September 2026, dan hanya di layar Stok. Dulu
        # syaratnya `gudang1(view)` saja, dengan alasan tertulis: "operator
        # hanya menerima gudangnya sendiri; halaman Stok yang menampilkan silo
        # gudang sebelah menjawab pertanyaan yang tak ia ajukan."
        #
        # Kalimat itu tetap BENAR untuk silo dan dryer Gudang 1 — dan SALAH
        # untuk PK yang sudah jadi. PK itulah BAHAN BAKU orang ini: yang
        # memutuskan "hari ini menyosoh apa" perlu tahu ada KS atau KL berapa
        # di sebelah, mutunya bagaimana, dan dari gabah siapa. Selama ia tak
        # bisa melihatnya, satu-satunya cara mengetahuinya adalah bertanya
        # lewat telepon — dan yang ditanya lewat telepon tak pernah tercatat.
        #
        # Yang TETAP tertutup untuknya, dan sengaja: silo & dryer Gudang 1
        # (blok `tempat` di bawah punya gerbangnya sendiri), stok karung
        # Gudang 1 (`_karung`), dan halaman `/gudang/g1` (403 di rutenya).
        # Melihat bahan bukan memegang gudangnya.
        #
        # Blok ini berjudul "PK di Gudang 1" dan totalnya hanya menjumlah lot
        # ini — bukan menyatu dengan stok Gudang 2. Operator yang mengira
        # barang ini sudah ada di gudangnya akan menghitung stok yang tak ia
        # pegang.
        #
        # Penyaringnya ikut menentukan apa yang dibaca, bukan menyembunyikan
        # yang sudah dibaca: kueri stok gudang sebelah mahal, dan membayarnya
        # untuk angka yang tak akan tampil tak ada gunanya. Hari ini operator
        # tak ditawari pil gudang sama sekali (`saring` kosong baginya), jadi
        # `gudang` selalu "" dan syarat di bawah lolos. KALAU kelak pil itu
        # diberikan kepada operator, syarat ini harus ditinjau ulang: bagi
        # operator polesan, "Gudang 1" berarti melihat BAHAN, bukan melihat
        # gudang orang lain.
        lot = ([l for l in await svc.pk_gudang1(db, user=baca_user) if pemilik == 'semua' or not l.pemilik]
               if await boleh_baca_stok(db,baca_user) else [])
        tempat = ([t for t in await svc.pk_gudang2(db, user=baca_user) if pemilik == 'semua' or not t.pemilik]
                  if await boleh_baca_stok(db,baca_user) else [])
        mutu_aktif = await fitur_mutu(db)
        from app.services.koreksi_bahan_berjalan import sumber_bebas_g1
        sisa_koreksi_g1=await sumber_bebas_g1(db,user=baca_user) if gudang1(view) else []
        # ── Barang jadi & hasil samping ──
        # Gerbang yang SAMA dengan stok karung tepat di bawahnya: barang jadi
        # lahir di Gudang 2, jadi operator selepan tak melihatnya. Sampai 23
        # September 2026 layar ini tak punya bloknya sama sekali — hitungannya
        # terkunci di `gudang2_api.stok`, dan Pos Produksi yang memegang KEDUA
        # gudang justru buta terhadap apa yang sudah jadi.
        # Barang jadi milik Gudang 2, jadi ia ikut penyaring di kepala halaman —
        # membuka "Gudang 1" lalu melihat barang jadi Gudang 2 di bawahnya
        # membuat penyaringnya berbohong (kalimat yang sama di Meja).
        bj = (await svc.barang_jadi_g2(db, user=baca_user) if await boleh_baca_stok(db,baca_user)
              else svc.BarangJadiG2(produk=[], samping=[]))
    return await render_laci(
        request, "stok_dengan_koreksi.html", template_stok_asal="stok.html", layar="stok", sisa_koreksi_g1=sisa_koreksi_g1,
        semua_kepemilikan=pemilik == 'semua',
        lot=lot, tempat=tempat,
        # `SARING_GUDANG` = nama kontrak templat bersama (Tahap 2). Kosong untuk
        # operator: ia sudah diberi satu gudang lewat view-nya, dan pil tunggal
        # bernama "Semua" tak membedakan apa pun.
        SARING_GUDANG=saring, gudang=gudang,
        produk=bj.produk, samping=bj.samping,
        total=sum(l.tersedia for l in lot),
        # `is_admin` sudah memakai peran EFEKTIF: saat admin memakai "Lihat
        # sebagai operator", `akun.user.role` diganti, jadi tombolnya ikut
        # hilang — samaran yang masih memegang wewenangnya bukan samaran.
        # Penjagaan sungguhannya tetap di rute aksinya sendiri; ini hanya
        # menyembunyikan tombol yang memang tak akan berhasil ditekan.
        # Koreksi hasil giling milik Gudang 1. Operator polesan tak punya
        # hasil giling untuk dikoreksi, dan tombolnya pun tak ada di
        # kartunya — tetapi `boleh_ubah` juga yang memasang `aksi.js` di
        # kaki halaman, jadi ia dimatikan di view yang tak memuat kartunya.
        boleh_ubah=akun.is_admin and view != POLESAN,
        # ── "Minta lot ini" — hanya view yang memegang Gudang 2 ──
        #
        # Operator selepan tak boleh melihatnya (bukan pekerjaannya), dan Admin
        # tak membutuhkannya — ia bisa memindahkan langsung. Menyembunyikan
        # tombolnya BUKAN penjagaan: rutenya dijaga sendiri
        # (`api.act_minta_pk_g1` menuntut operator Gudang 2), dan yang di sini
        # cuma menghindari menawarkan pintu yang akan ditolak.
        boleh_minta=view in (POLESAN, SUPER),
        # ── "Masukkan ke silo" di tiap kartu Tumpukan — operator Gudang 2
        #    ATAU Super Admin (keputusan pemilik 5 Oktober 2026) ──
        #
        # Admin biasa TETAP tak ditawari: "yang memindahkan barang adalah
        # yang memegang barang" (catatan `act_pindah_tumpukan_silo`,
        # keputusan 4 Oktober). Super Admin ditambahkan sebagai jaring
        # pengaman yang sama dengan `is_operator_gudang2` — peran tertinggi
        # tak boleh kehilangan aksi gudang mana pun. Menyembunyikan tombolnya
        # BUKAN penjagaan; gerbangnya sendiri di `api.act_pindah_tumpukan_silo`.
        boleh_pindah_tumpukan=view in (POLESAN, SUPER),
        # Mutu bisa dimatikan seluruhnya di Pengaturan — termasuk barisnya di
        # kartu ini. Setengah mati adalah yang terburuk: kartu yang masih
        # menyebut "belum dinilai" sementara borangnya tak ada menagih
        # pekerjaan yang tak bisa dikerjakan siapa pun.
        mutu_aktif=mutu_aktif,
        # Lembarnya terbuka DI SINI, bukan melemparkan orang ke layar aksi:
        # yang sedang dibaca adalah kartu ini, dan berpindah layar berarti
        # kehilangan tempatnya.
        buka=request.query_params.get("buka") or "",
        nilai=request.query_params.get("nilai") or "",
    )


@router.get("/stok-pk-jasa")
async def halaman_stok_pk_jasa(request: Request, akun=Depends(butuh_akun)):
    """PK milik pesanan jasa saja — padanan `/stok-produk-jasa` untuk BAHAN.

    Permintaan pemilik 6 Oktober 2026: *"tambah satu sub-menu lagi di stok
    yaitu Stok PK Jasa. semua kartu PK Jasa nanti disitu. sama seperti stok
    pk yaitu dibagi blok menjadi di gudang 1 atau gudang 2."*

    Halaman ini mempertahankan filter khusus PK jasa. `/stok` secara default
    menampilkan kedua pemilik; tampilan ini menyaring `pemilik` dari pembaca
    yang sama.

    MERENDER `stok_pk_jasa.html` — templat BERISI SATU BARIS, `{% extends
    "stok.html" %}` tanpa satu pun blok ditimpa, jadi keluarannya PERSIS
    sama dengan `/stok`, cuma dilayani lewat berkas sendiri (kontrak yang
    dijaga `test_tiap_layar_berlaci_membawa_ketiga_lencana`: tiap pintu di
    `nav.TAB` wajib punya `{kunci}.html`-nya). `JASA_SAJA` cuma mengubah
    kalimat kepala blok & keadaan kosong — lihat `stok.html`.

    TANPA TOMBOL AKSI (koreksi/minta lot/masukkan silo) — pola yang sama
    dengan "Produk Jasa": halaman INFORMASI, jalan KEDUA ke barang yang
    sudah punya rumahnya di `/stok`. Mengoreksi atau memindahkan PK titipan
    tetap lewat `/stok` — menawarkan aksi yang sama dari dua alamat berarti
    dua tempat yang bisa berselisih memutuskan "siapa yang berhak", dan itu
    belum diminta pemilik.

    `mutu_aktif` TETAP dibaca sungguhan (bukan dipaksa `False` seperti
    tombol lain): ia menggerbangi TAMPILAN nilai mutu di kartu
    (`{% if mutu_aktif %}`), bukan cuma tombolnya — memaksanya mati akan
    menyembunyikan mutu yang SUDAH dinilai, bukan sekadar mematikan aksi.

    Penyaring gudang & gerbang per-blok SAMA PERSIS dengan `/stok`; isi kartu
    dibatasi ke PK jasa agar tidak muncul ganda di dua halaman.
    """
    from app.services.setelan import fitur_mutu
    from app.web.layar import GUDANG, MEJA, POLESAN, SUPER, gudang1, gudang2

    view = getattr(request.state, "view", "tamu")
    saring = GUDANG
    gudang = request.query_params.get("gudang") or ""
    if gudang not in {g for g, _, _ in saring}:
        gudang = ""
    async with SessionLocal() as db:
        from app.services.cakupan_fasilitas import konteks_baca_gudang,pilihan_filter_stok,boleh_baca_stok
        saring=await pilihan_filter_stok(db,akun.user)
        gudang=request.query_params.get('gudang') or ''
        if gudang not in {g for g,_,_ in saring}:gudang=''
        baca_user=None if is_customer_read(request) else await konteks_baca_gudang(db,akun.user,gudang)
        lot = ([l for l in await svc.pk_gudang1(db, user=baca_user) if l.pemilik]
               if await boleh_baca_stok(db,baca_user) else [])
        tempat = ([t for t in await svc.pk_gudang2(db, user=baca_user) if t.pemilik]
                  if await boleh_baca_stok(db,baca_user) else [])
        mutu_aktif = await fitur_mutu(db)
        from app.services.koreksi_bahan_berjalan import sumber_bebas_g1
        from app.web.stok_navigasi import pelanggan_diminta
        sisa_koreksi_g1=await sumber_bebas_g1(db,jasa=True,pelanggan_id=pelanggan_diminta(request),user=baca_user) if gudang1(view) else []
    return await render_laci(
        request, "stok_dengan_koreksi.html", template_stok_asal="stok_pk_jasa.html", layar="stok_pk_jasa", sisa_koreksi_g1=sisa_koreksi_g1,
        lot=lot, tempat=tempat,
        SARING_GUDANG=saring, gudang=gudang,
        produk=[], samping=[], total=sum(l.tersedia for l in lot),
        # Halaman ini tetap informatif untuk PK jasa, tetapi operator Gudang 2
        # harus bisa meminta PK jasa yang masih menumpuk di Gudang 1. Aksi
        # permintaan tidak memindahkan stok; persetujuan dan pengiriman tetap
        # mengikuti alur empat langkah yang sama.
        boleh_ubah=False, boleh_minta=view in (POLESAN, SUPER),
        # PK jasa yang berdiri sebagai tumpukan di Gudang 2 juga harus bisa
        # dimasukkan ke silo melalui alur yang sama dengan PK pabrik. Aksi
        # tetap dibatasi pada operator Gudang 2 dan Super Admin; Admin biasa
        # tidak mendapat tombol, dan gerbang server tetap berlaku.
        boleh_pindah_tumpukan=view in (POLESAN, SUPER),
        mutu_aktif=mutu_aktif,
        buka=request.query_params.get("buka") or "",
        nilai=request.query_params.get("nilai") or "",
        # Kalimat kepala blok & keadaan kosong menyebut "PK Jasa", bukan
        # "PK" polos — tanpa ini orang yang sampai di sini lewat tautan
        # langsung (bukan lewat sub-menu "Stok") tak tahu ia sedang melihat
        # irisan, bukan daftar utuh.
        JASA_SAJA=True,
    )


@router.get("/stok/pk/detail")
async def halaman_detail_stok_pk(request: Request, akun=Depends(butuh_akun)):
    """Detail satu stok PK, memakai komponen yang sama untuk pabrik dan jasa."""
    from app.services.setelan import fitur_mutu
    from app.peran import can_see_financials
    from hmu_identitas import peran as P
    from app.web.layar import POLESAN, SUPER, gudang1, gudang2

    gudang = request.query_params.get("gudang", "")
    jasa_saja = request.query_params.get("jasa") == "1"
    owner=...
    owner_text=request.query_params.get('pemilik_id')
    if owner_text is not None:
        if owner_text=='pabrik':owner=None
        elif owner_text.isascii() and owner_text.isdigit() and int(owner_text)>0:owner=int(owner_text)
        else:return await _pk_tidak_tersedia(request,'Pemilik PK tidak sah. Pilih kembali dari daftar stok.')
    if gudang not in {"g1", "g2"}:
        return await _pk_tidak_tersedia(request, "Tautan stok PK tidak valid. Buka daftar stok terbaru.")

    view = getattr(request.state, "view", "tamu")
    if not ((gudang == "g1" and (gudang1(view) or gudang2(view)))
            or (gudang == "g2" and (gudang1(view) or gudang2(view)))):
        return await _pk_tidak_tersedia(request, "Stok PK tidak tersedia untuk gudang kerja Anda.")
    if gudang == "g2":
        try:
            intake_id = int(request.query_params.get("id", ""))
        except (TypeError, ValueError):
            return await _pk_tidak_tersedia(request, "Tautan stok PK tidak valid. Buka daftar stok terbaru.")
    async with SessionLocal() as db:
        if gudang == "g1":
            daftar = await svc.pk_gudang1(db, user=None if is_customer_read(request) else akun.user)
            identitas = request.query_params.get("kode", "")
            kartu = next((x for x in daftar
                          if x.kode == identitas
                          and bool(x.jasa_id) == jasa_saja
                          and (owner is ... or x.jasa_id==owner)), None)
        else:
            daftar = await svc.pk_gudang2(db, user=None if is_customer_read(request) else akun.user)
            kartu = next((x for x in daftar
                          if x.intake_id == intake_id
                          and bool(x.jasa_id) == jasa_saja
                          and (owner is ... or x.jasa_id==owner)), None)
        if kartu is not None:
            from app.services.qc_gabah_asal import dari_pk
            from sqlalchemy import select
            from app.models import MillingProcess
            transfer_id=(await db.scalar(select(MillingProcess.id).where(MillingProcess.kode_proses==kartu.kode))) if gudang=='g1' else kartu.intake_id
            qc_gabah_asal = await dari_pk(db, kode=kartu.kode if gudang == "g1" else None,
                                         intake_id=kartu.intake_id if gudang == "g2" else None)
            mutu_aktif = await fitur_mutu(db)
            riwayat_qc = (await svc.riwayat_qc_pk(
                db, kode=kartu.kode if gudang == "g1" else None,
                intake_id=kartu.intake_id if gudang == "g2" else None,
            )) if mutu_aktif else {"rows": [], "hasil_terbaru_saja": False}

    if kartu is None:
        return await _pk_tidak_tersedia(
            request, "Stok PK ini tidak lagi tersedia di daftar. Barang mungkin sudah dipindahkan, dipakai, atau habis.",
        )

    kembali = "/stok-pk-jasa" if jasa_saja else "/stok"
    params_detail = {
        "gudang": gudang,
        "jasa": "1" if jasa_saja else "0",
    }
    if gudang == "g1":
        params_detail["kode"] = kartu.kode
    else:
        params_detail["id"] = str(kartu.intake_id)
    if owner is not ...:params_detail['pemilik_id']='pabrik' if owner is None else str(owner)
    gudang_filter = request.query_params.get("gudang_filter")
    if gudang_filter in {"g1", "g2"} or (gudang_filter or "").startswith("wh:"):
        kembali += "?gudang=" + gudang_filter
        params_detail["gudang_filter"] = gudang_filter
    detail_href = "/stok/pk/detail?" + urlencode(params_detail)
    transfer_href=''
    if transfer_id and kartu.tersedia>0 and not is_customer_read(request):
        transfer_href='/transfer-bertahap?'+urlencode(dict(
            transfer_jenis='pk_giling' if gudang=='g1' else 'pk_tumpukan',
            transfer_sumber=f'{transfer_id}~{kartu.jasa_id or 0}',kembali_stok=detail_href))
    template_stok_lama = "stok_pk_karung.html" if gudang == "g2" and kartu.jumlah_karung else ("stok_pk_jasa.html" if jasa_saja else "stok.html")
    return await render_laci(
        request, "stok_pk_dengan_qc_asal.html", template_stok_lama=template_stok_lama,
        qc_gabah_asal=qc_gabah_asal,
        layar="stok_pk_jasa" if jasa_saja else "stok",
        detail=True, detail_gudang=gudang, detail_kartu=kartu,
        BOLEH_KEPEMILIKAN=can_see_financials(akun.user),
        riwayat_qc=riwayat_qc,
        SARING_GUDANG=(), gudang="", lot=[], tempat=[], produk=[], samping=[],
        total=0, JASA_SAJA=jasa_saja, mutu_aktif=mutu_aktif,
        boleh_ubah=akun.is_admin and view != POLESAN,
        boleh_minta=view in (POLESAN, SUPER),
        boleh_pindah_tumpukan=view in (POLESAN, SUPER),
        buka=request.query_params.get("buka") or "",
        nilai=request.query_params.get("nilai") or "",
        breadcrumb_detail="Detail PK", kembali=kembali,
        detail_href=detail_href,transfer_href=transfer_href,
        transfer_admin=can_see_financials(akun.user),
        transfer_request=P.operator_saja(akun.user.role) and kartu.warehouse_id!=akun.user.default_warehouse_id,
    )
