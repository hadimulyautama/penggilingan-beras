//! Satu transaksi PostgreSQL untuk kondisi + kejadian + audit; tidak menyentuh stok.
use laravel::db::{self,sqlx::Row};
use serde_json::{json,Value};
use crate::business::services::jeda_kondisi::{self as business,Actor,Input,StatusInput,Output,Error,Facts,Kind};

pub(crate) fn unavailable()->laravel::Error{laravel::Error::msg("Writer unavailable")}
pub(crate) async fn auth(a:&Actor)->laravel::Result<bool>{
 crate::persistence::dao::ruang::pastikan_ruang().await?;
 let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
 let row=conn.query("SELECT a.user_id,a.token_version,a.status AS account_status,u.status AS user_status,lower(btrim(u.role)) AS master_role FROM produksi_akun a JOIN users u ON u.id=a.user_id WHERE a.id=$1 FOR SHARE OF a,u").bind(a.account_id).select().await?;
 let Some(r)=row.first()else{return Ok(false)};
 if i64::from(r.try_get::<i32,_>("user_id")?)!=a.actor||i64::from(r.try_get::<i32,_>("token_version")?)!=a.session_version||r.try_get::<String,_>("account_status")?!="aktif"||r.try_get::<String,_>("user_status")?.to_lowercase()!="aktif"{return Ok(false)}
 let scope=conn.query("SELECT (s.nilai::jsonb->>'company_id')::int AS company_id,c.aktif AS company_active,p.aktif AS product_active,p.warisan FROM setelan_pabrik s JOIN hmu_companies c ON c.id=(s.nilai::jsonb->>'company_id')::int JOIN hmu_company_products p ON p.company_id=c.id AND p.produk='padiflow' WHERE s.kunci='ruang_data_perusahaan'").select().await?;
 let Some(s)=scope.first()else{return Ok(false)};
 if !s.try_get::<bool,_>("company_active")?||!s.try_get::<bool,_>("product_active")?{return Ok(false)}
 let company=s.try_get::<i32,_>("company_id")?;
 let master=r.try_get::<String,_>("master_role")?;
 if master=="superadmin"{return Ok(a.base_role=="superadmin")}
 let grant=conn.query("SELECT g.aktif,g.peran,m.aktif AS member_active FROM hmu_member_products g LEFT JOIN hmu_company_memberships m ON m.company_id=g.company_id AND m.user_id=g.user_id WHERE g.company_id=$1 AND g.user_id=$2 AND g.produk='padiflow'").bind(company).bind(a.actor).select().await?;
 if let Some(g)=grant.first(){
  return Ok(g.try_get::<bool,_>("aktif")?&&g.try_get::<Option<bool>,_>("member_active")?==Some(true)&&g.try_get::<String,_>("peran")?==a.base_role&&matches!(a.base_role.as_str(),"admin"|"operator"))
 }
 let memberships=conn.query("SELECT company_id,aktif FROM hmu_company_memberships WHERE user_id=$1").bind(a.actor).select().await?;
 for m in memberships{if m.try_get::<i32,_>("company_id")?!=company||!m.try_get::<bool,_>("aktif")?{return Ok(false)}}
 Ok(s.try_get::<bool,_>("warisan")?&&master==a.base_role&&matches!(master.as_str(),"admin"|"operator"))
}
pub(crate) async fn receipt(key:&str,a:&Actor,fingerprint:Option<&str>)->laravel::Result<Option<Result<Value,Error>>>{
 let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
 let rows=conn.query("SELECT dicatat_oleh,sidik_payload,hasil::text AS hasil,dibatalkan_pada IS NOT NULL AS cancelled FROM jeda_catatan WHERE kunci_kiriman=$1").bind(key.to_owned()).select().await?;
 let Some(r)=rows.first()else{return Ok(None)};
 let same_actor=r.try_get::<Option<i32>,_>("dicatat_oleh")?.map(i64::from)==Some(a.actor);
 let same_payload=fingerprint.is_none_or(|f|r.try_get::<Option<String>,_>("sidik_payload").ok().flatten().as_deref()==Some(f));
 if !same_actor||!same_payload||r.try_get::<bool,_>("cancelled")?{return Ok(Some(Err(Error::Conflict("Kiriman ini sudah dipakai atau dibatalkan. Buka formulir baru.".into()))))}
 let raw=r.try_get::<Option<String>,_>("hasil")?.ok_or_else(unavailable)?;
 let value=serde_json::from_str(&raw).map_err(|_|unavailable())?;
 Ok(Some(Ok(value)))
}
pub(crate) async fn scope(kind:Kind,a:&Actor,kode:&str,lock:bool)->laravel::Result<Option<(i32,String)>>{
 let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
 let sql=match kind {
 Kind::Giling=>if lock{
  "SELECT m.id,m.status,COALESCE(l.warehouse_id,m.warehouse_id,s.warehouse_id,(SELECT id FROM warehouses WHERE kode_fungsi='g1')) AS warehouse FROM milling_process m LEFT JOIN lini_produksi l ON l.id=m.lini_produksi_id LEFT JOIN silos s ON s.id=m.silo_id WHERE m.kode_proses=$1 FOR UPDATE OF m"
 }else{
  "SELECT m.id,m.status,COALESCE(l.warehouse_id,m.warehouse_id,s.warehouse_id,(SELECT id FROM warehouses WHERE kode_fungsi='g1')) AS warehouse FROM milling_process m LEFT JOIN lini_produksi l ON l.id=m.lini_produksi_id LEFT JOIN silos s ON s.id=m.silo_id WHERE m.kode_proses=$1"
 },
 Kind::Penyosohan=>if lock{
  "SELECT m.id,m.status,COALESCE(l.warehouse_id,(SELECT min(s.warehouse_id) FROM polishing_silo_usage u JOIN silos s ON s.id=u.silo_id WHERE u.polishing_process_id=m.id HAVING count(DISTINCT s.warehouse_id)=1),(SELECT id FROM warehouses WHERE kode_fungsi='g2')) AS warehouse FROM polishing_process m LEFT JOIN lini_produksi l ON l.id=m.lini_produksi_id WHERE m.kode_proses=$1 FOR UPDATE OF m"
 }else{
  "SELECT m.id,m.status,COALESCE(l.warehouse_id,(SELECT min(s.warehouse_id) FROM polishing_silo_usage u JOIN silos s ON s.id=u.silo_id WHERE u.polishing_process_id=m.id HAVING count(DISTINCT s.warehouse_id)=1),(SELECT id FROM warehouses WHERE kode_fungsi='g2')) AS warehouse FROM polishing_process m LEFT JOIN lini_produksi l ON l.id=m.lini_produksi_id WHERE m.kode_proses=$1"
 },
 Kind::Pengeringan=>if lock{
  "SELECT m.id,m.status,COALESCE(l.warehouse_id,d.warehouse_id,(SELECT id FROM warehouses WHERE kode_fungsi='g1')) AS warehouse FROM drying_lots m LEFT JOIN lini_produksi l ON l.id=m.lini_produksi_id LEFT JOIN dryers d ON d.id=m.dryer_id WHERE m.kode_lot=$1 FOR UPDATE OF m"
 }else{
  "SELECT m.id,m.status,COALESCE(l.warehouse_id,d.warehouse_id,(SELECT id FROM warehouses WHERE kode_fungsi='g1')) AS warehouse FROM drying_lots m LEFT JOIN lini_produksi l ON l.id=m.lini_produksi_id LEFT JOIN dryers d ON d.id=m.dryer_id WHERE m.kode_lot=$1"
 },
 };
 let rows=conn.query(sql).bind(kode.to_owned()).select().await?;
 let Some(r)=rows.first()else{return Ok(None)};
 let wh=r.try_get::<Option<i32>,_>("warehouse")?.map(i64::from);
 if (!a.admin&&(a.warehouse.is_none()||a.warehouse!=wh))||(a.warehouse_filter.is_some()&&a.warehouse_filter!=wh){return Ok(None)}
 Ok(Some((r.try_get("id")?,r.try_get("status")?)))
}
pub async fn status(kind:Kind,i:&StatusInput)->Result<Value,Error>{
 business::basic(i)?;
 let fingerprint=business::fingerprint_for(kind,i);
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
pub(crate) fn optional_text(s:&str)->Option<String>{if s.is_empty(){None}else{Some(s.to_owned())}}
pub(crate) fn iso_pg(s:&str)->String{
 // PostgreSQL OF emits +07 or +07:30; Python datetime.isoformat keeps :00.
 let split=s.len()-s.rfind(['+','-']).map(|v|s.len()-v).unwrap_or(0);
 let (date,offset)=s.split_at(split);
 let mut date=date.to_owned();
 if date.ends_with(".000000"){date.truncate(date.len()-7)}
 let zone=if offset.len()==3{format!("{offset}:00")}else{offset.to_owned()};
 format!("{date}{zone}")
}
pub(crate) fn invalidate_committed_marker(kind:Kind){
 // Same empty, atomic inode marker used by Native after_commit. No business/session cache.
 let Some(path)=std::env::var_os("HMU_CACHE_EPOCH")else{return};
 let path=std::path::PathBuf::from(path);
 let Some(parent)=path.parent().filter(|p|!p.as_os_str().is_empty())else{return};
 let stamp=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d|d.as_nanos()).unwrap_or(0);
 let temporary=parent.join(format!(".epoch-rust-{}-{stamp}",std::process::id()));
 let result=(||->std::io::Result<()>{
  let file=std::fs::OpenOptions::new().write(true).create_new(true).open(&temporary)?;
  drop(file);std::fs::rename(&temporary,&path)?;Ok(())
 })();
 if result.is_err(){let _=std::fs::remove_file(&temporary);eprintln!("Jeda kondisi {}: marker cache tidak dapat diperbarui; commit tetap sah.",kind.wire());}
}
pub async fn simpan(kind:Kind,i:&Input)->Result<Value,Error>{
 business::basic(i)?;
 let fingerprint=business::fingerprint_for(kind,i);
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
  let rows=conn.query(match kind{Kind::Giling=>"SELECT id,EXTRACT(EPOCH FROM mulai)::float8 AS start,EXTRACT(EPOCH FROM selesai)::float8 AS end,sebab,EXTRACT(EPOCH FROM dibatalkan_pada)::float8 AS cancelled FROM jeda_proses WHERE milling_process_id=$1 ORDER BY id",Kind::Penyosohan=>"SELECT id,EXTRACT(EPOCH FROM mulai)::float8 AS start,EXTRACT(EPOCH FROM selesai)::float8 AS end,sebab,EXTRACT(EPOCH FROM dibatalkan_pada)::float8 AS cancelled FROM jeda_proses WHERE polishing_process_id=$1 ORDER BY id",Kind::Pengeringan=>"SELECT id,EXTRACT(EPOCH FROM mulai)::float8 AS start,EXTRACT(EPOCH FROM selesai)::float8 AS end,sebab,EXTRACT(EPOCH FROM dibatalkan_pada)::float8 AS cancelled FROM jeda_proses WHERE drying_lot_id=$1 ORDER BY id"}).bind(pid).select().await?;
  let mut basis_rows=Vec::new();let mut live_count=0usize;let mut active=None;
  for r in &rows{
   let id:i32=r.try_get("id")?;let begin:Option<f64>=r.try_get("start")?;let end:Option<f64>=r.try_get("end")?;let cancelled:Option<f64>=r.try_get("cancelled")?;let cause:String=r.try_get("sebab")?;
   basis_rows.push(json!([id,begin,end,cause,cancelled]));
   if cancelled.is_none(){live_count+=1;if end.is_none(){if active.is_some(){return Ok(Err(Error::Conflict("Keadaan jeda berubah sejak diperiksa. Periksa ulang sebelum menyimpan.".into())))}active=Some((id,cause));}}
  }
  let events=conn.query(match kind{Kind::Giling=>"SELECT e.id,EXTRACT(EPOCH FROM e.dibatalkan_pada)::float8 AS cancelled FROM jeda_catatan e JOIN jeda_proses j ON j.id=e.jeda_id WHERE j.milling_process_id=$1 ORDER BY e.id",Kind::Penyosohan=>"SELECT e.id,EXTRACT(EPOCH FROM e.dibatalkan_pada)::float8 AS cancelled FROM jeda_catatan e JOIN jeda_proses j ON j.id=e.jeda_id WHERE j.polishing_process_id=$1 ORDER BY e.id",Kind::Pengeringan=>"SELECT e.id,EXTRACT(EPOCH FROM e.dibatalkan_pada)::float8 AS cancelled FROM jeda_catatan e JOIN jeda_proses j ON j.id=e.jeda_id WHERE j.drying_lot_id=$1 ORDER BY e.id"}).bind(pid).select().await?;
  let mut basis_events=Vec::new();
  for e in events{basis_events.push(json!([e.try_get::<i32,_>("id")?,e.try_get::<Option<f64>,_>("cancelled")?]));}
  let basis=business::hash(&json!([kind.wire(),i.kode,status,start,basis_rows,basis_events]));
  let clock=conn.query("SELECT clock_timestamp()::text AS recorded").select().await?;
  let recorded:String=clock[0].try_get("recorded")?;
  let time=i.waktu.clone().unwrap_or_else(||recorded.clone());
  let aid=active.as_ref().map(|x|x.0);
  let facts_rows=conn.query(match kind{Kind::Giling=>"SELECT ($1::text::timestamptz>$2::text::timestamptz) AS future,(m.waktu_mulai IS NULL OR $1::text::timestamptz<m.waktu_mulai) AS before_start,(m.waktu_selesai IS NOT NULL AND $1::text::timestamptz>m.waktu_selesai) AS after_finish,COALESCE($1::text::timestamptz<GREATEST(j.mulai,(SELECT max(e.waktu_kejadian) FROM jeda_catatan e WHERE e.jeda_id=j.id AND e.dibatalkan_pada IS NULL)),false) AS before_last FROM milling_process m LEFT JOIN jeda_proses j ON j.id=$3 WHERE m.id=$4",Kind::Penyosohan=>"SELECT ($1::text::timestamptz>$2::text::timestamptz) AS future,(m.waktu_mulai IS NULL OR $1::text::timestamptz<m.waktu_mulai) AS before_start,(m.waktu_selesai IS NOT NULL AND $1::text::timestamptz>m.waktu_selesai) AS after_finish,COALESCE($1::text::timestamptz<GREATEST(j.mulai,(SELECT max(e.waktu_kejadian) FROM jeda_catatan e WHERE e.jeda_id=j.id AND e.dibatalkan_pada IS NULL)),false) AS before_last FROM polishing_process m LEFT JOIN jeda_proses j ON j.id=$3 WHERE m.id=$4",Kind::Pengeringan=>"SELECT ($1::text::timestamptz>$2::text::timestamptz) AS future,(m.waktu_mulai_pengeringan IS NULL OR $1::text::timestamptz<m.waktu_mulai_pengeringan) AS before_start,false AS after_finish,COALESCE($1::text::timestamptz<GREATEST(j.mulai,(SELECT max(e.waktu_kejadian) FROM jeda_catatan e WHERE e.jeda_id=j.id AND e.dibatalkan_pada IS NULL)),false) AS before_last FROM drying_lots m LEFT JOIN jeda_proses j ON j.id=$3 WHERE m.id=$4"}).bind(time.clone()).bind(recorded.clone()).bind(aid).bind(pid).select().await?;
  let f=&facts_rows[0];
  let facts=Facts{future:f.try_get("future")?,before_start:f.try_get("before_start")?,after_finish:f.try_get("after_finish")?,before_last:f.try_get("before_last")?,active:active.is_some(),current_cause:active.as_ref().map(|x|x.1.clone()).unwrap_or_default(),basis};
  let configured=conn.query("SELECT nilai FROM setelan_pabrik WHERE kunci='sebab_jeda'").select().await?;
  let configured=if let Some(s)=configured.first(){let raw:String=s.try_get("nilai")?;match serde_json::from_str::<Value>(&raw){Err(_)=>business::defaults_for(kind),Ok(Value::Object(map))=>match map.get(kind.wire()){None|Some(Value::Null)|Some(Value::Bool(false))=>business::defaults_for(kind),Some(Value::Array(a)) if a.is_empty()=>business::defaults_for(kind),Some(Value::Array(a))=>a.iter().map(|x|x.as_str().map(str::to_owned).unwrap_or_else(||x.to_string())).collect(),Some(Value::String(s)) if s.is_empty()=>business::defaults_for(kind),Some(Value::String(s))=>s.chars().map(|c|c.to_string()).collect(),_=>return Err(unavailable())},_=>return Err(unavailable())}}else{business::defaults_for(kind)};
  let cause=match business::decide(i,&facts,&configured){Ok(v)=>v,Err(e)=>return Ok(Err(e))};
  let jid=active.ok_or_else(unavailable)?.0;
  conn.query("INSERT INTO jeda_catatan(jeda_id,aksi,waktu_kejadian,dicatat_pada,dicatat_oleh,sebab,asal_lama) SELECT j.id,'hentikan',j.mulai,j.created_at,j.dicatat_oleh,j.sebab,true FROM jeda_proses j WHERE j.id=$1 AND NOT EXISTS(SELECT 1 FROM jeda_catatan e WHERE e.jeda_id=j.id AND e.dibatalkan_pada IS NULL)").bind(jid).statement().await?;
  conn.query("UPDATE jeda_proses SET sebab=$1 WHERE id=$2").bind(cause.clone()).bind(jid).statement().await?;
  let output=Output{jenis:kind.wire().into(),kode:i.kode.clone(),sebab:cause.clone(),kali:live_count,tertahan_detik:None};
  let output_text=serde_json::to_string(&output).map_err(|_|unavailable())?;
  let written=conn.query("INSERT INTO jeda_catatan(jeda_id,aksi,waktu_kejadian,dicatat_pada,dicatat_oleh,sebab,catatan,alasan_terlambat,kunci_kiriman,sidik_payload,hasil,asal_lama) VALUES($1,'kondisi',$2::text::timestamptz,$3::text::timestamptz,$4,$5,$6,$7,$8,$9,$10::text::json,false) RETURNING id,to_char(waktu_kejadian,'YYYY-MM-DD\"T\"HH24:MI:SS.USOF') AS event_iso").bind(jid).bind(time).bind(recorded).bind(i.auth.actor).bind(cause.clone()).bind(optional_text(&i.catatan)).bind(optional_text(business::trim(&i.alasan))).bind(i.kunci.clone()).bind(fingerprint.clone()).bind(output_text).select().await?;
  let eid:i32=written[0].try_get("id")?;let stamp=iso_pg(&written[0].try_get::<String,_>("event_iso")?);
  let audit=format!("{} · kondisi · {} · kejadian {}",i.kode,cause,stamp);
  let reason=if !i.alasan.is_empty(){Some(i.alasan.clone())}else{optional_text(&i.catatan)};
  conn.query("INSERT INTO activity_logs(table_name,record_id,action,changed_by,new_value,alasan_perubahan,aksi,gudang) VALUES('jeda_catatan',$1,'INSERT',$2,$3,$4,'jeda_kondisi',$5)").bind(eid).bind(i.auth.actor).bind(audit).bind(reason).bind(kind.warehouse()).statement().await?;
  changed.store(true,std::sync::atomic::Ordering::Relaxed);
  Ok(Ok(serde_json::to_value(output).map_err(|_|unavailable())?))
 }).await;
 if matches!(&result,Ok(Ok(_)))&&changed.load(std::sync::atomic::Ordering::Relaxed){invalidate_committed_marker(kind);}
 result.unwrap_or(Err(Error::Unavailable))
}
