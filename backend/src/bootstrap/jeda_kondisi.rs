//! Penulis kondisi jeda dan QC. Kolamnya terpisah dari pembaca.
use crate::config::identitas;
use crate::presentation::endpoints::{
    jeda_hentikan_giling, jeda_hentikan_pengeringan, jeda_hentikan_sosoh, jeda_kondisi,
    jeda_lanjutkan_giling, jeda_lanjutkan_pengeringan, jeda_lanjutkan_sosoh, qc_gabah_kering_write,
    qc_pk_luar_write, qc_sosoh_batal, qc_sosoh_hasil, qc_sosoh_sampel,
};
pub fn configure() -> laravel::foundation::ApplicationBuilder {
 use laravel::{prelude::*,config::database::{ConnectionConfig,Database},db::sqlx::postgres::PgConnectOptions};
 use std::str::FromStr;
 identitas::siapkan().expect("Identitas writer wajib");
 Application::configure().with_config(|config,_|{
  let options=PgConnectOptions::from_str(&identitas::url()).expect("URL PostgreSQL").application_name("padiflow-jeda-kondisi");
  let db=config.section_mut::<Database>();db.default="postgres".into();
  db.add_connection("postgres",ConnectionConfig::postgres(options).max_connections(1)
   .acquire_timeout(std::time::Duration::from_millis(1000))
   .initialize("SET statement_timeout='5000ms'").initialize("SET lock_timeout='1500ms'"));
 }).with_routing(|router,_|{
  router.api(|route|{
   route.post("/v1/jeda-kondisi/giling",jeda_kondisi::simpan);
   route.post("/v1/jeda-kondisi/status",jeda_kondisi::status);
   route.post("/v1/jeda-kondisi/penyosohan",jeda_kondisi::simpan_penyosohan);
   route.post("/v1/jeda-kondisi/status-penyosohan",jeda_kondisi::status_penyosohan);
   route.post("/v1/jeda-kondisi/pengeringan",jeda_kondisi::simpan_pengeringan);
   route.post("/v1/jeda-kondisi/status-pengeringan",jeda_kondisi::status_pengeringan);
   route.post("/v1/jeda-hentikan/giling",jeda_hentikan_giling::simpan);
   route.post("/v1/jeda-hentikan/status-giling",jeda_hentikan_giling::status);
   route.post("/v1/jeda-lanjutkan/giling",jeda_lanjutkan_giling::simpan);
   route.post("/v1/jeda-lanjutkan/status-giling",jeda_lanjutkan_giling::status);
   route.post("/v1/jeda-hentikan/penyosohan",jeda_hentikan_sosoh::simpan);
   route.post("/v1/jeda-hentikan/status-penyosohan",jeda_hentikan_sosoh::status);
   route.post("/v1/jeda-lanjutkan/penyosohan",jeda_lanjutkan_sosoh::simpan);
   route.post("/v1/jeda-lanjutkan/status-penyosohan",jeda_lanjutkan_sosoh::status);
   route.post("/v1/jeda-hentikan/pengeringan",jeda_hentikan_pengeringan::simpan);
   route.post("/v1/jeda-hentikan/status-pengeringan",jeda_hentikan_pengeringan::status);
   route.post("/v1/jeda-lanjutkan/pengeringan",jeda_lanjutkan_pengeringan::simpan);
   route.post("/v1/jeda-lanjutkan/status-pengeringan",jeda_lanjutkan_pengeringan::status);
   route.post("/v1/qc-sosoh/hasil",qc_sosoh_hasil::simpan);
   route.post("/v1/qc-sosoh/status-hasil",qc_sosoh_hasil::status);
   route.post("/v1/qc-sosoh/sampel",qc_sosoh_sampel::simpan);
   route.post("/v1/qc-sosoh/status-sampel",qc_sosoh_sampel::status);
   route.post("/v1/qc-sosoh/batal",qc_sosoh_batal::simpan);
   route.post("/v1/qc-sosoh/status-batal",qc_sosoh_batal::status);
   route.post("/v1/qc-gabah-kering/simpan",qc_gabah_kering_write::simpan);
   route.post("/v1/qc-gabah-kering/status",qc_gabah_kering_write::status);
   route.post("/v1/qc-pk-luar/simpan",qc_pk_luar_write::simpan);
   route.post("/v1/qc-pk-luar/status",qc_pk_luar_write::status);
   route.get("/jeda-kondisi/readiness",jeda_kondisi::readiness);
  });
  router.health("/up");
 })
}
