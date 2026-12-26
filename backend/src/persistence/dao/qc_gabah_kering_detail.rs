//! Same location predicate and full sample history, one authorized read-only snapshot.
use laravel::{db::{self,sqlx::{self,Postgres,Row}}};
use serde_json::Value;
use crate::business::services::qc_gabah_kering_detail::{Data,Parameter,valid,summarize};
fn fail()->laravel::Error{laravel::Error::msg("QC dry paddy snapshot")}
fn definitions()->Value{serde_json::from_str(include_str!("qc_gabah_kering_detail_sql.json")).expect("QC dry source")}
pub fn source()->String{definitions()["source"].as_str().expect("QC dry source").into()}
pub async fn read(p:Parameter)->laravel::Result<Option<Data>>{
 let defs=definitions();if !valid(&p,&source()){return Err(fail())}
 db::transaction(async |_|{
  let c=db::default_connection_for::<Postgres>()?;
  c.query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY").statement().await?;
  c.query("SET LOCAL TIME ZONE 'UTC'").statement().await?;crate::persistence::dao::ruang::pastikan_ruang().await?;
  let ro=c.query("SHOW transaction_read_only").scalar::<String>().await?;let iso=c.query("SHOW transaction_isolation").scalar::<String>().await?;
  if ro.as_deref()!=Some("on")||iso.as_deref()!=Some("repeatable read"){return Err(fail())}
  let q=&defs["queries"];
  let rows:Vec<Value>=c.query(sqlx::AssertSqlSafe(q["rows"].as_str().ok_or_else(fail)?.to_owned())).bind(p.all).bind(p.warehouses).bind(p.kode.clone()).select().await?.into_iter().map(|r|r.try_get("data").map_err(Into::into)).collect::<laravel::Result<_>>()?;
  if rows.is_empty(){return Ok(None)}
  let id=i32::try_from(rows[0]["parent"]["id"].as_i64().ok_or_else(fail)?).map_err(|_|fail())?;
  let metadata=c.query(sqlx::AssertSqlSafe(q["metadata"].as_str().ok_or_else(fail)?.to_owned())).bind(id).select().await?;
  if metadata.len()!=1{return Err(fail())}let m:Value=metadata[0].try_get("data")?;
  let text=|key:&str|->laravel::Result<Option<String>>{if m[key].is_null(){Ok(None)}else{m[key].as_str().map(|s|Some(s.to_owned())).ok_or_else(fail)}};
  let mut d=Data{contract:1,source:source(),rows,owner:text("owner")?,warehouse:text("warehouse")?.ok_or_else(fail)?,closer:text("closer")?,reason:text("reason")?,count:0,reading_count:0,read_only:true,isolation:"repeatable read".into()};
  summarize(&mut d,&p.kode)?;Ok(Some(d))
 }).await
}
