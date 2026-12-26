//! Nama referensi operator saja. Tidak membaca saldo, tiket atau proses.
use crate::persistence::dao::ruang::pastikan_ruang;
use crate::presentation::middleware::bukti;
use laravel::{
    db::{self, col},
    prelude::*,
};
use serde::Serialize;

#[derive(db::FromRow)]
struct Nama {
    nama: String,
}
#[derive(db::FromRow)]
struct Lokasi {
    gudang: String,
    nama: String,
}
#[derive(Serialize)]
struct Acuan {
    pemasok: Vec<String>,
    pelanggan: Vec<String>,
    silo: Vec<String>,
    pengering: Vec<String>,
}
fn lokasi(rows: Vec<Lokasi>) -> Vec<String> {
    rows.into_iter()
        .map(|r| {
            // Sama dengan pemotongan label native, urutannya juga penting.
            let gudang = r
                .gudang
                .split(" - ")
                .next()
                .unwrap_or("")
                .split(" — ")
                .next()
                .unwrap_or("")
                // Python str.strip juga menganggap U+001C..U+001F sebagai
                // whitespace. Pertahankan label lama, termasuk data impor.
                .trim_matches(|c: char| c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c));
            format!("{gudang} · {}", r.nama)
        })
        .collect()
}
async fn baca() -> laravel::Result<Acuan> {
    db::transaction(async |_| {
        pastikan_ruang().await?;
        let pemasok: Vec<Nama> = db::table("suppliers")
            .select(["nama_supplier as nama"])
            .filter(col("deleted_at").is_null() & col("status").eq("aktif"))
            .order_by("nama_supplier")
            .get()
            .await?;
        let pelanggan: Vec<Nama> = db::table("pelanggan")
            .select(["nama_pelanggan as nama"])
            .filter(col("deleted_at").is_null() & col("status").eq("aktif"))
            .order_by("nama_pelanggan")
            .get()
            .await?;
        // Acuan lama menyertakan semua nama silo, termasuk arsip. Jangan
        // menyaring aktif/isi atau menambahkan aturan gudang ke kontrak ini.
        let silo: Vec<Lokasi> = db::table("silos")
            .join(
                "warehouses",
                col("silos.warehouse_id").eq(col("warehouses.id")),
            )
            .select([
                "warehouses.nama_gudang as gudang",
                "silos.nama_silo as nama",
            ])
            .order_by("warehouses.id")
            .order_by("silos.nama_silo")
            .get()
            .await?;
        let pengering: Vec<Lokasi> = db::table("dryers")
            .join(
                "warehouses",
                col("dryers.warehouse_id").eq(col("warehouses.id")),
            )
            .select(["warehouses.nama_gudang as gudang", "dryers.nama as nama"])
            .filter(col("dryers.status").ne("maintenance"))
            .order_by("warehouses.id")
            .order_by("dryers.nama")
            .get()
            .await?;
        Ok(Acuan {
            pemasok: pemasok.into_iter().map(|r| r.nama).collect(),
            pelanggan: pelanggan.into_iter().map(|r| r.nama).collect(),
            silo: lokasi(silo),
            pengering: lokasi(pengering),
        })
    })
    .await
}
fn gagal(status: StatusCode) -> Response {
    (
        status,
        [("cache-control", "no-store")],
        Json(serde_json::json!({"detail":"Acuan belum tersedia."})),
    )
        .into_response()
}
pub async fn index(request: Request) -> Response {
    if !bukti::izinkan(&request, "/api/acuan", "acuan:baca") {
        return gagal(StatusCode::FORBIDDEN);
    }
    match tokio::time::timeout(std::time::Duration::from_secs(3), baca()).await {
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
        let ro = db::query!("SELECT current_setting('transaction_read_only')").scalar::<String>().await?;
        if ro.as_deref() != Some("on") { return Err(laravel::Error::msg("Bukan transaksi baca-saja")); }
        Ok(())
    })).await {
        Ok(Ok(())) => (StatusCode::OK, [("cache-control", "no-store")], Json(serde_json::json!({"reader":"padiflow-laravel-rust-acuan","read_only":true,"pool_max":2,"contract":1}))).into_response(),
        _ => gagal(StatusCode::SERVICE_UNAVAILABLE),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn potong_label_sama_dengan_native() {
        let out = lokasi(vec![Lokasi {
            gudang: "\u{1f} Gudang 2 — Penyosohan - timur ".into(),
            nama: "Silo A".into(),
        }]);
        assert_eq!(out, vec!["Gudang 2 · Silo A"]);
    }
}
