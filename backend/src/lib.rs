//! Backend Rust PadiFlow, satu crate berlapis.
//!
//! `bootstrap` merakit server, `presentation` HTTP, `business` aturan, dan
//! `persistence` SQL. Setiap proses di `bin/` memakai kolam koneksinya sendiri.
pub mod bootstrap;
pub mod business;
pub mod config;
pub mod persistence;
pub mod presentation;
