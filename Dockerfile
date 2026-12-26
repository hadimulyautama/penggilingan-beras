# Image PadiFlow: FastAPI dan satu pekerja latar dalam satu kontainer.
# Multi-arch: jalan di ARM64 (Oracle Ampere A1) maupun AMD64.
FROM rust:1.99.0-slim-bookworm@sha256:ba81bc3eaa4422af576c0262515d96b0111a628a6ccc2c86557cf55c9a4bbee0 AS backend-rust
WORKDIR /source
ENV CARGO_BUILD_JOBS=1
COPY backend ./backend
# Dibaca saat kompilasi: satu SQL bersama Python, dan data acuan uji.
COPY app/services/threshold_authority.sql ./app/services/threshold_authority.sql
COPY tests/rust ./tests/rust
COPY tests/fixtures ./tests/fixtures
WORKDIR /source/backend
RUN SOURCE_DATE_EPOCH=0 cargo build --locked --release && SOURCE_DATE_EPOCH=0 cargo test --locked --release --lib

FROM docker.io/library/node:24-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS frontend
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/tsconfig.json frontend/dist.sha256 ./
COPY frontend/scripts ./scripts
COPY frontend/src ./src
# Sidiknya wajib sama dengan keluaran yang sudah diperiksa.
RUN npm run build && npm run sidik

FROM docker.io/library/python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34 AS pf_giling_sosoh

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY --from=backend-rust \
    /source/backend/target/release/padiflow-pelanggan-reader \
    /source/backend/target/release/padiflow-jeda-kondisi \
    /source/backend/target/release/padiflow-riwayat-navigasi \
    /source/backend/target/release/padiflow-return-out-local \
    /source/backend/target/release/padiflow-ticket-threshold-settings \
    /source/backend/target/release/padiflow-ticket-process-requirement \
    /app/bin/
COPY --from=frontend /ui/dist/riwayat-nav.js /ui/dist/THIRD-PARTY-LICENSES.txt /app/frontend/dist/

# Dependensi Python. tzdata dibutuhkan ZoneInfo (APP_TIMEZONE=Asia/Jakarta).
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt tzdata

# Kode aplikasi + migrasi. hmu_core = skema master bersama (vendored sementara dari
# repo core; nanti diganti submodule saat app pindah ke produksi/). Paket top-level
# → importable via cwd /app tanpa perlu pip install.
COPY hmu_dokumen ./hmu_dokumen
COPY hmu_core ./hmu_core
COPY hmu_identitas ./hmu_identitas
COPY hmu_tampilan ./hmu_tampilan
COPY app ./app
COPY --from=frontend /ui/dist/integration-settings.js /ui/dist/fasilitas-react.js /ui/dist/operasional-react.js /app/app/web/static/
COPY --from=frontend /ui/dist/THIRD-PARTY-LICENSES.txt /app/app/web/static/react-LICENSES.txt
COPY migrations ./migrations
COPY scripts/portal_pelanggan.py ./scripts/portal_pelanggan.py
COPY scripts/hubungkan_perusahaan_lama.py ./scripts/hubungkan_perusahaan_lama.py
COPY scripts/tetapkan_ruang_perusahaan.py ./scripts/tetapkan_ruang_perusahaan.py
COPY alembic.ini .
COPY deploy/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# Commit yang di-build ke image ini, supaya Pengaturan bisa menyebutnya
# (app/web/versi.py). `.git` sengaja tak ikut ke image, jadi satu-satunya
# sumber saat build adalah variabel yang disuntik Railway — dan variabel
# build hanya terlihat bila dideklarasikan ARG. Kosong bila build tak
# dipicu GitHub; saat itu layar menulis "commit ?", bukan mengarang.
ARG RAILWAY_GIT_COMMIT_SHA
RUN printf '%s' "${RAILWAY_GIT_COMMIT_SHA}" > /app/KOMIT

# Migrasi sekali sebelum supervisor memulai satu pekerja latar dan web workers.
# Tetap satu replika/kontainer; scheduler tidak digandakan per web worker.
ENV PADIFLOW_QC_SOSOH_REACT=1 PADIFLOW_QC_GABAH_KERING_DETAIL_RUST=1 PADIFLOW_QC_GABAH_KERING_REACT=1
ENV PADIFLOW_RIWAYAT_RUST=0 PADIFLOW_RIWAYAT_REACT=0 PADIFLOW_RIWAYAT_JEDA_RUST=0 PADIFLOW_RIWAYAT_JEDA_SOSOH_RUST=0 PADIFLOW_RIWAYAT_JEDA_REST=0 PADIFLOW_RIWAYAT_JEDA_REACT=0 PADIFLOW_RIWAYAT_JEDA_SOSOH_REST=0 PADIFLOW_RIWAYAT_JEDA_SOSOH_REACT=0
ENV PADIFLOW_RIWAYAT_JEDA_PENGERINGAN_RUST=0 PADIFLOW_RIWAYAT_JEDA_PENGERINGAN_REST=0 PADIFLOW_RIWAYAT_JEDA_PENGERINGAN_REACT=0
ENV PADIFLOW_JEDA_KONDISI_RUST=1 PADIFLOW_JEDA_KONDISI_SOSOH_RUST=1 PADIFLOW_JEDA_KONDISI_PENGERINGAN_RUST=1 PADIFLOW_JEDA_HENTIKAN_GILING_RUST=1 PADIFLOW_JEDA_LANJUTKAN_GILING_RUST=1 PADIFLOW_JEDA_HENTIKAN_SOSOH_RUST=1 PADIFLOW_JEDA_LANJUTKAN_SOSOH_RUST=1 PADIFLOW_JEDA_HENTIKAN_PENGERINGAN_RUST=1 PADIFLOW_JEDA_LANJUTKAN_PENGERINGAN_RUST=1 PADIFLOW_QC_SOSOH_HASIL_RUST=1 PADIFLOW_QC_SOSOH_SAMPEL_RUST=1 PADIFLOW_QC_SOSOH_BATAL_RUST=1
ENTRYPOINT ["/entrypoint.sh"]
CMD ["python", "-m", "app.server"]

# New policy writes stay OFF until the complete release gate and cutover.
ENV PADIFLOW_TICKET_THRESHOLDS=0 PADIFLOW_RETUR_SUPPLIER_LOCAL=0

# React Facilities; Native HTML remains available when disabled or JavaScript unavailable.
ENV PADIFLOW_FASILITAS_REACT=1

# Presentation candidate stays Native until application and release gates pass.
ENV PADIFLOW_OPERASIONAL_REACT=0
