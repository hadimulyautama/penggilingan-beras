//! Authorized complete process history and origins in one read-only snapshot.
use laravel::db::{self,sqlx::{self,Postgres,Row}};
use serde_json::Value;
use crate::business::services::qc_pk_luar_detail::{Data,Parameter,valid,summarize,score};
fn fail()->laravel::Error{laravel::Error::msg("QC PK luar snapshot")}
fn definitions()->Value{serde_json::from_str(include_str!("qc_pk_luar_detail_sql.json")).expect("QC PK luar source")}
pub fn source()->String{definitions()["source"].as_str().expect("QC PK luar source").into()}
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
  if rows.is_empty(){return Ok(None)}let id=i32::try_from(rows[0]["parent"]["id"].as_i64().ok_or_else(fail)?).map_err(|_|fail())?;
  let metadata=c.query(sqlx::AssertSqlSafe(q["metadata"].as_str().ok_or_else(fail)?.to_owned())).bind(id).select().await?;
  if metadata.len()!=1{return Err(fail())}let m:Value=metadata[0].try_get("data")?;
  let owner=if m["owner"].is_null(){None}else{Some(m["owner"].as_str().ok_or_else(fail)?.to_owned())};let warehouse=m["warehouse"].as_str().ok_or_else(fail)?.to_owned();
  let(mut suppliers,mut plates)=(vec![],vec![]);
  for row in &rows{
   if let Some(v)=row["supplier"].as_str(){if !v.is_empty(){suppliers.push(format!("Supplier: {v}"))}}
   if let Some(v)=row["parent"]["no_polisi_truk"].as_str(){if !v.is_empty(){plates.push(v.to_owned())}}
  }
  let mut d=Data{contract:1,source:source(),rows,owner,warehouse,suppliers,plates,count:0,combined:score(&[])?,rounds:vec![],read_only:true,isolation:"repeatable read".into()};
  summarize(&mut d,&p.kode)?;Ok(Some(d))
 }).await
}
