# Candidate-only overlay; existing root Dockerfile/provider image is unchanged.
# Required PADIFLOW_RUNTIME_IMAGE must be a coordinator-verified base image digest.
ARG PADIFLOW_RUNTIME_IMAGE
ARG PADIFLOW_NODE_IMAGE=node:24-bookworm-slim
FROM rust:1.99.0-slim-bookworm@sha256:ba81bc3eaa4422af576c0262515d96b0111a628a6ccc2c86557cf55c9a4bbee0 AS riwayat-rust
WORKDIR /source
ENV CARGO_BUILD_JOBS=1
COPY backend/modules/riwayat-navigasi ./backend/modules/riwayat-navigasi
COPY backend/src ./backend/src
COPY tests/rust ./tests/rust
COPY tests/fixtures ./tests/fixtures
COPY rust-reader/src/pelanggan.rs ./rust-reader/src/pelanggan.rs
RUN cargo build --locked --release --manifest-path backend/modules/riwayat-navigasi/Cargo.toml --features laravel-http --bin padiflow-riwayat-navigasi

FROM ${PADIFLOW_NODE_IMAGE} AS riwayat-ui
WORKDIR /ui
COPY frontend/riwayat-navigasi/package.json frontend/riwayat-navigasi/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/riwayat-navigasi/src ./src
COPY frontend/riwayat-navigasi/scripts ./scripts
COPY frontend/riwayat-navigasi/vite.config.ts frontend/riwayat-navigasi/tsconfig.json ./
RUN npm run build

FROM ${PADIFLOW_RUNTIME_IMAGE}
WORKDIR /app
RUN python -c "import hashlib; from pathlib import Path; expected={'app/main.py': '4e3a6a57f45ee94a1edec0ffa06f5fd90dbb5178bd7fa40a0edae1b2dad3318f', 'app/web/laporan_navigasi.py': 'ad30139710351acfc15cceaf9d2cf36c86a2c3714e3424f980b8038b62e72d5f', 'app/web/layar_sosoh.py': 'd09b21f983c9833191c9bb92653474338291307a51367cedeaafbd571bfde81c', 'app/web/layar_riwayat.py': '6fd66f3fbdd8fc09c3ab22c003bcf31e4cb665e8c993054f29bfcf1d0924fa88'}; assert all(hashlib.sha256(Path(k).read_bytes()).hexdigest()==v for k,v in expected.items()), 'Base source differs: reconcile provider/shared changes before overlay'"
COPY --from=riwayat-rust /source/backend/modules/riwayat-navigasi/target/release/padiflow-riwayat-navigasi /app/bin/padiflow-riwayat-navigasi
COPY --from=riwayat-ui /ui/dist /app/frontend/riwayat-navigasi/dist
COPY app/main.py /app/app/main.py
COPY app/web/laporan_navigasi.py /app/app/web/laporan_navigasi.py
COPY app/web/riwayat_navigasi_bridge.py app/web/riwayat_navigasi_frontend.py app/web/riwayat_jeda_rust.py app/web/layar_riwayat.py app/web/layar_sosoh.py app/web/riwayat_jeda_api.py /app/app/web/
# Opt-in after integration gates; root image entrypoint/CMD remain inherited.
ENV PADIFLOW_RIWAYAT_RUST=0 PADIFLOW_RIWAYAT_REACT=0 PADIFLOW_RIWAYAT_JEDA_RUST=0 PADIFLOW_RIWAYAT_JEDA_SOSOH_RUST=0 PADIFLOW_RIWAYAT_JEDA_REST=0 PADIFLOW_RIWAYAT_JEDA_REACT=0 PADIFLOW_RIWAYAT_JEDA_SOSOH_REST=0 PADIFLOW_RIWAYAT_JEDA_SOSOH_REACT=0
