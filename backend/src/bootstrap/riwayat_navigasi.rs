//! Pembaca navigasi dan jeda pada Riwayat. Baca saja.
use crate::config::identitas;
use crate::persistence::pembaca::pelanggan;
use crate::presentation::endpoints::{riwayat_jeda, riwayat_jeda_pengeringan, riwayat_navigasi_http};
pub fn configure() -> laravel::foundation::ApplicationBuilder {
    use laravel::config::database::{ConnectionConfig, Database};
    use laravel::db::sqlx::postgres::PgConnectOptions;
    use laravel::prelude::*;
    use std::str::FromStr;
    identitas::siapkan().expect("Konfigurasi identitas wajib");
    Application::configure()
        .with_config(|config, _| {
            let options=PgConnectOptions::from_str(&identitas::url()).expect("URL PostgreSQL")
                .application_name("padiflow-riwayat-navigasi");
            let database=config.section_mut::<Database>(); database.default="postgres".into();
            database.add_connection("postgres",ConnectionConfig::postgres(options)
                .max_connections(1).acquire_timeout(std::time::Duration::from_millis(750))
                .initialize("SET default_transaction_read_only=on")
                .initialize("SET statement_timeout='2000ms'"));
        })
        .with_routing(|router,_| {
            router.api(|route| {
                route.post("/v1/riwayat/navigasi",riwayat_navigasi_http::masuk);
                route.get("/riwayat/readiness",pelanggan::readiness);
                route.post("/v1/riwayat/jeda",riwayat_jeda::baca);
                route.post("/v1/riwayat/jeda-sosoh",riwayat_jeda::baca_sosoh);
                route.post("/v1/riwayat/jeda-giling-rest",riwayat_jeda::baca_rest_giling);
                route.post("/v1/riwayat/jeda-sosoh-rest",riwayat_jeda::baca_rest_sosoh);
                route.post("/v1/riwayat/jeda-pengeringan",riwayat_jeda_pengeringan::baca);
                route.post("/v1/riwayat/jeda-pengeringan-rest",riwayat_jeda_pengeringan::baca_rest);
            });
            router.health("/up");
        })
}
