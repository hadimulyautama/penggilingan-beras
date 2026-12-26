//! Existing process lock/unique key + sample + audit, shared with Native semantics.
use laravel::db::{self,sqlx::Row};
use serde_json::{Value,json};
use crate::business::services::qc_sosoh_sampel::{self as rules,Input,Error};
pub async fn execute(i:&Input,status_only:bool)->Result<Value,Error>{
 rules::basic(i)?;let changed=std::sync::atomic::AtomicBool::new(false);
 let result:laravel::Result<Result<Value,Error>>=db::transaction(async |_|{
  let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
  conn.query("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE").statement().await?;
  if !crate::persistence::dao::jeda_kondisi::auth(&i.auth).await?{return Ok(Err(Error::Forbidden))}
  let flags=conn.query("SELECT nilai FROM setelan_pabrik WHERE kunci='fitur_mutu' FOR SHARE").select().await?;
  if flags.first().is_some_and(|r|r.try_get::<String,_>("nilai").ok().as_deref()==Some("0")){return Ok(Err(Error::Bad("Pencatatan mutu sedang dimatikan di Pengaturan.".into())))}
  conn.query("SELECT pg_advisory_xact_lock_shared(861274003)").select().await?;
  let first=conn.query("SELECT id,status FROM polishing_process WHERE kode_proses=$1").bind(i.kode.clone()).select().await?;
  let Some(first)=first.first()else{return Ok(Err(Error::Bad("Pilih jenis beras yang diambil sampelnya.".into())))};let pid:i32=first.try_get("id")?;let initial:String=first.try_get("status")?;
  let master=conn.query("SELECT kode,nama,aktif FROM rice_quality_standards WHERE kode=$1").bind(i.jenis.clone()).select().await?;
  let label=if let Some(m)=master.first(){m.try_get::<String,_>("nama")?}else{match i.jenis.as_str(){"beras_b"=>"Beras B".into(),_=>i.jenis.clone()}};
  if !status_only{
   let active=master.first().is_some_and(|r|r.try_get::<bool,_>("aktif").unwrap_or(false));
   let used=conn.query("SELECT EXISTS(SELECT 1 FROM polishing_output_logs WHERE polishing_process_id=$1 AND jenis=$2) OR EXISTS(SELECT 1 FROM sampel_qc_sosoh WHERE polishing_process_id=$1 AND jenis=$2 AND dibatalkan_pada IS NULL) AS used").bind(pid).bind(i.jenis.clone()).select().await?;
   if i.jenis!="beras_b"&&!active&&!(initial=="proses"&&!master.is_empty()&&used[0].try_get::<bool,_>("used")?){return Ok(Err(Error::Bad("Pilih jenis beras yang diambil sampelnya.".into())))}
  }
  let sql=if status_only{"SELECT status FROM polishing_process WHERE id=$1 FOR SHARE"}else{"SELECT status FROM polishing_process WHERE id=$1 FOR UPDATE"};
  let locked=conn.query(sql).bind(pid).select().await?;
  if locked.is_empty(){return Ok(Err(Error::Bad("Proses sosoh tidak ditemukan.".into())))}
  let previous=conn.query("SELECT id,jenis,waktu_sampel::text FROM sampel_qc_sosoh WHERE polishing_process_id=$1 AND kunci_kiriman=$2").bind(pid).bind(i.kunci.clone()).select().await?;
  if let Some(q)=previous.first(){
   if q.try_get::<String,_>("jenis")?!=i.jenis{return Ok(Err(Error::Bad("Kiriman ini sudah digunakan untuk sampel jenis lain.".into())))}
   let out=json!({"sampel_id":q.try_get::<i32,_>("id")?,"jenis":i.jenis,"waktu_sampel":q.try_get::<String,_>("waktu_sampel")?,"label":label,"baru":false});
   return Ok(Ok(if status_only{json!({"state":"saved","hasil":out})}else{out}))
  }
  if status_only{return Ok(Ok(json!({"state":"absent"})))}
  if locked[0].try_get::<String,_>("status")?!="proses"{return Ok(Err(Error::Bad("Proses sosoh sudah ditutup. Hasil sampel yang sudah ada tetap dapat dilengkapi.".into())))}
  let clock=conn.query("SELECT clock_timestamp()::text AS recorded").select().await?;let recorded:String=clock[0].try_get("recorded")?;
  let facts=conn.query("SELECT $1::text::timestamptz>$2::text::timestamptz AS future,$1::text::timestamptz<waktu_mulai AS before_start,(waktu_selesai IS NOT NULL AND $1::text::timestamptz>waktu_selesai) AS after_finish FROM polishing_process WHERE id=$3").bind(i.waktu.clone()).bind(recorded.clone()).bind(pid).select().await?;
  if facts[0].try_get::<bool,_>("future")?{return Ok(Err(Error::Bad("Waktu pengambilan sampel tidak boleh di masa depan.".into())))}
  if facts[0].try_get::<bool,_>("before_start")?||facts[0].try_get::<bool,_>("after_finish")?{return Ok(Err(Error::Bad("Waktu sampel harus berada dalam waktu proses sosoh.".into())))}
  let rows=conn.query("INSERT INTO sampel_qc_sosoh(polishing_process_id,jenis,kunci_kiriman,waktu_sampel,dicatat_pada,pengambil_id) VALUES($1,$2,$3,$4::text::timestamptz,$5::text::timestamptz,$6) RETURNING id").bind(pid).bind(i.jenis.clone()).bind(i.kunci.clone()).bind(i.waktu.clone()).bind(recorded).bind(i.auth.actor).select().await?;let id:i32=rows[0].try_get("id")?;
  conn.query("INSERT INTO activity_logs(table_name,record_id,action,changed_by,gudang,new_value) VALUES('sampel_qc_sosoh',$1,'INSERT',$2,'g2',$3)").bind(id).bind(i.auth.actor).bind(format!("Sampel #{} · {} · {} · {}",id,i.kode,label,i.waktu)).statement().await?;
  changed.store(true,std::sync::atomic::Ordering::Relaxed);Ok(Ok(json!({"sampel_id":id,"jenis":i.jenis,"waktu_sampel":i.waktu,"label":label,"baru":true})))
 }).await;
 if matches!(&result,Ok(Ok(_)))&&changed.load(std::sync::atomic::Ordering::Relaxed){crate::persistence::dao::jeda_kondisi::invalidate_committed_marker(crate::business::services::jeda_kondisi::Kind::Penyosohan)}
 result.unwrap_or(Err(Error::Unavailable))
}
