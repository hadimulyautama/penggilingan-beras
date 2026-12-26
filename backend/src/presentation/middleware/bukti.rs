//! Bukti bertanda tangan yang diterbitkan Python sesudah autentikasi.
use crate::config::identitas::{self, Konfigurasi};
use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD};
use hmac::{Hmac, Mac};
use laravel::prelude::*;
use serde::Deserialize;
use sha2::Sha256;
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Bukti {
    company_id: i64,
    ruang_id: String,
    actor: i64,
    exp: u64,
    path: String,
    contract: u8,
    ability: String,
}
fn bukti(
    encoded: &str,
    sig: &str,
    cfg: &Konfigurasi,
    now: u64,
    path: &str,
    ability: &str,
) -> Result<(), StatusCode> {
    if encoded.len() > 2048 || sig.len() > 128 {
        return Err(StatusCode::FORBIDDEN);
    }
    let mut mac = Hmac::<Sha256>::new_from_slice(&cfg.kunci).map_err(|_| StatusCode::FORBIDDEN)?;
    mac.update(encoded.as_bytes());
    mac.verify_slice(
        &URL_SAFE_NO_PAD
            .decode(sig)
            .map_err(|_| StatusCode::FORBIDDEN)?,
    )
    .map_err(|_| StatusCode::FORBIDDEN)?;
    let p: Bukti = serde_json::from_slice(
        &URL_SAFE_NO_PAD
            .decode(encoded)
            .map_err(|_| StatusCode::FORBIDDEN)?,
    )
    .map_err(|_| StatusCode::FORBIDDEN)?;
    if p.company_id != cfg.company_id
        || p.ruang_id != cfg.ruang_id
        || p.actor <= 0
        || p.exp < now
        || p.exp > now + 5
        || p.path != path
        || p.contract != 1
        || p.ability != ability
    {
        return Err(StatusCode::FORBIDDEN);
    }
    Ok(())
}
// Capability tetap diterbitkan sesudah autentikasi native. Setiap jalur
// memeriksa pasangan path/ability sendiri agar bukti pelanggan tak bisa
// dipakai untuk membaca acuan operator, atau sebaliknya.
pub(crate) fn izinkan(request: &Request, path: &str, ability: &str) -> bool {
    let cfg = identitas::ambil();
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs();
    bukti(
        request.header("x-reader-proof").unwrap_or(""),
        request.header("x-reader-signature").unwrap_or(""),
        cfg,
        now,
        path,
        ability,
    )
    .is_ok()
}
pub(crate) fn instansi(request: &Request) -> bool {
    request.header("x-reader-instance")
        == Some(identitas::ambil().instance.as_str())
}
