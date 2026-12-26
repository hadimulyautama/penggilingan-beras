//! Hanya tabel milik PadiFlow; tidak membaca tabel tiket TeraFlow.
use crate::business::services::pengiriman_status::{Baris, Cuplikan};
use laravel::db::{self, sqlx::Row};
pub async fn baca(id: i32) -> laravel::Result<Cuplikan> {
    db::transaction(async |_| {
        let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
        conn.query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY").statement().await?;
        crate::persistence::dao::ruang::pastikan_ruang().await?;
        let meta=conn.query("SELECT to_regclass('outgoing_records') IS NOT NULL AS ada, to_regclass('kiriman_keluar') IS NOT NULL AS gabung").select().await?;
        if !meta[0].try_get::<bool,_>("ada")?{return Ok(Cuplikan{tersedia:false,baris:vec![]});}
        let rows=if meta[0].try_get::<bool,_>("gabung")? {
            conn.query("SELECT o.id,o.kode,o.status,o.kiriman_id FROM outgoing_records o LEFT JOIN kiriman_keluar k ON k.id=o.kiriman_id WHERE COALESCE(k.timbangan_transaksi_id,o.timbangan_transaksi_id)=$1 ORDER BY o.id LIMIT 1001").bind(id).select().await?
        }else{
            conn.query("SELECT id,kode,status,NULL::integer AS kiriman_id FROM outgoing_records WHERE timbangan_transaksi_id=$1 ORDER BY id LIMIT 1001").bind(id).select().await?
        };
        let baris=rows.into_iter().map(|r|Ok(Baris{id:r.try_get("id")?,kode:r.try_get("kode")?,status:r.try_get("status")?,kiriman_id:r.try_get("kiriman_id")?})).collect::<laravel::Result<Vec<_>>>()?;
        Ok(Cuplikan{tersedia:true,baris})
    }).await
}
