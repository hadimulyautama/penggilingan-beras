//! Penulis kondisi jeda saja; pool ini tidak dipakai pembaca read-only existing.
#[cfg(feature="laravel-http")]
#[path="../business/services/jeda_kondisi.rs"]
pub mod business;
#[cfg(feature="laravel-http")]
#[path="../persistence/dao/jeda_kondisi.rs"]
pub mod persistence;
#[cfg(feature="laravel-http")]
#[path="../presentation/endpoints/jeda_kondisi.rs"]
pub mod presentation;
#[cfg(feature="laravel-http")]
#[path="../../../rust-reader/src/pelanggan.rs"]
pub(crate) mod pelanggan;

#[cfg(feature="laravel-http")]
#[path="../business/services/jeda_hentikan_giling.rs"]
pub mod halt_business;
#[cfg(feature="laravel-http")]
#[path="../persistence/dao/jeda_hentikan_giling.rs"]
pub mod halt_persistence;
#[cfg(feature="laravel-http")]
#[path="../presentation/endpoints/jeda_hentikan_giling.rs"]
pub mod halt_presentation;

#[cfg(feature="laravel-http")]
#[path="../business/services/jeda_lanjutkan_giling.rs"]
pub mod resume_business;
#[cfg(feature="laravel-http")]
#[path="../persistence/dao/jeda_lanjutkan_giling.rs"]
pub mod resume_persistence;
#[cfg(feature="laravel-http")]
#[path="../presentation/endpoints/jeda_lanjutkan_giling.rs"]
pub mod resume_presentation;

#[cfg(feature="laravel-http")]
#[path="../business/services/jeda_hentikan_sosoh.rs"]
pub mod sosoh_halt_business;
#[cfg(feature="laravel-http")]
#[path="../persistence/dao/jeda_hentikan_sosoh.rs"]
pub mod sosoh_halt_persistence;
#[cfg(feature="laravel-http")]
#[path="../presentation/endpoints/jeda_hentikan_sosoh.rs"]
pub mod sosoh_halt_presentation;

#[cfg(feature="laravel-http")]
#[path="../business/services/jeda_lanjutkan_sosoh.rs"]
pub mod sosoh_resume_business;
#[cfg(feature="laravel-http")]
#[path="../persistence/dao/jeda_lanjutkan_sosoh.rs"]
pub mod sosoh_resume_persistence;
#[cfg(feature="laravel-http")]
#[path="../presentation/endpoints/jeda_lanjutkan_sosoh.rs"]
pub mod sosoh_resume_presentation;

#[cfg(feature="laravel-http")]
#[path="../business/services/jeda_hentikan_pengeringan.rs"]
pub mod drying_halt_business;
#[cfg(feature="laravel-http")]
#[path="../persistence/dao/jeda_hentikan_pengeringan.rs"]
pub mod drying_halt_persistence;
#[cfg(feature="laravel-http")]
#[path="../presentation/endpoints/jeda_hentikan_pengeringan.rs"]
pub mod drying_halt_presentation;

#[cfg(feature="laravel-http")]
#[path="../business/services/jeda_lanjutkan_pengeringan.rs"]
pub mod drying_resume_business;
#[cfg(feature="laravel-http")]
#[path="../persistence/dao/jeda_lanjutkan_pengeringan.rs"]
pub mod drying_resume_persistence;
#[cfg(feature="laravel-http")]
#[path="../presentation/endpoints/jeda_lanjutkan_pengeringan.rs"]
pub mod drying_resume_presentation;

#[cfg(feature="laravel-http")]
#[path="../business/services/qc_sosoh_hasil.rs"]
pub mod qc_result_business;
#[cfg(feature="laravel-http")]
#[path="../persistence/dao/qc_sosoh_hasil.rs"]
pub mod qc_result_persistence;
#[cfg(feature="laravel-http")]
#[path="../presentation/endpoints/qc_sosoh_hasil.rs"]
pub mod qc_result_presentation;

#[cfg(feature="laravel-http")]
#[path="../business/services/qc_sosoh_sampel.rs"]
pub mod qc_sample_business;
#[cfg(feature="laravel-http")]
#[path="../persistence/dao/qc_sosoh_sampel.rs"]
pub mod qc_sample_persistence;
#[cfg(feature="laravel-http")]
#[path="../presentation/endpoints/qc_sosoh_sampel.rs"]
pub mod qc_sample_presentation;

#[cfg(feature="laravel-http")]
#[path="../business/services/qc_sosoh_batal.rs"]
pub mod qc_cancel_business;
#[cfg(feature="laravel-http")]
#[path="../persistence/dao/qc_sosoh_batal.rs"]
pub mod qc_cancel_persistence;
#[cfg(feature="laravel-http")]
#[path="../presentation/endpoints/qc_sosoh_batal.rs"]
pub mod qc_cancel_presentation;

