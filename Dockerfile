# Image PadiFlow: FastAPI dan satu pekerja latar dalam satu kontainer.
# Multi-arch: jalan di ARM64 (Oracle Ampere A1) maupun AMD64.
FROM rust:1.99.0-slim-bookworm@sha256:ba81bc3eaa4422af576c0262515d96b0111a628a6ccc2c86557cf55c9a4bbee0 AS rust-reader
WORKDIR /reader
ENV CARGO_BUILD_JOBS=1
COPY rust-reader/Cargo.toml rust-reader/Cargo.lock ./
COPY rust-reader/src ./src
# Modul migrasi baru berada pada tiga lapis backend, dipakai launcher lama.
COPY backend/src /backend/src
COPY app/services/threshold_authority.sql /app/services/threshold_authority.sql
# Release lib tests use the same sealed Native scoring oracle.
COPY tests/fixtures/qc_giling_score_v1.json /tests/fixtures/qc_giling_score_v1.json
RUN SOURCE_DATE_EPOCH=0 cargo build --locked --release && SOURCE_DATE_EPOCH=0 cargo test --locked --release --lib

# Giling/Sosoh packaging candidate only; no provider source or runtime configuration changes.
FROM docker.io/library/rust:1.99.0-slim-bookworm@sha256:ba81bc3eaa4422af576c0262515d96b0111a628a6ccc2c86557cf55c9a4bbee0 AS riwayat-rust
WORKDIR /source
ENV CARGO_BUILD_JOBS=1
COPY backend/modules/riwayat-navigasi ./backend/modules/riwayat-navigasi
COPY backend/src ./backend/src
COPY tests/rust ./tests/rust
COPY tests/fixtures ./tests/fixtures
COPY rust-reader/src/pelanggan.rs ./rust-reader/src/pelanggan.rs
RUN cargo build --locked --release --manifest-path backend/modules/riwayat-navigasi/Cargo.toml --features laravel-http --bin padiflow-riwayat-navigasi
COPY backend/modules/jeda-kondisi ./backend/modules/jeda-kondisi
RUN cargo build --locked --release --manifest-path backend/modules/jeda-kondisi/Cargo.toml --features laravel-http --bin padiflow-jeda-kondisi --target-dir backend/modules/riwayat-navigasi/target

FROM docker.io/library/node:24-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS riwayat-ui
WORKDIR /ui
COPY frontend/riwayat-navigasi/package.json frontend/riwayat-navigasi/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/riwayat-navigasi/src ./src
COPY frontend/riwayat-navigasi/scripts ./scripts
COPY frontend/riwayat-navigasi/vite.config.ts frontend/riwayat-navigasi/tsconfig.json ./
RUN npm run build
RUN node -e 'const f=require("node:fs"),c=require("node:crypto");if(c.createHash("sha256").update(f.readFileSync("dist/riwayat-nav.js")).digest("hex")!=="6d227d2ad2b7be7a05003e21471c299dbfff1b02a3981534c148ddfbe72b06d0")process.exit(2)'

WORKDIR /ui-integration
COPY frontend/integration-settings/package.json frontend/integration-settings/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/integration-settings/src ./src
COPY frontend/integration-settings/scripts ./scripts
COPY frontend/integration-settings/vite.config.ts frontend/integration-settings/tsconfig.json ./
RUN npm run build

WORKDIR /ui-fasilitas
COPY frontend/fasilitas/package.json frontend/fasilitas/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/fasilitas/src ./src
COPY frontend/fasilitas/scripts ./scripts
COPY frontend/fasilitas/vite.config.ts frontend/fasilitas/tsconfig.json ./
RUN npm run build

WORKDIR /ui-operasional
COPY frontend/operasional/package.json frontend/operasional/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/operasional/src ./src
COPY frontend/operasional/scripts ./scripts
COPY frontend/operasional/vite.config.ts frontend/operasional/tsconfig.json ./
RUN npm run build

