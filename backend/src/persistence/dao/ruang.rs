//! Basis data yang tersambung harus milik perusahaan ini.
use crate::config::identitas::{self, Konfigurasi};
use laravel::db::{self, col};

pub(crate) async fn pastikan_ruang() -> laravel::Result<()> {
    let cfg = identitas::ambil();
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
