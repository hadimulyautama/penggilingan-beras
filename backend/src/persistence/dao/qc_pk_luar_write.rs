//! Receipt, QC log, audit and compatibility snapshot share one PostgreSQL transaction.
use laravel::db::{self,sqlx::Row};
use serde_json::{Value,json};
use sha2::{Digest,Sha256};
use crate::business::services::qc_pk_luar_write::{self as rules,Input,Error};
pub async fn execute(i:&Input,status:bool)->Result<Value,Error>{
 let c=rules::command(i)?;let sidik=format!("{:x}",Sha256::digest(i.permintaan.as_bytes()));
 let changed=std::sync::atomic::AtomicBool::new(false);
 let result:laravel::Result<Result<Value,Error>>=db::transaction(async |_|{
  let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
  conn.query("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE").statement().await?;
  if !crate::persistence::dao::jeda_kondisi::auth(&i.auth).await?{return Ok(Err(Error::Forbidden))}
  conn.query("SELECT pg_advisory_xact_lock(hashtextextended($1,6170138))").bind(i.kunci.clone()).select().await?;
  let receipts=conn.query("SELECT pelaku_id,sidik,hasil FROM qc_pk_luar_kiriman WHERE kunci=$1").bind(i.kunci.clone()).select().await?;
  if let Some(r)=receipts.first(){
   let out:Value=r.try_get("hasil")?;
   if i64::from(r.try_get::<i32,_>("pelaku_id")?)!=i.auth.actor||r.try_get::<String,_>("sidik")?!=sidik||out["kode"].as_str()!=Some(c.kode.as_str()){return Ok(Err(Error::Conflict("Kunci kiriman QC sudah digunakan untuk isi atau pelaku lain.".into())))}
   return Ok(Ok(if status{json!({"state":"saved","hasil":out})}else{out}))
  }
  if status{return Ok(Ok(json!({"state":"absent"})))}
  let flag=conn.query("SELECT nilai FROM setelan_pabrik WHERE kunci='fitur_mutu' FOR SHARE").select().await?;
  if flag.first().is_some_and(|r|r.try_get::<String,_>("nilai").ok().as_deref()==Some("0")){return Ok(Err(Error::Bad("Pencatatan mutu sedang dimatikan di Pengaturan.".into())))}
  let rows=conn.query("SELECT id FROM pk_purchase_batches WHERE kode_batch=$1 AND dibatalkan_pada IS NULL FOR UPDATE").bind(c.kode.clone()).select().await?;
  let Some(batch)=rows.first()else{return Ok(Err(Error::Bad(format!("PK luar {} tidak ditemukan.",c.kode))))};let pid:i32=batch.try_get("id")?;
  let a=rules::decimal(&c.angka[0]);let b=rules::decimal(&c.angka[1]);let s=rules::decimal(&c.angka[2]);
  let logs=conn.query("INSERT INTO pk_purchase_qc_logs(pk_purchase_batch_id,kadar_air,broken_persen,susut_persen,butir_kuning,gabah,merang,catatan_lab,waktu,input_by,asal_lama) VALUES($1,$2::text::numeric,$3::text::numeric,$4::text::numeric,$5,$6,$7,$8,clock_timestamp(),$9,false) RETURNING id").bind(pid).bind(a).bind(b).bind(s).bind(c.kualitatif[0].clone()).bind(c.kualitatif[1].clone()).bind(c.kualitatif[2].clone()).bind(c.catatan.clone()).bind(i.auth.actor).select().await?;
  let qid:i32=logs[0].try_get("id")?;
  let avg=conn.query("SELECT avg(kadar_air)::text AS a,avg(broken_persen)::text AS b,avg(susut_persen)::text AS s,count(*)::int AS n,avg(CASE butir_kuning WHEN 'bersih' THEN 0 WHEN 'sedikit' THEN 1 WHEN 'sedang' THEN 2 WHEN 'banyak' THEN 3 WHEN 'parah' THEN 4 END)::text AS q1,avg(CASE gabah WHEN 'bersih' THEN 0 WHEN 'sedikit' THEN 1 WHEN 'sedang' THEN 2 WHEN 'banyak' THEN 3 WHEN 'parah' THEN 4 END)::text AS q2,avg(CASE merang WHEN 'bersih' THEN 0 WHEN 'sedikit' THEN 1 WHEN 'sedang' THEN 2 WHEN 'banyak' THEN 3 WHEN 'parah' THEN 4 END)::text AS q3,(array_agg(catatan_lab ORDER BY waktu DESC,id DESC) FILTER(WHERE catatan_lab IS NOT NULL AND catatan_lab!=''))[1] AS note FROM pk_purchase_qc_logs WHERE pk_purchase_batch_id=$1").bind(pid).select().await?;
  let r=&avg[0];let to_decimal=|key:&str|->laravel::Result<Option<String>>{let v:Option<String>=r.try_get(key)?;v.map(|s|s.parse::<f64>().map(crate::business::services::qc_gabah_kering_write::native_decimal).map_err(|_|laravel::Error::msg("Invalid stored QC average"))).transpose()};
  let a=to_decimal("a")?;let b=to_decimal("b")?;let s=to_decimal("s")?;
  let q1=rules::category(r.try_get("q1")?);let q2=rules::category(r.try_get("q2")?);let q3=rules::category(r.try_get("q3")?);let note:Option<String>=r.try_get("note")?;
  let existing=conn.query("SELECT id FROM pk_purchase_verifications WHERE pk_purchase_batch_id=$1 FOR UPDATE").bind(pid).select().await?;
  if existing.is_empty(){
   conn.query("INSERT INTO pk_purchase_verifications(pk_purchase_batch_id,kadar_air,broken_persen,penyusutan_persen,butir_kuning,gabah,merang,catatan_lab,keputusan,status_verifikasi) VALUES($1,$2::text::numeric,$3::text::numeric,$4::text::numeric,$5,$6,$7,$8,'terima','terverifikasi')").bind(pid).bind(a).bind(b).bind(s).bind(q1).bind(q2).bind(q3).bind(note).statement().await?;
  }else{
   // Native compares assigned floats to old Decimal values before Numeric(5,2) storage.
   conn.query("UPDATE pk_purchase_verifications SET kadar_air=$2::text::numeric,broken_persen=$3::text::numeric,penyusutan_persen=$4::text::numeric,butir_kuning=$5,gabah=$6,merang=$7,catatan_lab=$8,keputusan='terima',updated_at=now() WHERE pk_purchase_batch_id=$1 AND (kadar_air IS DISTINCT FROM $2::text::numeric OR broken_persen IS DISTINCT FROM $3::text::numeric OR penyusutan_persen IS DISTINCT FROM $4::text::numeric OR butir_kuning IS DISTINCT FROM $5 OR gabah IS DISTINCT FROM $6 OR merang IS DISTINCT FROM $7 OR catatan_lab IS DISTINCT FROM $8 OR keputusan IS DISTINCT FROM 'terima')").bind(pid).bind(a).bind(b).bind(s).bind(q1).bind(q2).bind(q3).bind(note).statement().await?;
  }
  let value=|n:usize|c.angka[n].as_deref().unwrap_or("None");
  let audit=format!("ka={} broken={} susut={} bk={} gabah={} merang={}",value(0),value(1),value(2),c.kualitatif[0],c.kualitatif[1],c.kualitatif[2]);
  conn.query("INSERT INTO activity_logs(table_name,record_id,action,field_name,changed_by,new_value,gudang) VALUES('pk_purchase_qc_logs',$1,'INSERT','qc',$2,$3,'g2')").bind(qid).bind(i.auth.actor).bind(audit).statement().await?;
  let n:i32=r.try_get("n")?;let out=json!({"kode":c.kode,"jumlah":n,"angka":c.angka,"kualitatif":c.kualitatif});
  conn.query("INSERT INTO qc_pk_luar_kiriman(kunci,pk_purchase_batch_id,pelaku_id,sidik,hasil) VALUES($1,$2,$3,$4,$5)").bind(i.kunci.clone()).bind(pid).bind(i.auth.actor).bind(sidik.clone()).bind(out.clone()).statement().await?;
  changed.store(true,std::sync::atomic::Ordering::Relaxed);Ok(Ok(out))
 }).await;
 if matches!(&result,Ok(Ok(_)))&&changed.load(std::sync::atomic::Ordering::Relaxed){crate::persistence::dao::jeda_kondisi::invalidate_committed_marker(crate::business::services::jeda_kondisi::Kind::Penyosohan)}
 result.unwrap_or(Err(Error::Unavailable))
}
