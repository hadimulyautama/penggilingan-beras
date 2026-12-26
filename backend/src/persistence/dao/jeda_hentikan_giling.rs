//! Only append one new Giling pause/event/audit; lock same process as Native.
use laravel::db::{self,sqlx::Row};
use serde_json::{json,Value};
use crate::business::services::jeda_kondisi::{self as business,Input,Output,Error,Kind};
use crate::business::services::jeda_hentikan_giling as halt;
use crate::persistence::dao::jeda_kondisi::{auth,receipt,scope,unavailable,optional_text,iso_pg,invalidate_committed_marker};
pub async fn status(i:&Input)->Result<Value,Error>{
 business::basic(i)?;let fingerprint=halt::fingerprint(i);
 let result:laravel::Result<Result<Value,Error>>=db::transaction(async |_|{
  if !auth(&i.auth).await?||scope(Kind::Giling,&i.auth,&i.kode,false).await?.is_none(){return Ok(Err(Error::Forbidden))}
  match receipt(&i.kunci,&i.auth,Some(&fingerprint)).await?{
   None=>Ok(Ok(json!({"state":"absent"}))),
   Some(Ok(v)) if v.get("jenis").and_then(Value::as_str)==Some("giling")&&v.get("kode").and_then(Value::as_str)==Some(&i.kode)=>Ok(Ok(json!({"state":"saved","hasil":v}))),
   Some(Ok(_))=>Ok(Err(Error::Conflict("Kiriman ini sudah dipakai atau dibatalkan. Buka formulir baru.".into()))),
   Some(Err(e))=>Ok(Err(e)),
  }
 }).await;result.unwrap_or(Err(Error::Unavailable))
}
pub async fn simpan(i:&Input)->Result<Value,Error>{
 let kind=Kind::Giling;
 business::basic(i)?;
 let fingerprint=halt::fingerprint(i);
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
  let process=conn.query(match kind{Kind::Giling=>"SELECT status,EXTRACT(EPOCH FROM waktu_mulai)::float8 AS start FROM milling_process WHERE id=$1",Kind::Penyosohan=>"SELECT status,EXTRACT(EPOCH FROM waktu_mulai)::float8 AS start FROM polishing_process WHERE id=$1",Kind::Pengeringan=>"SELECT status,EXTRACT(EPOCH FROM waktu_mulai_pengeringan)::float8 AS start FROM drying_lots WHERE id=$1"}).bind(pid).select().await?;
  let start:Option<f64>=process[0].try_get("start")?;
  let rows=conn.query("SELECT id,EXTRACT(EPOCH FROM mulai)::float8 AS start,EXTRACT(EPOCH FROM selesai)::float8 AS end,sebab,EXTRACT(EPOCH FROM dibatalkan_pada)::float8 AS cancelled FROM jeda_proses WHERE milling_process_id=$1 ORDER BY id").bind(pid).select().await?;
  let mut basis_rows=Vec::new();let mut live_count=0usize;let mut active=false;
  for r in &rows{
   let id:i32=r.try_get("id")?;let begin:Option<f64>=r.try_get("start")?;let end:Option<f64>=r.try_get("end")?;let cancelled:Option<f64>=r.try_get("cancelled")?;let cause:String=r.try_get("sebab")?;
   basis_rows.push(json!([id,begin,end,cause,cancelled]));
   if cancelled.is_none(){live_count+=1;if end.is_none(){active=true;}}
  }
  let events=conn.query("SELECT e.id,EXTRACT(EPOCH FROM e.dibatalkan_pada)::float8 AS cancelled FROM jeda_catatan e JOIN jeda_proses j ON j.id=e.jeda_id WHERE j.milling_process_id=$1 ORDER BY e.id").bind(pid).select().await?;
  let mut basis_events=Vec::new();for e in events{basis_events.push(json!([e.try_get::<i32,_>("id")?,e.try_get::<Option<f64>,_>("cancelled")?]));}
  let basis=business::hash(&json!([kind.wire(),i.kode,status,start,basis_rows,basis_events]));
  let clock=conn.query("SELECT clock_timestamp()::text AS recorded").select().await?;
  let recorded:String=clock[0].try_get("recorded")?;let time=i.waktu.clone().unwrap_or_else(||recorded.clone());
  let rows=conn.query("SELECT ($1::text::timestamptz>$2::text::timestamptz) AS future,(m.waktu_mulai IS NULL OR $1::text::timestamptz<m.waktu_mulai) AS before_start,(m.waktu_selesai IS NOT NULL AND $1::text::timestamptz>m.waktu_selesai) AS after_finish,EXISTS(SELECT 1 FROM jeda_proses j WHERE j.milling_process_id=m.id AND j.dibatalkan_pada IS NULL AND j.selesai IS NOT NULL AND $1::text::timestamptz<j.selesai) AS overlap FROM milling_process m WHERE m.id=$3").bind(time.clone()).bind(recorded.clone()).bind(pid).select().await?;
  let f=&rows[0];let facts=halt::Facts{basis,future:f.try_get("future")?,before_start:f.try_get("before_start")?,after_finish:f.try_get("after_finish")?,active,overlap:f.try_get("overlap")?};
  let configured=conn.query("SELECT nilai FROM setelan_pabrik WHERE kunci='sebab_jeda'").select().await?;
  let configured=if let Some(s)=configured.first(){let raw:String=s.try_get("nilai")?;match serde_json::from_str::<Value>(&raw){Err(_)=>business::defaults_for(kind),Ok(Value::Object(map))=>match map.get(kind.wire()){None|Some(Value::Null)|Some(Value::Bool(false))=>business::defaults_for(kind),Some(Value::Array(a)) if a.is_empty()=>business::defaults_for(kind),Some(Value::Array(a))=>a.iter().map(|x|x.as_str().map(str::to_owned).unwrap_or_else(||x.to_string())).collect(),Some(Value::String(s)) if s.is_empty()=>business::defaults_for(kind),Some(Value::String(s))=>s.chars().map(|c|c.to_string()).collect(),_=>return Err(unavailable())},_=>return Err(unavailable())}}else{business::defaults_for(kind)};
  let cause=match halt::decide(i,&facts,&configured){Ok(v)=>v,Err(e)=>return Ok(Err(e))};
  let inserted=conn.query("INSERT INTO jeda_proses(jenis,milling_process_id,sebab,mulai,dicatat_oleh) VALUES('giling',$1,$2,$3::text::timestamptz,$4) RETURNING id").bind(pid).bind(cause.clone()).bind(time.clone()).bind(i.auth.actor).select().await?;
  let jid:i32=inserted[0].try_get("id")?;
  let output=Output{jenis:kind.wire().into(),kode:i.kode.clone(),sebab:cause.clone(),kali:live_count+1,tertahan_detik:None};
  let output_text=serde_json::to_string(&output).map_err(|_|unavailable())?;
  let written=conn.query("INSERT INTO jeda_catatan(jeda_id,aksi,waktu_kejadian,dicatat_pada,dicatat_oleh,sebab,catatan,alasan_terlambat,kunci_kiriman,sidik_payload,hasil,asal_lama) VALUES($1,'hentikan',$2::text::timestamptz,$3::text::timestamptz,$4,$5,$6,$7,$8,$9,$10::text::json,false) RETURNING id,to_char(waktu_kejadian,'YYYY-MM-DD\"T\"HH24:MI:SS.USOF') AS event_iso").bind(jid).bind(time).bind(recorded).bind(i.auth.actor).bind(cause.clone()).bind(optional_text(&i.catatan)).bind(optional_text(business::trim(&i.alasan))).bind(i.kunci.clone()).bind(fingerprint.clone()).bind(output_text).select().await?;
  let eid:i32=written[0].try_get("id")?;let stamp=iso_pg(&written[0].try_get::<String,_>("event_iso")?);
  let audit=format!("{} · hentikan · {} · kejadian {}",i.kode,cause,stamp);
  let reason=if !i.alasan.is_empty(){Some(i.alasan.clone())}else{optional_text(&i.catatan)};
  conn.query("INSERT INTO activity_logs(table_name,record_id,action,changed_by,new_value,alasan_perubahan,aksi,gudang) VALUES('jeda_catatan',$1,'INSERT',$2,$3,$4,'jeda_hentikan',$5)").bind(eid).bind(i.auth.actor).bind(audit).bind(reason).bind(kind.warehouse()).statement().await?;
  changed.store(true,std::sync::atomic::Ordering::Relaxed);
  Ok(Ok(serde_json::to_value(output).map_err(|_|unavailable())?))
 }).await;
 if matches!(&result,Ok(Ok(_)))&&changed.load(std::sync::atomic::Ordering::Relaxed){invalidate_committed_marker(kind);}
 result.unwrap_or(Err(Error::Unavailable))
}
