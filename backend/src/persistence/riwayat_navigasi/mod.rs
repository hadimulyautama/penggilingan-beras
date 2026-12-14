#[path = "../dao/riwayat_navigasi.rs"]
pub mod dao;
#[path = "../repositories/riwayat_navigasi.rs"]
pub mod repositories;

#[cfg(feature = "laravel-http")]
#[path = "../dao/riwayat_navigasi_http.rs"]
pub mod http_dao;

#[cfg(feature="laravel-http")]
#[path="../repositories/riwayat_jeda.rs"]
pub mod jeda_repository;

#[cfg(feature="laravel-http")]
#[path="../dao/riwayat_jeda.rs"]
pub mod jeda_dao;

#[cfg(feature="laravel-http")]
#[path="../repositories/riwayat_jeda_pengeringan.rs"]
pub mod jeda_pengeringan_repository;
#[cfg(feature="laravel-http")]
#[path="../dao/riwayat_jeda_pengeringan.rs"]
pub mod jeda_pengeringan_dao;
