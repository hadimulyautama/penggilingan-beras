use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD};
use hmac::{Hmac, Mac};
use laravel::{
    db::{self, col},
    prelude::*,
};
use serde::{Deserialize, Serialize};
use sha2::Sha256;
use std::{
    sync::OnceLock,
    time::{SystemTime, UNIX_EPOCH},
};

struct Konfigurasi {
    url: String,
    instance: String,
    company_id: i64,
    ruang_id: String,
    sesi_lama_sampai: i64,
    kunci: Vec<u8>,
}
static KONFIG: OnceLock<Konfigurasi> = OnceLock::new();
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
#[derive(db::FromRow)]
struct Pelanggan {
    id: i32,
    nama_pelanggan: String,
}
#[derive(Serialize)]
struct Pilihan {
    value: String,
    label: String,
}

pub fn siapkan() -> Result<(), Box<dyn std::error::Error>> {
    let url = std::env::var("DATABASE_URL")?.replacen("postgresql+asyncpg://", "postgresql://", 1);
    let alamat = url::Url::parse(&url)?;
    let company_id = std::env::var("HMU_COMPANY_ID")?.parse::<i64>()?;
    let ruang_id = std::env::var("HMU_RUANG_DATA")?;
    let kunci = std::env::var("PADIFLOW_RUST_SECRET")?;
    let instance = std::env::var("PADIFLOW_RUST_INSTANCE")?;
    assert!(matches!(alamat.scheme(), "postgres" | "postgresql") && alamat.host_str().is_some());
    assert!(
        (1..=2147483647).contains(&company_id)
            && !ruang_id.is_empty()
            && kunci.len() >= 32
            && instance.len() == 32
    );
    KONFIG
        .set(Konfigurasi {
            url,
            instance,
            company_id,
            ruang_id,
            kunci: kunci.into_bytes(),
            sesi_lama_sampai: std::env::var("HMU_SESI_LAMA_SAMPAI")
                .unwrap_or("0".into())
                .parse()?,
        })
        .map_err(|_| "Konfigurasi berulang")?;
    Ok(())
}
pub fn url() -> String {
    KONFIG.get().expect("Startup wajib").url.clone()
}
pub(super) async fn pastikan_ruang() -> laravel::Result<()> {
    let cfg = KONFIG.get().expect("Startup wajib");
    let nilai = db::table("setelan_pabrik")
        .filter(col("kunci").eq("ruang_data_perusahaan"))
        .value::<String>("nilai")
        .await?
        .ok_or_else(|| laravel::Error::msg("Ruang tidak tersedia"))?;
    let metadata: serde_json::Value =
        serde_json::from_str(&nilai).map_err(|_| laravel::Error::msg("Metadata tidak sah"))?;
    if !ruang_sesuai(&metadata, cfg) {
        return Err(laravel::Error::msg("Ruang berbeda"));
    }
    Ok(())
}
fn ruang_sesuai(metadata: &serde_json::Value, cfg: &Konfigurasi) -> bool {
    metadata["company_id"].as_i64() == Some(cfg.company_id)
        && metadata["ruang_id"].as_str() == Some(cfg.ruang_id.as_str())
        && metadata
            .get("sesi_lama_sampai")
            .map_or(Some(0), |v| v.as_i64())
            == Some(cfg.sesi_lama_sampai)
}

