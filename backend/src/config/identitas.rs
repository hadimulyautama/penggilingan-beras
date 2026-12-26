//! Identitas perusahaan dan kunci bersama dari launcher Python. Disetel sekali.
use std::sync::OnceLock;

pub(crate) struct Konfigurasi {
    pub(crate) url: String,
    pub(crate) instance: String,
    pub(crate) company_id: i64,
    pub(crate) ruang_id: String,
    pub(crate) sesi_lama_sampai: i64,
    pub(crate) kunci: Vec<u8>,
}
static KONFIG: OnceLock<Konfigurasi> = OnceLock::new();

pub(crate) fn ambil() -> &'static Konfigurasi {
    KONFIG.get().expect("Startup wajib")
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
    ambil().url.clone()
}
