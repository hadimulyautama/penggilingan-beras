//! Pembacaan master lini saja. Izin jenis dan gudang tetap di backend native.
use crate::persistence::dao::ruang::pastikan_ruang;
use crate::presentation::middleware::bukti;
use laravel::{
    db::{self, col},
    prelude::*,
};
use serde::Serialize;

#[derive(db::FromRow, Serialize)]
struct Lini {
    value: i32,
    label: String,
    warehouse_id: i32,
}
async fn baca(jenis: &str) -> laravel::Result<Vec<Lini>> {
    db::transaction(async |_| {
        pastikan_ruang().await?;
        db::table("lini_produksi")
            .join(
                "jenis_proses_produksi",
                col("lini_produksi.jenis_proses_id").eq(col("jenis_proses_produksi.id")),
            )
            .join(
                "warehouses",
                col("lini_produksi.warehouse_id").eq(col("warehouses.id")),
            )
            .select([
                "lini_produksi.id as value",
                "lini_produksi.nama as label",
                "lini_produksi.warehouse_id",
            ])
            .filter(
                col("jenis_proses_produksi.kode").eq(jenis)
                    & col("jenis_proses_produksi.aktif").eq(true)
                    & col("lini_produksi.aktif").eq(true)
                    & col("warehouses.aktif").eq(true),
            )
            .order_by("lini_produksi.id")
            .get()
            .await
    })
    .await
}
fn gagal(status: StatusCode) -> Response {
    (
        status,
        [("cache-control", "no-store")],
        Json(serde_json::json!({"detail":"Pilihan lini belum tersedia."})),
    )
        .into_response()
}
pub async fn index(request: Request) -> Response {
    let jenis = request.header("x-reader-jenis").unwrap_or("");
    if !matches!(jenis, "pengeringan" | "penggilingan" | "penyosohan")
        || !bukti::izinkan(
            &request,
            &format!("/api/actions/lini-produksi?jenis={jenis}"),
            "lini-produksi:baca",
        )
    {
        return gagal(StatusCode::FORBIDDEN);
    }
    match tokio::time::timeout(std::time::Duration::from_secs(3), baca(jenis)).await {
        Ok(Ok(data)) => {
            (StatusCode::OK, [("cache-control", "no-store")], Json(data)).into_response()
        }
        _ => gagal(StatusCode::SERVICE_UNAVAILABLE),
    }
}
pub async fn readiness(request: Request) -> Response {
    if !bukti::instansi(&request) {
        return gagal(StatusCode::FORBIDDEN);
    }
    match tokio::time::timeout(std::time::Duration::from_secs(3), db::transaction(async |_| {
        pastikan_ruang().await?;
        let ro=db::query!("SELECT current_setting('transaction_read_only')").scalar::<String>().await?;
        if ro.as_deref()!=Some("on") { return Err(laravel::Error::msg("Bukan transaksi baca-saja")); }
        Ok(())
    })).await {
        Ok(Ok(())) => (StatusCode::OK, [("cache-control", "no-store")], Json(serde_json::json!({"reader":"padiflow-laravel-rust-lini","read_only":true,"pool_max":2,"contract":1}))).into_response(),
        _ => gagal(StatusCode::SERVICE_UNAVAILABLE),
    }
}
