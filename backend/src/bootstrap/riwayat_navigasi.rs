//! Modul migrasi terisolasi. Registrasi server existing tidak diubah.
//! Auth/capability kanonis harus selesai sebelum repository izin dipanggil.
#[path = "../business/riwayat_navigasi/mod.rs"]
pub mod business;
#[path = "../persistence/riwayat_navigasi/mod.rs"]
pub mod persistence;
#[path = "../presentation/riwayat_navigasi/mod.rs"]
pub mod presentation;

#[cfg(feature = "laravel-http")]
#[path = "../../../rust-reader/src/pelanggan.rs"]
pub(crate) mod pelanggan;

#[cfg(feature = "laravel-http")]
pub fn configure() -> laravel::foundation::ApplicationBuilder {
    use laravel::config::database::{ConnectionConfig, Database};
    use laravel::db::sqlx::postgres::PgConnectOptions;
    use laravel::prelude::*;
    use std::str::FromStr;
    pelanggan::siapkan().expect("Konfigurasi identitas wajib");
    Application::configure()
        .with_config(|config, _| {
            let options=PgConnectOptions::from_str(&pelanggan::url()).expect("URL PostgreSQL")
                .application_name("padiflow-riwayat-navigasi");
            let database=config.section_mut::<Database>(); database.default="postgres".into();
            database.add_connection("postgres",ConnectionConfig::postgres(options)
                .max_connections(1).acquire_timeout(std::time::Duration::from_millis(750))
                .initialize("SET default_transaction_read_only=on")
                .initialize("SET statement_timeout='2000ms'"));
        })
        .with_routing(|router,_| {
            router.api(|route| {
                route.post("/v1/riwayat/navigasi",presentation::http_endpoint::masuk);
                route.get("/riwayat/readiness",pelanggan::readiness);
                route.post("/v1/riwayat/jeda",presentation::jeda_endpoint::baca);
                route.post("/v1/riwayat/jeda-sosoh",presentation::jeda_endpoint::baca_sosoh);
                route.post("/v1/riwayat/jeda-giling-rest",presentation::jeda_endpoint::baca_rest_giling);
                route.post("/v1/riwayat/jeda-sosoh-rest",presentation::jeda_endpoint::baca_rest_sosoh);
                route.post("/v1/riwayat/jeda-pengeringan",presentation::jeda_pengeringan_endpoint::baca);
                route.post("/v1/riwayat/jeda-pengeringan-rest",presentation::jeda_pengeringan_endpoint::baca_rest);
            });
            router.health("/up");
        })
}
