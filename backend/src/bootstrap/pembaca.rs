//! Server pembaca: acuan, lini, pelanggan, QC, dan status pengiriman. Baca saja.
use crate::config::identitas;
use crate::persistence::pembaca::{acuan, lini, pelanggan, qc};
use crate::presentation::endpoints;
use laravel::config::database::{ConnectionConfig, Database};
use laravel::db::sqlx::postgres::PgConnectOptions;
use laravel::foundation::ApplicationBuilder;
use laravel::prelude::*;
use std::str::FromStr;
pub fn configure() -> ApplicationBuilder {
    identitas::siapkan().expect("Konfigurasi pembaca pelanggan tidak sah");
    Application::configure()
        .with_config(|config, _| {
            let options = PgConnectOptions::from_str(&identitas::url())
                .expect("URL PostgreSQL")
                .application_name("padiflow-pelanggan-laravel-rust");
            let database = config.section_mut::<Database>();
            database.default = "postgres".into();
            database.add_connection(
                "postgres",
                ConnectionConfig::postgres(options)
                    .max_connections(2)
                    .acquire_timeout(std::time::Duration::from_millis(750))
                    .initialize("SET default_transaction_read_only=on")
                    .initialize("SET statement_timeout='2000ms'"),
            );
        })
        .with_routing(|router, _| {
            router.api(|route| {
                route.get("/v1/pelanggan-kledo", pelanggan::index);
                route.get("/readiness", pelanggan::readiness);
                route.get("/v1/acuan", acuan::index);
                route.get("/v1/lini-produksi", lini::index);
                route.get("/v1/lini-produksi/readiness", lini::readiness);
                route.get("/v1/acuan/readiness", acuan::readiness);
                route.get("/v1/qc", qc::index);
                route.get("/v1/qc-gabah-kering-detail", endpoints::qc_gabah_kering_detail::index);
                route.get("/v1/qc-giling-detail", endpoints::qc_giling_detail::index);
                route.get("/v1/qc-pk-luar-detail", endpoints::qc_pk_luar_detail::index);
                route.get("/v1/qc-sosoh-detail", endpoints::qc_sosoh_detail::index);
                route.post("/v1/qc-sosoh-estimasi", endpoints::qc_sosoh_estimasi::index);
                route.get("/v1/qc/readiness", qc::readiness);
                route.get("/v1/pengiriman-status", endpoints::pengiriman_status::status);
            });
            router.health("/up");
        })
}