#[cfg(feature="laravel-http")]
#[path="../business/services/qc_gabah_kering_write.rs"]
pub mod qc_gabah_write_business;
#[cfg(feature="laravel-http")]
#[path="../persistence/dao/qc_gabah_kering_write.rs"]
pub mod qc_gabah_write_persistence;
#[cfg(feature="laravel-http")]
#[path="../presentation/endpoints/qc_gabah_kering_write.rs"]
pub mod qc_gabah_write_presentation;

#[cfg(feature="laravel-http")]
#[path="../business/services/qc_pk_luar_write.rs"]
pub mod qc_pk_luar_write_business;
#[cfg(feature="laravel-http")]
#[path="../persistence/dao/qc_pk_luar_write.rs"]
pub mod qc_pk_luar_write_persistence;
#[cfg(feature="laravel-http")]
#[path="../presentation/endpoints/qc_pk_luar_write.rs"]
pub mod qc_pk_luar_write_presentation;
#[cfg(feature="laravel-http")]
pub fn configure() -> laravel::foundation::ApplicationBuilder {
 use laravel::{prelude::*,config::database::{ConnectionConfig,Database},db::sqlx::postgres::PgConnectOptions};
 use std::str::FromStr;
 pelanggan::siapkan().expect("Identitas writer wajib");
 Application::configure().with_config(|config,_|{
  let options=PgConnectOptions::from_str(&pelanggan::url()).expect("URL PostgreSQL").application_name("padiflow-jeda-kondisi");
  let db=config.section_mut::<Database>();db.default="postgres".into();
  db.add_connection("postgres",ConnectionConfig::postgres(options).max_connections(1)
   .acquire_timeout(std::time::Duration::from_millis(1000))
   .initialize("SET statement_timeout='5000ms'").initialize("SET lock_timeout='1500ms'"));
 }).with_routing(|router,_|{
  router.api(|route|{
   route.post("/v1/jeda-kondisi/giling",presentation::simpan);
   route.post("/v1/jeda-kondisi/status",presentation::status);
   route.post("/v1/jeda-kondisi/penyosohan",presentation::simpan_penyosohan);
   route.post("/v1/jeda-kondisi/status-penyosohan",presentation::status_penyosohan);
   route.post("/v1/jeda-kondisi/pengeringan",presentation::simpan_pengeringan);
   route.post("/v1/jeda-kondisi/status-pengeringan",presentation::status_pengeringan);
   route.post("/v1/jeda-hentikan/giling",halt_presentation::simpan);
   route.post("/v1/jeda-hentikan/status-giling",halt_presentation::status);
   route.post("/v1/jeda-lanjutkan/giling",resume_presentation::simpan);
   route.post("/v1/jeda-lanjutkan/status-giling",resume_presentation::status);
   route.post("/v1/jeda-hentikan/penyosohan",sosoh_halt_presentation::simpan);
   route.post("/v1/jeda-hentikan/status-penyosohan",sosoh_halt_presentation::status);
   route.post("/v1/jeda-lanjutkan/penyosohan",sosoh_resume_presentation::simpan);
   route.post("/v1/jeda-lanjutkan/status-penyosohan",sosoh_resume_presentation::status);
   route.post("/v1/jeda-hentikan/pengeringan",drying_halt_presentation::simpan);
   route.post("/v1/jeda-hentikan/status-pengeringan",drying_halt_presentation::status);
   route.post("/v1/jeda-lanjutkan/pengeringan",drying_resume_presentation::simpan);
   route.post("/v1/jeda-lanjutkan/status-pengeringan",drying_resume_presentation::status);
   route.post("/v1/qc-sosoh/hasil",qc_result_presentation::simpan);
   route.post("/v1/qc-sosoh/status-hasil",qc_result_presentation::status);
   route.post("/v1/qc-sosoh/sampel",qc_sample_presentation::simpan);
   route.post("/v1/qc-sosoh/status-sampel",qc_sample_presentation::status);
   route.post("/v1/qc-sosoh/batal",qc_cancel_presentation::simpan);
   route.post("/v1/qc-sosoh/status-batal",qc_cancel_presentation::status);
   route.post("/v1/qc-gabah-kering/simpan",qc_gabah_write_presentation::simpan);
   route.post("/v1/qc-gabah-kering/status",qc_gabah_write_presentation::status);
   route.post("/v1/qc-pk-luar/simpan",qc_pk_luar_write_presentation::simpan);
   route.post("/v1/qc-pk-luar/status",qc_pk_luar_write_presentation::status);
   route.get("/jeda-kondisi/readiness",presentation::readiness);
  });
  router.health("/up");
 })
}
