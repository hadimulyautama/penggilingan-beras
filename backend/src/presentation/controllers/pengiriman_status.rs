use crate::business::use_cases::pengiriman_status as use_cases;
use crate::persistence::repositories::pengiriman_status::StatusPengiriman;
use laravel::prelude::*;
fn gagal(status: StatusCode, code: &str) -> Response {
    (
        status,
        [("cache-control", "private, no-store")],
        Json(serde_json::json!({"code":code,"message":"Status pengiriman belum dapat dibaca."})),
    )
        .into_response()
}
pub async fn status(request: Request) -> Response {
    let Some(id) = request
        .header("x-status-tiket")
        .and_then(|s| s.parse::<i32>().ok())
        .filter(|v| *v > 0)
    else {
        return gagal(StatusCode::FORBIDDEN, "FORBIDDEN");
    };
    let path = format!("/internal/pengiriman/v1/tiket/{id}/status");
    if !crate::presentation::middleware::bukti::izinkan(&request, &path, "pengiriman-status:baca") {
        return gagal(StatusCode::FORBIDDEN, "FORBIDDEN");
    }
    match tokio::time::timeout(
        std::time::Duration::from_secs(3),
        use_cases::baca(&StatusPengiriman, id),
    )
    .await
    {
        Ok(Ok(data)) => (
            StatusCode::OK,
            [("cache-control", "private, no-store")],
            Json(data),
        )
            .into_response(),
        _ => gagal(StatusCode::SERVICE_UNAVAILABLE, "READ_UNAVAILABLE"),
    }
}
