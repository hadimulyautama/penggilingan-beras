//! Parent lock serializes Native/Rust; receipt and domain mutation commit together.
use laravel::db::{self,sqlx::Row};
use serde_json::{Value,json};
use sha2::{Digest,Sha256};
use crate::business::services::qc_gabah_kering_write::{self as rules,Input,Error};
pub async fn execute(i:&Input,status:bool)->Result<Value,Error>{
 let c=rules::command(i)?;let sidik=format!("{:x}",Sha256::digest(i.permintaan.as_bytes()));
 // Validation precedes writes; status must still be able to recover an exact old result.
 let air=if !status&&c.aksi=="catat"{Some(rules::moisture(&c)?)}else{None};
 let changed=std::sync::atomic::AtomicBool::new(false);
 let result:laravel::Result<Result<Value,Error>>=db::transaction(async |_|{
  let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
  conn.query("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE").statement().await?;
  if !crate::persistence::dao::jeda_kondisi::auth(&i.auth).await?{return Ok(Err(Error::Forbidden))}
  if !i.auth.admin {
   let ws=conn.query("SELECT id FROM warehouses WHERE kode_fungsi='g1' AND aktif=true ORDER BY id LIMIT 1 FOR SHARE").select().await?;
   if i.auth.base_role!="operator"&&i.auth.base_role!="admin"&&i.auth.base_role!="superadmin" || !ws.first().is_some_and(|r|r.try_get::<i32,_>("id").ok().map(i64::from)==i.auth.warehouse){return Ok(Err(Error::Forbidden))}
  }
  let flag=conn.query("SELECT nilai FROM setelan_pabrik WHERE kunci='fitur_mutu' FOR SHARE").select().await?;
  if flag.first().is_some_and(|r|r.try_get::<String,_>("nilai").ok().as_deref()==Some("0")){return Ok(Err(Error::Bad("Pencatatan mutu sedang dimatikan di Pengaturan.".into())))}
  conn.query("SELECT pg_advisory_xact_lock(hashtextextended($1, 6170137))").bind(i.kunci.clone()).select().await?;
  let rows=conn.query("SELECT id,kondisi_gabah,dibatalkan_pada IS NOT NULL AS batal FROM purchase_batches WHERE kode_batch=$1 FOR UPDATE").bind(c.kode.clone()).select().await?;
  let Some(batch)=rows.first()else{return Ok(Err(Error::Bad("Truk gabah tidak ditemukan atau sudah dibatalkan.".into())))};
  let pid:i32=batch.try_get("id")?;
  // Readiness is not authority: only dry-paddy operations are accepted by this capability.
  if batch.try_get::<String,_>("kondisi_gabah")?!="kering"{return Ok(Err(Error::Forbidden))}
  let receipts=conn.query("SELECT purchase_batch_id,pelaku_id,aksi,sidik,hasil FROM qc_gabah_kiriman WHERE kunci=$1").bind(i.kunci.clone()).select().await?;
  if let Some(r)=receipts.first(){
   if r.try_get::<i32,_>("purchase_batch_id")?!=pid||i64::from(r.try_get::<i32,_>("pelaku_id")?)!=i.auth.actor||r.try_get::<String,_>("aksi")?!=c.aksi||r.try_get::<String,_>("sidik")?!=sidik{return Ok(Err(Error::Conflict("Kunci kiriman QC sudah digunakan untuk isi atau pelaku lain.".into())))}
   let out:Value=r.try_get("hasil")?;return Ok(Ok(if status{json!({"state":"saved","hasil":out})}else{out}))
  }
  if status{return Ok(Ok(json!({"state":"absent"})))}
  if batch.try_get::<bool,_>("batal")?{return Ok(Err(Error::Bad("Truk gabah tidak ditemukan atau sudah dibatalkan.".into())))}
  let headers=conn.query("SELECT id,ditutup_pada IS NOT NULL AS ditutup FROM purchase_batch_qc WHERE purchase_batch_id=$1 FOR UPDATE").bind(pid).select().await?;
  if headers.first().is_some_and(|r|r.try_get::<bool,_>("ditutup").unwrap_or(true)){return Ok(Err(Error::Bad("Proses QC truk ini sudah ditutup.".into())))}
  let qid=if let Some(q)=headers.first(){q.try_get::<i32,_>("id")?}else{
   if c.aksi=="tutup"{return Ok(Err(Error::Bad("Belum ada pencatatan QC untuk truk ini.".into())))}
   // A missing header is inserted only after all command validation succeeded.
   let r=conn.query("INSERT INTO purchase_batch_qc(purchase_batch_id,biji_hijau,densiti,input_by) VALUES($1,$2,$3,$4) RETURNING id").bind(pid).bind(c.biji.clone()).bind(c.densiti.clone()).bind(i.auth.actor).select().await?;r[0].try_get::<i32,_>("id")?
  };
  let counts=conn.query("SELECT count(*)::int AS jumlah FROM purchase_batch_qc_samples WHERE purchase_batch_qc_id=$1").bind(qid).select().await?;
  let n=counts[0].try_get::<i32,_>("jumlah")? as usize;let out;
  if c.aksi=="catat" {
   if n>=5{return Ok(Err(Error::Bad("QC truk ini sudah lengkap (5 dari 5 pencatatan).".into())))}
   let (a,b)=air.expect("validated catat");
   conn.query("INSERT INTO purchase_batch_qc_samples(purchase_batch_qc_id,nomor_sampel,kadar_air_1,kadar_air_2,biji_hijau,densiti,input_by) VALUES($1,$2,$3::text::numeric,$4::text::numeric,$5,$6,$7)").bind(qid).bind((n+1) as i32).bind(rules::native_decimal(a)).bind(rules::native_decimal(b)).bind(c.biji.clone()).bind(c.densiti.clone()).bind(i.auth.actor).statement().await?;
   // Native reads all stored rows AFTER insertion, without imposing ID/sample order.
   // Keep that sequence: floating-point half-cent rounding can depend on it.
   let samples=conn.query("SELECT kadar_air_1::float8 AS a,kadar_air_2::float8 AS b,lamur,jumlah_sak_lamur FROM purchase_batch_qc_samples WHERE purchase_batch_qc_id=$1").bind(qid).select().await?;
   if samples.len()!=n+1{return Err(laravel::Error::msg("QC sample count changed"))}
   let mut values=Vec::new();for s in &samples{values.push((s.try_get::<f64,_>("a")?,s.try_get::<f64,_>("b")?));}
   let rata=rules::mean(&values);
   conn.query("UPDATE purchase_batch_qc SET biji_hijau=$1,densiti=$2,input_by=$3,lamur=NULL,jumlah_sak_lamur=NULL,updated_at=now() WHERE id=$4 AND (biji_hijau IS DISTINCT FROM $1 OR densiti IS DISTINCT FROM $2 OR input_by IS DISTINCT FROM $3 OR lamur IS NOT NULL OR jumlah_sak_lamur IS NOT NULL)").bind(c.biji.clone()).bind(c.densiti.clone()).bind(i.auth.actor).bind(qid).statement().await?;
   conn.query("UPDATE purchase_batches SET kadar_air_awal_persen=$1::text::numeric,updated_at=now() WHERE id=$2 AND kadar_air_awal_persen IS DISTINCT FROM $1::text::numeric").bind(rules::native_decimal(rata)).bind(pid).statement().await?;
   out=json!({"aksi":"catat","kode":c.kode,"jumlah":n+1,"rata":rata.to_string()});
  } else {
   if n==0{return Ok(Err(Error::Bad("Catat QC minimal satu kali sebelum menutup proses.".into())))}
   if n>=5{return Ok(Err(Error::Bad("QC sudah lengkap (5 dari 5 pencatatan).".into())))}
   if c.alasan.is_empty(){return Ok(Err(Error::Bad("Tulis alasan menutup QC sebelum lima pemeriksaan.".into())))}
   if c.dasar!=format!("{qid}:{n}"){return Ok(Err(Error::Bad("Jumlah pemeriksaan berubah sejak diperiksa. Periksa ringkasan QC terbaru dan konfirmasi ulang.".into())))}
   conn.query("INSERT INTO activity_logs(table_name,record_id,action,aksi,field_name,changed_by,new_value,alasan_perubahan) VALUES('purchase_batch_qc',$1,'UPDATE','tutup_qc_gabah','ditutup_pada',$2,$3,$4)").bind(qid).bind(i.auth.actor).bind(format!("Ditutup lebih awal: {n}/5 pemeriksaan")).bind(c.alasan.clone()).statement().await?;
   conn.query("UPDATE purchase_batch_qc SET ditutup_pada=clock_timestamp(),ditutup_by=$1,updated_at=now() WHERE id=$2").bind(i.auth.actor).bind(qid).statement().await?;
   out=json!({"aksi":"tutup","kode":c.kode,"jumlah":n,"rata":null});
  }
  conn.query("INSERT INTO qc_gabah_kiriman(kunci,purchase_batch_id,pelaku_id,aksi,sidik,hasil) VALUES($1,$2,$3,$4,$5,$6)").bind(i.kunci.clone()).bind(pid).bind(i.auth.actor).bind(c.aksi.clone()).bind(sidik.clone()).bind(out.clone()).statement().await?;
  changed.store(true,std::sync::atomic::Ordering::Relaxed);Ok(Ok(out))
 }).await;
 if matches!(&result,Ok(Ok(_)))&&changed.load(std::sync::atomic::Ordering::Relaxed){crate::persistence::dao::jeda_kondisi::invalidate_committed_marker(crate::business::services::jeda_kondisi::Kind::Giling)}
 result.unwrap_or(Err(Error::Unavailable))
}
