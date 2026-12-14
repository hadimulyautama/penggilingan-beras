#[path = "../controllers/riwayat_navigasi.rs"]
pub mod controllers;
#[cfg(feature = "laravel-http")]
#[path = "../endpoints/riwayat_navigasi.rs"]
pub mod endpoints;

#[cfg(feature = "laravel-http")]
#[path = "../endpoints/riwayat_navigasi_http.rs"]
pub mod http_endpoint;

#[cfg(feature="laravel-http")]
#[path="../controllers/riwayat_jeda.rs"]
pub mod jeda_controller;

#[cfg(feature="laravel-http")]
#[path="../endpoints/riwayat_jeda.rs"]
pub mod jeda_endpoint;

#[cfg(feature="laravel-http")]
#[path="../endpoints/riwayat_jeda_pengeringan.rs"]
pub mod jeda_pengeringan_endpoint;
