//! One locked Sosoh pause end + event + audit in the existing PostgreSQL transaction.
use laravel::db::{self,sqlx::Row};
use serde_json::{json,Value};
use crate::business::services::jeda_kondisi::{self as business,Input,Output,Error,Kind};
use crate::business::services::jeda_lanjutkan_sosoh as resume;
use crate::persistence::dao::jeda_kondisi::{auth,receipt,scope,unavailable,optional_text,iso_pg,invalidate_committed_marker};
pub async fn status(i:&Input)->Result<Value,Error>{
 let kind=Kind::Penyosohan;resume::basic(i)?;
 let fingerprint=resume::fingerprint(i);
 let result:laravel::Result<Result<Value,Error>>=db::transaction(async |_|{
  if !auth(&i.auth).await?{return Ok(Err(Error::Forbidden))}
  if scope(kind,&i.auth,&i.kode,false).await?.is_none(){return Ok(Err(Error::Forbidden))}
  match receipt(&i.kunci,&i.auth,Some(&fingerprint)).await?{
   None=>Ok(Ok(json!({"state":"absent"}))),
   Some(Ok(value)) if value.get("jenis").and_then(Value::as_str)==Some(kind.wire())&&value.get("kode").and_then(Value::as_str)==Some(&i.kode)=>Ok(Ok(json!({"state":"saved","hasil":value}))),
   Some(Ok(_))=>Ok(Err(Error::Conflict("Kiriman ini sudah dipakai atau dibatalkan. Buka formulir baru.".into()))),
   Some(Err(e))=>Ok(Err(e)),
  }
 }).await;
 result.unwrap_or(Err(Error::Unavailable))
}
pub async fn simpan(i:&Input)->Result<Value,Error>{
 let kind=Kind::Penyosohan;resume::basic(i)?;
 let fingerprint=resume::fingerprint(i);
 let changed=std::sync::atomic::AtomicBool::new(false);
 let result:laravel::Result<Result<Value,Error>>=db::transaction(async |_|{
  let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
  conn.query("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE").statement().await?;
  if !auth(&i.auth).await?{return Ok(Err(Error::Forbidden))}
  if let Some(old)=receipt(&i.kunci,&i.auth,Some(&fingerprint)).await?{return Ok(old)}
  let Some((pid,status))=scope(kind,&i.auth,&i.kode,false).await?else{return Ok(Err(Error::Forbidden))};
  if status!="proses"{return Ok(Err(Error::Conflict(kind.closed(&i.kode))))}
  let Some((_,status))=scope(kind,&i.auth,&i.kode,true).await?else{return Ok(Err(Error::Forbidden))};
  if status!="proses"{return Ok(Err(Error::Conflict("Proses sudah selesai. Periksa catatan terbaru.".into())))}
  if let Some(old)=receipt(&i.kunci,&i.auth,Some(&fingerprint)).await?{return Ok(old)}
  conn.query("SELECT set_config('TimeZone',$1,true)").bind(i.zone.clone()).select().await?;
  let process=conn.query("SELECT status,EXTRACT(EPOCH FROM waktu_mulai)::float8 AS start FROM polishing_process WHERE id=$1").bind(pid).select().await?;
  let start:Option<f64>=process[0].try_get("start")?;
  let rows=conn.query("SELECT id,EXTRACT(EPOCH FROM mulai)::float8 AS start,EXTRACT(EPOCH FROM selesai)::float8 AS end,sebab,EXTRACT(EPOCH FROM dibatalkan_pada)::float8 AS cancelled FROM jeda_proses WHERE polishing_process_id=$1 ORDER BY id").bind(pid).select().await?;
  let mut basis_rows=Vec::new();let mut live_count=0usize;let mut active=None;
  for r in &rows{
   let id:i32=r.try_get("id")?;let begin:Option<f64>=r.try_get("start")?;let end:Option<f64>=r.try_get("end")?;let cancelled:Option<f64>=r.try_get("cancelled")?;let cause:String=r.try_get("sebab")?;
   basis_rows.push(json!([id,begin,end,cause,cancelled]));
   if cancelled.is_none(){live_count+=1;if end.is_none(){if active.is_some(){return Ok(Err(Error::Conflict("Keadaan jeda berubah sejak diperiksa. Periksa ulang sebelum menyimpan.".into())))}active=Some((id,cause));}}
  }
  let events=conn.query("SELECT e.id,EXTRACT(EPOCH FROM e.dibatalkan_pada)::float8 AS cancelled FROM jeda_catatan e JOIN jeda_proses j ON j.id=e.jeda_id WHERE j.polishing_process_id=$1 ORDER BY e.id").bind(pid).select().await?;
  let mut basis_events=Vec::new();
  for e in events{basis_events.push(json!([e.try_get::<i32,_>("id")?,e.try_get::<Option<f64>,_>("cancelled")?]));}
  let basis=business::hash(&json!([kind.wire(),i.kode,status,start,basis_rows,basis_events]));
  let clock=conn.query("SELECT clock_timestamp()::text AS recorded").select().await?;
  let recorded:String=clock[0].try_get("recorded")?;
  let time=i.waktu.clone().unwrap_or_else(||recorded.clone());
  let aid=active.as_ref().map(|x|x.0);
  let facts_rows=conn.query("SELECT EXTRACT(EPOCH FROM($1::text::timestamptz-j.mulai))::float8 AS elapsed,($1::text::timestamptz>$2::text::timestamptz) AS future,(m.waktu_mulai IS NULL OR $1::text::timestamptz<m.waktu_mulai) AS before_start,(m.waktu_selesai IS NOT NULL AND $1::text::timestamptz>m.waktu_selesai) AS after_finish,COALESCE($1::text::timestamptz<GREATEST(j.mulai,(SELECT max(e.waktu_kejadian) FROM jeda_catatan e WHERE e.jeda_id=j.id AND e.dibatalkan_pada IS NULL)),false) AS before_last FROM polishing_process m LEFT JOIN jeda_proses j ON j.id=$3 WHERE m.id=$4").bind(time.clone()).bind(recorded.clone()).bind(aid).bind(pid).select().await?;
  let f=&facts_rows[0];
  let facts=resume::Facts{future:f.try_get("future")?,before_start:f.try_get("before_start")?,after_finish:f.try_get("after_finish")?,before_last:f.try_get("before_last")?,active:active.is_some(),current_cause:active.as_ref().map(|x|x.1.clone()).unwrap_or_default(),basis};
  let cause=match resume::decide(i,&facts){Ok(v)=>v,Err(e)=>return Ok(Err(e))};
  let jid=active.ok_or_else(unavailable)?.0;
  conn.query("INSERT INTO jeda_catatan(jeda_id,aksi,waktu_kejadian,dicatat_pada,dicatat_oleh,sebab,asal_lama) SELECT j.id,'hentikan',j.mulai,j.created_at,j.dicatat_oleh,j.sebab,true FROM jeda_proses j WHERE j.id=$1 AND NOT EXISTS(SELECT 1 FROM jeda_catatan e WHERE e.jeda_id=j.id AND e.dibatalkan_pada IS NULL)").bind(jid).statement().await?;
  conn.query("UPDATE jeda_proses SET selesai=$1::text::timestamptz WHERE id=$2").bind(time.clone()).bind(jid).statement().await?;
  let output=Output{jenis:kind.wire().into(),kode:i.kode.clone(),sebab:cause.clone(),kali:live_count,tertahan_detik:Some(f.try_get("elapsed")?)};
  let output_text=serde_json::to_string(&output).map_err(|_|unavailable())?;
  let written=conn.query("INSERT INTO jeda_catatan(jeda_id,aksi,waktu_kejadian,dicatat_pada,dicatat_oleh,sebab,catatan,alasan_terlambat,kunci_kiriman,sidik_payload,hasil,asal_lama) VALUES($1,'lanjutkan',$2::text::timestamptz,$3::text::timestamptz,$4,$5,$6,$7,$8,$9,$10::text::json,false) RETURNING id,to_char(waktu_kejadian,'YYYY-MM-DD\"T\"HH24:MI:SS.USOF') AS event_iso").bind(jid).bind(time).bind(recorded).bind(i.auth.actor).bind(cause.clone()).bind(optional_text(&i.catatan)).bind(optional_text(business::trim(&i.alasan))).bind(i.kunci.clone()).bind(fingerprint.clone()).bind(output_text).select().await?;
  let eid:i32=written[0].try_get("id")?;let stamp=iso_pg(&written[0].try_get::<String,_>("event_iso")?);
  let audit=format!("{} · lanjutkan · {} · kejadian {}",i.kode,cause,stamp);
  let reason=if !i.alasan.is_empty(){Some(i.alasan.clone())}else{optional_text(&i.catatan)};
  conn.query("INSERT INTO activity_logs(table_name,record_id,action,changed_by,new_value,alasan_perubahan,aksi,gudang) VALUES('jeda_catatan',$1,'INSERT',$2,$3,$4,'jeda_lanjutkan',$5)").bind(eid).bind(i.auth.actor).bind(audit).bind(reason).bind(kind.warehouse()).statement().await?;
  changed.store(true,std::sync::atomic::Ordering::Relaxed);
  Ok(Ok(serde_json::to_value(output).map_err(|_|unavailable())?))
 }).await;
 if matches!(&result,Ok(Ok(_)))&&changed.load(std::sync::atomic::Ordering::Relaxed){invalidate_committed_marker(kind);}
 result.unwrap_or(Err(Error::Unavailable))
}
