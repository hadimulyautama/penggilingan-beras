//! Adapter respons Laravel for Rust 0.2.0; registrasi server/auth belum diubah.
//! Caller harus menyediakan repository request-scoped dari auth kanonis.
//! Feature ini memerlukan gerbang compile HTTP terpisah sebelum integrasi.
use laravel::prelude::*;
use crate::business::{services::Keputusan, use_cases::RepositoryIzin};

pub fn masuk(repo: &impl RepositoryIzin, pairs: &[(String, String)]) -> Response {
    match super::controllers::masuk(repo, pairs) {
        Keputusan::Alihkan(location) => (StatusCode::SEE_OTHER, [("location", location)]).into_response(),
        Keputusan::Tolak { status, detail } => (
            StatusCode::from_u16(status).expect("status tetap"),
            Json(serde_json::json!({"detail":detail})),
        ).into_response(),
    }
}
