"""Konfigurasi aplikasi — dibaca dari environment (.env)."""
from __future__ import annotations

import os
from typing import Literal

from pydantic import field_validator,Field,SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )
    # Tautan antaraplikasi saja; tidak menjadi sumber tiket atau angka timbang.
    # Kosong ditampilkan sebagai konfigurasi belum tersedia, bukan URL tebakan.
    teraflow_web_url: str = ""
    # Callback tetap untuk Console di website; kosong berarti pintu belum aktif.
    console_website_url: str = ""
    # Kunci klien server Console, terpisah dari sandi akun dan penanda cookie.
    console_login_secret: SecretStr = SecretStr("")
    # "Masuk dengan Console": asal Console baru dan kunci antar-servernya
    # (minimal 32 karakter). Salah satu kosong = tombolnya tidak ada.
    console_masuk_url: str = ""
    console_masuk_secret: SecretStr = SecretStr("")

    # Pool per proses: empat web maksimal 28 koneksi, pekerja maksimal 5.
    db_pool_size: int = Field(default=3,ge=1,le=20)
    db_max_overflow: int = Field(default=4,ge=0,le=20)

    # Database
    database_url: str = "postgresql+asyncpg://milluser:millpass@localhost:5432/penggilingan"

    @field_validator("database_url")
    @classmethod
    def _use_asyncpg(cls, v: str) -> str:
        """Pastikan driver async. Railway/Heroku memberi 'postgres://' atau
        'postgresql://' (driver sync); kita butuh 'postgresql+asyncpg://'.
        Juga buang query 'sslmode' yang tidak dikenal asyncpg."""
        if v.startswith("postgres://"):
            v = "postgresql+asyncpg://" + v[len("postgres://"):]
        elif v.startswith("postgresql://"):
            v = "postgresql+asyncpg://" + v[len("postgresql://"):]
        if v.startswith("postgresql+asyncpg://") and "sslmode=" in v:
            # asyncpg pakai parameter 'ssl', bukan 'sslmode' (punya psycopg2).
            import re
            v = re.sub(r"[?&]sslmode=[^&]*", "", v)
        return v

    # Telegram — TIDAK ADA LAGI. Bot produksi dibubarkan; operasional dan
    # timbangan dicatat di aplikasinya, dan satu-satunya bot yang tersisa
    # adalah Kantor AI di service-nya sendiri. Variabel BOT_*_TOKEN mungkin
    # masih menempel di Railway; tidak dibaca di sini adalah justru maksudnya,
    # karena token yang dibaca berarti bot yang bisa menyala kembali.

    # Claude — model dipilih per SURFACE:
    anthropic_api_key: str = ""
    # BOT (percakapan): butuh paham nuansa → Sonnet (Haiku sering "tidak nyambung").
    claude_model: str = "claude-sonnet-5"
    # AGENT (loop reasoning multi-tool untuk pertanyaan bebas/analitik) → Sonnet.
    agent_model: str = "claude-sonnet-5"
    # MINI APP (UI terstruktur, tugas AI ringan spt input cepat) → Haiku (murah).
    miniapp_model: str = "claude-haiku-4-5"
    # Batas iterasi tool-loop agent (jaring anti-loop tak berujung).
    agent_max_iterations: int = 6
    # Router domain agen Kantor: pangkas tool ke domain relevan (deterministik,
    # 0 token). Default OFF (bundel penuh + prompt-cache utuh). Nilai utama: akurasi.
    router_aktif: bool = False

    # Auto-watch invoice: pantau _TRANSIT → usul (arsip + update IT) lewat gerbang.
    # Default OFF (jaga biaya OCR/LLM; nyalakan setelah divalidasi, mis. saat GajiHub).
    invoice_auto: bool = False

    # Mode lama tetap dapat dipakai untuk pengembangan langsung via uvicorn.
    peran_proses: Literal['gabungan','web','pekerja'] = 'gabungan'

    # Aplikasi
    app_timezone: str = "Asia/Jakarta"
    undo_window_minutes: int = 15

    # Token rahasia untuk buka dashboard web (/dashboard?token=...). Kosong =
    # dashboard web dinonaktifkan (hanya versi Telegram yang jalan).
    dashboard_token: str = ""

    # ── Webapp produksi (Fase B) ──
    # Kunci penanda-tangan cookie sesi. WAJIB diisi di produksi — bila kosong,
    # dipakai kunci acak per proses dan semua sesi hangus tiap kali restart.
    secret_key: str = ""
    # Apakah proses ini berjalan di SERVER, bukan di laptop. Railway menyetel
    # RAILWAY_ENVIRONMENT sendiri; nilainya tak pernah ada di mesin
    # pengembangan. Dipakai satu tempat: `secret_key` yang kosong di server
    # menggagalkan start, sedangkan di laptop ia hanya memakai kunci
    # sementara. Pagar yang menghalangi pengembangan akan dimatikan orang,
    # dan yang dimatikan tak pernah dinyalakan lagi. Temuan QA P-S-16.
    lingkungan_produksi: bool = bool(os.environ.get("RAILWAY_ENVIRONMENT"))
    # Umur sesi untuk perangkat PRIBADI (HP sendiri): panjang, supaya membuka
    # aplikasi lagi tak pernah meminta sandi.
    sesi_hari: int = 30
    # Umur sesi untuk akun bermode 'bersama' (perangkat dipakai bergantian):
    # pendek, supaya pekerjaan tak tercatat atas nama pemakai sebelumnya.
    sesi_bersama_menit: int = 45
    # Akun webapp PERTAMA. Diisi sekali saat menyiapkan sistem: bila belum ada
    # akun sama sekali, dibuatkan akun untuk user ber-ADMIN_TELEGRAM_ID dengan
    # sandi ini, dan pemiliknya WAJIB menggantinya saat pertama masuk.
    # Kosongkan lagi setelah akun jadi.
    admin_username: str = "admin"
    admin_sandi_awal: str = ""

    # ── Seam Kantor ↔ Produksi (dua repo/service, satu DB) ──
    # Sisi PRODUKSI: token API internal (/internal/produksi/*). Kosong = API mati.
    internal_api_token: str = ""
    # Sisi KANTOR: alamat + token service produksi yang dipanggil klien_produksi.
    # Selama masih satu proses, isi produksi_api_url dengan http://127.0.0.1:8000.
    produksi_api_url: str = ""
    produksi_api_token: str = ""
    produksi_api_timeout: float = 120.0   # agent pabrik bisa lama (loop multi-tool)

    # ── Seam Produksi → Timbangan (klaim tiket) ──
    # Tokennya sama dengan TERAFLOW_INTERNAL_TOKEN di layanan TeraFlow.
    teraflow_api_url: str = ""
    teraflow_internal_token: str = ""
    teraflow_api_timeout: float = 8.0
    # `langsung` hanya berlaku selama basis datanya masih satu dengan TeraFlow;
    # sesudah terpisah klaim selalu wajib. Lihat app/services/klaim_tiket.py.
    klaim_masuk: Literal['langsung', 'api'] = 'langsung'

    # Kapasitas tumpukan PK Gudang 2. 0 = TANPA BATAS — keputusan pemilik
    # 12 September 2026: tumpukan Gudang 2 tidak dibatasi. Angka > 0 kembali
    # menegakkan batasnya saat intake (untuk pabrik lain / masa depan).
    g2_tumpukan_maks_kg: int = 0
    # Tumpukan PK Gudang 1 — hasil giling yang belum dikirim ke penyosohan.
    # BATAS FISIK LANTAI, bukan kebijakan: itu sebabnya ia di sini dan bukan di
    # halaman Pengaturan. Lantai tidak berubah menurut musim.
    g1_pk_tumpukan_maks_kg: int = 80_000

    # MODE UJI — menyalakan halaman "hapus data uji" (Super Admin saja).
    # Dimatikan secara bawaan, dan mematikannya bukan sekadar menyembunyikan
    # tombol: endpointnya ikut menolak. Setelah pabrik berjalan, biarkan mati.
    mode_uji: bool = False

    # Stok kemasan minimum (lembar) — di bawah ini beri notifikasi/warning.
    min_kemasan_lembar: int = 1_000

    # Ambang "nyangkut" (jam) — item diam lebih lama dari ini disorot.
    nyangkut_fisik_jam: float = 12    # langkah fisik tersendat (proses/pindah)
    nyangkut_verif_jam: float = 24    # verifikasi/QC tertunda

    # Admin awal (di-seed otomatis ke DB kosong saat startup).
    # Kosongkan admin_telegram_id bila tidak ingin auto-seed user.
    admin_telegram_id: int | None = None
    admin_name: str = "Admin"

    # Pengeringan
    drying_late_hours: float = 5.0  # batas keterlambatan log kadar air
    drying_check_interval_seconds: int = 900  # frekuensi cek scheduler (15 mnt)
    # Toleransi/spare kapasitas dryer: boleh terisi melebihi kapasitas nominal
    # sampai (kapasitas + toleransi). Mis. nominal 30 ton + 3 ton = 33 ton.
    dryer_toleransi_kg: int = 3000

    # Kadar air yang dituju sebuah pengeringan. Dipakai HANYA untuk menghitung
    # kemajuan di layar — bukan untuk menghentikan mesin sendiri: yang
    # memutuskan gabah sudah cukup kering tetap orang yang memegang alat tes.
    kadar_air_target_persen: float = 14

    # ── SELURUH TARIF BIAYA DIBUANG 28 September 2026 ──
    #
    # Harga keluar dari Pos Produksi (keputusan pemilik), dan bersamanya kedua
    # HPP — HPP PK (`costing.py`) dan HPP beras (`hitung_hpp_beras`). Tarif ini
    # tak punya pembaca lain: bongkar, operator, tenaga, pengeringan, listrik,
    # rubber roll, keempat tarif penyosohan, dan marketing.
    #
    # Tarif yang dibiarkan berdiri tanpa pembaca akan dipelihara orang
    # berikutnya — dinaikkan tiap tahun, dibahas di rapat — atas hitungan yang
    # tak pernah dijalankan. Angkanya sendiri tersimpan di riwayat git kalau
    # keuangan memerlukannya sebagai titik awal.

    # Asumsi kapasitas teoritis (utk analitik utilisasi). Bisa via env.
    kapasitas_siklus_dryer_per_hari: float = 1     # ~1 siklus (sore-besok sore)
    kapasitas_hari_kerja_per_bulan: int = 26
    rendemen_asumsi_persen: float = 64             # dipakai bila belum ada data

settings = Settings()
