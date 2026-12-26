//! Hanya validasi identitas/ruang pada snapshot baca-saja. Tidak membaca histori.
use laravel::db::{self, sqlx::Row};

pub async fn akun_sah(account: i64, actor: i64, version: i64) -> laravel::Result<bool> {
    db::transaction(async |_| {
        let conn = db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
        conn.query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY").statement().await?;
        akun_sah_dalam_snapshot(account,actor,version).await
    }).await
}

/// Caller must already own a read-only repeatable-read transaction.
pub async fn akun_sah_dalam_snapshot(account:i64,actor:i64,version:i64)->laravel::Result<bool>{
    let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
        crate::persistence::dao::ruang::pastikan_ruang().await?;
        let rows = conn.query("SELECT a.user_id,a.token_version,a.status AS account_status,u.status AS user_status FROM produksi_akun a JOIN users u ON u.id=a.user_id WHERE a.id=$1")
            .bind(account).select().await?;
        if rows.len()!=1 { return Ok(false); }
        let r=&rows[0];
        Ok(i64::from(r.try_get::<i32,_>("user_id")?)==actor
            && i64::from(r.try_get::<i32,_>("token_version")?)==version
            && r.try_get::<String,_>("account_status")?=="aktif"
            && r.try_get::<String,_>("user_status")?.to_lowercase()=="aktif")
}
