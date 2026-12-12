use crate::business::{services::Keputusan, use_cases::{self, RepositoryIzin}};

/// Pasangan query harus sudah di-decode oleh adapter HTTP, tetap ordered/multi.
/// Tidak menerima field role, tenant atau izin dari browser.
pub fn masuk(repo: &impl RepositoryIzin, pairs: &[(String, String)]) -> Keputusan {
    use_cases::masuk(repo, pairs)
}

#[cfg(feature="laravel-http")]
pub async fn masuk_http(repo:&impl use_cases::RepositoryAkun,account:i64,actor:i64,version:i64,
                        cap:crate::business::services::Kapabilitas,pairs:&[(String,String)])->Keputusan {
    use_cases::masuk_http(repo,account,actor,version,cap,pairs).await
}
