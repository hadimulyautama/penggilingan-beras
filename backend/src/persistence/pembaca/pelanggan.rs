use crate::config::identitas;
use crate::persistence::dao::ruang::pastikan_ruang;
use crate::presentation::middleware::bukti::{instansi, izinkan};
use laravel::{
    db::{self, col},
    prelude::*,
};
use serde::Serialize;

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
fn gagal(status: StatusCode) -> Response {
    (
        status,
        [("cache-control", "no-store")],
        Json(serde_json::json!({"detail":"Pembaca pelanggan belum tersedia."})),
    )
        .into_response()
}
pub async fn index(request: Request) -> Response {
    if !izinkan(&request, "/api/actions/pelanggan-kledo", "pelanggan-kledo:baca") {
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
    let cfg = identitas::ambil();
    if !instansi(&request) {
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