async fn daftar() -> laravel::Result<Vec<Pilihan>> {
    db::transaction(async |_| {
        pastikan_ruang().await?;
        let rows: Vec<Pelanggan> = db::table("pelanggan")
            .select(["id", "nama_pelanggan"])
            .filter(
                col("deleted_at").is_null()
                    & col("status").eq("aktif")
                    & col("kledo_contact_id").is_not_null(),
            )
            .order_by("nama_pelanggan")
            .get()
            .await?;
        Ok(rows
            .into_iter()
            .map(|r| Pilihan {
                value: r.id.to_string(),
                label: r.nama_pelanggan,
            })
            .collect())
    })
    .await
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
fn gagal(status: StatusCode) -> Response {
    (
        status,
        [("cache-control", "no-store")],
        Json(serde_json::json!({"detail":"Pembaca pelanggan belum tersedia."})),
    )
        .into_response()
}
pub async fn index(request: Request) -> Response {
    let cfg = KONFIG.get().expect("Startup wajib");
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs();
    if bukti(
        request.header("x-reader-proof").unwrap_or(""),
        request.header("x-reader-signature").unwrap_or(""),
        cfg,
        now,
        "/api/actions/pelanggan-kledo",
        "pelanggan-kledo:baca",
    )
    .is_err()
    {
        return gagal(StatusCode::FORBIDDEN);
    }
    match tokio::time::timeout(std::time::Duration::from_secs(3), daftar()).await {
        Ok(Ok(rows)) => {
            (StatusCode::OK, [("cache-control", "no-store")], Json(rows)).into_response()
        }
        _ => gagal(StatusCode::SERVICE_UNAVAILABLE),
    }
}
pub async fn readiness(request: Request) -> Response {
    let cfg = KONFIG.get().expect("Startup wajib");
    if request.header("x-reader-instance") != Some(cfg.instance.as_str()) {
        return gagal(StatusCode::FORBIDDEN);
    }
    match tokio::time::timeout(std::time::Duration::from_secs(3),db::transaction(async |_| {
            pastikan_ruang().await?;
            let readonly=db::query!("SELECT current_setting('transaction_read_only')").scalar::<String>().await?;
            if readonly.as_deref()!=Some("on") {return Err(laravel::Error::msg("Transaksi tidak baca-saja"));}
            Ok(())
        })).await {
        Ok(Ok(()))=>(StatusCode::OK,[("cache-control","no-store")],Json(serde_json::json!({"instance":cfg.instance,"contract":1,"database":"read-only-ready","framework":"laravel-rust/0.2.0"}))).into_response(),
        _=>gagal(StatusCode::SERVICE_UNAVAILABLE),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn config() -> Konfigurasi {
        Konfigurasi {
            url: String::new(),
            instance: String::new(),
            company_id: 41,
            ruang_id: "scope-a".into(),
            sesi_lama_sampai: 0,
            kunci: vec![],
        }
    }
    #[test]
    fn metadata_normal_dan_batas_lama_tidak_tersedia() {
        let cfg = config();
        assert!(ruang_sesuai(
            &serde_json::json!({"company_id":41,"ruang_id":"scope-a","sesi_lama_sampai":0}),
            &cfg
        ));
        assert!(ruang_sesuai(
            &serde_json::json!({"company_id":41,"ruang_id":"scope-a"}),
            &cfg
        ));
    }
    #[test]
    fn metadata_rusak_tidak_dianggap_nol() {
        let cfg = config();
        for nilai in [
            serde_json::json!("0"),
            serde_json::json!("invalid"),
            serde_json::json!(null),
            serde_json::json!(false),
            serde_json::json!(0.1),
        ] {
            assert!(!ruang_sesuai(
                &serde_json::json!({"company_id":41,"ruang_id":"scope-a","sesi_lama_sampai":nilai}),
                &cfg
            ));
        }
    }
    #[test]
    fn ruang_dan_perusahaan_tidak_dapat_ditukar() {
        let cfg = config();
        for nilai in [
            serde_json::json!({"company_id":42,"ruang_id":"scope-a"}),
            serde_json::json!({"company_id":41,"ruang_id":"scope-b"}),
            serde_json::json!({"company_id":true,"ruang_id":"scope-a"}),
        ] {
            assert!(!ruang_sesuai(&nilai, &cfg));
        }
    }
}

// Capability tetap diterbitkan sesudah autentikasi native. Setiap jalur
// memeriksa pasangan path/ability sendiri agar bukti pelanggan tak bisa
// dipakai untuk membaca acuan operator, atau sebaliknya.
pub(super) fn izinkan(request: &Request, path: &str, ability: &str) -> bool {
    let cfg = KONFIG.get().expect("Startup wajib");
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
pub(super) fn instansi(request: &Request) -> bool {
    request.header("x-reader-instance")
        == Some(KONFIG.get().expect("Startup wajib").instance.as_str())
}