FROM docker.io/library/python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34 AS pf_giling_sosoh

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY --from=rust-reader /reader/target/release/padiflow-pelanggan-reader /app/bin/padiflow-pelanggan-reader
COPY --from=rust-reader /reader/target/release/padiflow-return-out-local /app/bin/padiflow-return-out-local
COPY --from=rust-reader /reader/target/release/padiflow-ticket-threshold-settings /app/bin/padiflow-ticket-threshold-settings
COPY --from=rust-reader /reader/target/release/padiflow-ticket-process-requirement /app/bin/padiflow-ticket-process-requirement
COPY --from=riwayat-rust /source/backend/modules/riwayat-navigasi/target/release/padiflow-riwayat-navigasi /app/bin/padiflow-riwayat-navigasi
COPY --from=riwayat-rust /source/backend/modules/riwayat-navigasi/target/release/padiflow-jeda-kondisi /app/bin/padiflow-jeda-kondisi
COPY --from=riwayat-ui /ui/dist /app/frontend/riwayat-navigasi/dist
RUN python -c "from pathlib import Path; import hashlib,os; expected={'frontend/riwayat-navigasi/dist/riwayat-nav.js': '6d227d2ad2b7be7a05003e21471c299dbfff1b02a3981534c148ddfbe72b06d0', 'frontend/riwayat-navigasi/dist/THIRD-PARTY-LICENSES.txt': '759f02b5afb6ca84446d9c811992e8a7709c4a9a145aad5544e84959a2aacfa0'}; assert all(hashlib.sha256(Path(k).read_bytes()).hexdigest()==v for k,v in expected.items()); assert all(os.access(p,os.X_OK) for p in ('/app/bin/padiflow-pelanggan-reader','/app/bin/padiflow-riwayat-navigasi','/app/bin/padiflow-jeda-kondisi','/app/bin/padiflow-return-out-local','/app/bin/padiflow-ticket-threshold-settings','/app/bin/padiflow-ticket-process-requirement'))"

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
COPY --from=riwayat-ui /ui-integration/dist/integration-settings.js /app/app/web/static/integration-settings.js
COPY --from=riwayat-ui /ui-integration/dist/THIRD-PARTY-LICENSES.txt /app/app/web/static/integration-settings-LICENSES.txt
RUN python -c "from pathlib import Path; import hashlib; expected={'app/web/static/integration-settings.js': '7cf12a09b19656fb81ef93776f3555c851533831d7baa9d33e528576b138b2a9', 'app/web/static/integration-settings-LICENSES.txt': '759f02b5afb6ca84446d9c811992e8a7709c4a9a145aad5544e84959a2aacfa0'}; assert all(hashlib.sha256(Path(k).read_bytes()).hexdigest()==v for k,v in expected.items())"
COPY --from=riwayat-ui /ui-fasilitas/dist/fasilitas-react.js /app/app/web/static/fasilitas-react.js
COPY --from=riwayat-ui /ui-fasilitas/dist/THIRD-PARTY-LICENSES.txt /app/app/web/static/fasilitas-react-LICENSES.txt
RUN python -c "from pathlib import Path; import hashlib; expected={'app/web/static/fasilitas-react.js':'5e43a068f51ffbbafd5e862cc82e16a5b591717d458e281689a58493c5247204','app/web/static/fasilitas-react-LICENSES.txt':'759f02b5afb6ca84446d9c811992e8a7709c4a9a145aad5544e84959a2aacfa0'}; observed={k:hashlib.sha256(Path(k).read_bytes()).hexdigest() for k in expected}; print(observed); assert observed==expected"
COPY --from=riwayat-ui /ui-operasional/dist/operasional-react.js /app/app/web/static/operasional-react.js
COPY --from=riwayat-ui /ui-operasional/dist/THIRD-PARTY-LICENSES.txt /app/app/web/static/operasional-react-LICENSES.txt
RUN python -c "from pathlib import Path; import hashlib; expected={'app/web/static/operasional-react.js':'4af647d113d7c9441c9b86234963507db80efdae68173d1326a97a8681feba50','app/web/static/operasional-react-LICENSES.txt':'759f02b5afb6ca84446d9c811992e8a7709c4a9a145aad5544e84959a2aacfa0'}; observed={k:hashlib.sha256(Path(k).read_bytes()).hexdigest() for k in expected}; print(observed); assert observed==expected"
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
