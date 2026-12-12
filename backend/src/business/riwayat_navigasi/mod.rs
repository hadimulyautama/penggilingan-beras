#[path = "../services/riwayat_navigasi.rs"]
pub mod services;
#[path = "../use_cases/riwayat_navigasi.rs"]
pub mod use_cases;

#[cfg(feature="laravel-http")]
#[path="../services/riwayat_jeda.rs"]
pub mod jeda_service;

#[cfg(feature="laravel-http")]
#[path="../use_cases/riwayat_jeda.rs"]
pub mod jeda_use_case;
