//! One sample row lock, three cancellation fields, one audit; no deletion/result/stock write.
use laravel::db::{self,sqlx::Row};
use serde_json::{Value,json};
use crate::business::services::qc_sosoh_batal::{self as rules,Input,Error};
pub async fn execute(i:&Input,status:bool)->Result<Value,Error>{
 let reason=rules::reason(i)?;let changed=std::sync::atomic::AtomicBool::new(false);
 let result:laravel::Result<Result<Value,Error>>=db::transaction(async |_|{
  let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
  conn.query("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE").statement().await?;
  if !crate::persistence::dao::jeda_kondisi::auth(&i.auth).await?{return Ok(Err(Error::Forbidden))}
  let flags=conn.query("SELECT nilai FROM setelan_pabrik WHERE kunci='fitur_mutu' FOR SHARE").select().await?;
  if flags.first().is_some_and(|r|r.try_get::<String,_>("nilai").ok().as_deref()==Some("0")){return Ok(Err(Error::Bad("Pencatatan mutu sedang dimatikan di Pengaturan.".into())))}
  let sql=if status{"SELECT dibatalkan_pada IS NOT NULL AS cancelled,dibatalkan_oleh_id,alasan_batal FROM sampel_qc_sosoh WHERE id=$1 FOR SHARE"}else{"SELECT dibatalkan_pada IS NOT NULL AS cancelled,dibatalkan_oleh_id,alasan_batal FROM sampel_qc_sosoh WHERE id=$1 FOR UPDATE"};
  let rows=conn.query(sql).bind(i.sampel_id).select().await?;let Some(q)=rows.first()else{return Ok(Err(Error::Bad("Sampel tidak ditemukan atau sudah dibatalkan.".into())))};
  let cancelled=q.try_get::<bool,_>("cancelled")?;let out=json!({"sampel_id":i.sampel_id});
  if status{
   if !cancelled{return Ok(Ok(json!({"state":"absent"})))}
   if q.try_get::<Option<i32>,_>("dibatalkan_oleh_id")?.map(i64::from)!=Some(i.auth.actor)||q.try_get::<Option<String>,_>("alasan_batal")?.as_deref()!=Some(&reason){return Ok(Err(Error::Conflict("Sampel sudah dibatalkan dengan pencatat atau alasan berbeda. Periksa riwayat QC.".into())))}
   return Ok(Ok(json!({"state":"saved","hasil":out})))
  }
  if cancelled{return Ok(Err(Error::Bad("Sampel tidak ditemukan atau sudah dibatalkan.".into())))}
  conn.query("UPDATE sampel_qc_sosoh SET dibatalkan_pada=clock_timestamp(),dibatalkan_oleh_id=$1,alasan_batal=$2 WHERE id=$3").bind(i.auth.actor).bind(reason.clone()).bind(i.sampel_id).statement().await?;
  conn.query("INSERT INTO activity_logs(table_name,record_id,action,changed_by,gudang,field_name,alasan_perubahan,new_value) VALUES('sampel_qc_sosoh',$1,'UPDATE',$2,'g2','dibatalkan_pada',$3,$4)").bind(i.sampel_id).bind(i.auth.actor).bind(reason).bind(format!("Sampel #{} dibatalkan; data awal dan hasil lab tetap tersimpan.",i.sampel_id)).statement().await?;
  changed.store(true,std::sync::atomic::Ordering::Relaxed);Ok(Ok(out))
 }).await;
 if matches!(&result,Ok(Ok(_)))&&changed.load(std::sync::atomic::Ordering::Relaxed){crate::persistence::dao::jeda_kondisi::invalidate_committed_marker(crate::business::services::jeda_kondisi::Kind::Penyosohan)}
 result.unwrap_or(Err(Error::Unavailable))
}
