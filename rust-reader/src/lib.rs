#[path="../../backend/src/business/services/qc_pk_luar_detail.rs"]
mod qc_pk_luar_business;
#[path="../../backend/src/persistence/dao/qc_pk_luar_detail.rs"]
mod qc_pk_luar_dao;
#[path="../../backend/src/presentation/endpoints/qc_pk_luar_detail.rs"]
mod qc_pk_luar_presentation;
#[path="../../backend/src/business/services/qc_giling_detail.rs"]
mod qc_giling_business;
#[path="../../backend/src/persistence/dao/qc_giling_detail.rs"]
mod qc_giling_dao;
#[path="../../backend/src/presentation/endpoints/qc_giling_detail.rs"]
mod qc_giling_presentation;
#[path="../../backend/src/business/services/qc_pk_luar_list.rs"]
mod qc_pk_list_business;
#[path="../../backend/src/persistence/dao/qc_pk_luar_list.rs"]
mod qc_pk_list_dao;
#[path="../../backend/src/presentation/endpoints/qc_pk_luar_list.rs"]
mod qc_pk_list_presentation;
mod acuan;
mod lini;
mod pelanggan;
mod qc;
#[path="../../backend/src/business/services/qc_gabah_kering_detail.rs"]
mod qc_dry_business;
#[path="../../backend/src/persistence/dao/qc_gabah_kering_detail.rs"]
mod qc_dry_dao;
#[path="../../backend/src/presentation/endpoints/qc_gabah_kering_detail.rs"]
mod qc_dry_presentation;
#[path="../../backend/src/business/services/qc_sosoh_estimasi.rs"]
mod qc_estimate_business;
#[path="../../backend/src/presentation/endpoints/qc_sosoh_estimasi.rs"]
mod qc_estimate_presentation;
#[path="../../backend/src/business/services/qc_sosoh_detail.rs"]
mod qc_detail_business;
#[path="../../backend/src/persistence/dao/qc_sosoh_detail.rs"]
mod qc_detail_dao;
#[path="../../backend/src/presentation/endpoints/qc_sosoh_detail.rs"]
mod qc_detail_presentation;
#[path = "../../backend/src/lib.rs"]
mod pengiriman_status;
use laravel::config::database::{ConnectionConfig, Database};
use laravel::db::sqlx::postgres::PgConnectOptions;
use laravel::foundation::ApplicationBuilder;
use laravel::prelude::*;
use std::str::FromStr;
pub fn configure() -> ApplicationBuilder {
    pelanggan::siapkan().expect("Konfigurasi pembaca pelanggan tidak sah");
    Application::configure()
        .with_config(|config, _| {
            let options = PgConnectOptions::from_str(&pelanggan::url())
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
                route.get("/v1/qc-gabah-kering-detail", qc_dry_presentation::index);
                route.get("/v1/qc-giling-detail", qc_giling_presentation::index);
                route.get("/v1/qc-pk-luar-detail", qc_pk_luar_presentation::index);
                route.get("/v1/qc-pk-luar-list", qc_pk_list_presentation::list);
                route.get("/v1/qc-pk-luar-picker", qc_pk_list_presentation::picker);
                route.get("/v1/qc-sosoh-detail", qc_detail_presentation::index);
                route.post("/v1/qc-sosoh-estimasi", qc_estimate_presentation::index);
                route.get("/v1/qc/readiness", qc::readiness);
                route.get("/v1/pengiriman-status", pengiriman_status::presentation::endpoints::status);
            });
            router.health("/up");
        })
}
