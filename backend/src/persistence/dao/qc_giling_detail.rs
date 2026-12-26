//! Authorized complete process history and origins in one read-only snapshot.
use laravel::db::{self,sqlx::{self,Postgres,Row}};
use serde_json::Value;
use crate::business::services::qc_giling_detail::{Data,Parameter,valid,summarize,score};
fn fail()->laravel::Error{laravel::Error::msg("QC milling snapshot")}
fn definitions()->Value{serde_json::from_str(include_str!("qc_giling_detail_sql.json")).expect("QC milling source")}
pub fn source()->String{definitions()["source"].as_str().expect("QC milling source").into()}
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
  for key in ["direct","lots"]{
   let sources=c.query(sqlx::AssertSqlSafe(q[key].as_str().ok_or_else(fail)?.to_owned())).bind(vec![id]).select().await?;
   for row in sources{let a:Value=row.try_get("data")?;let a=a.as_array().ok_or_else(fail)?;if a.len()!=3||a[0].as_i64()!=Some(id as i64){return Err(fail())}
    if !a[1].is_null(){let v=a[1].as_str().ok_or_else(fail)?;if !v.is_empty(){suppliers.push(format!("Supplier: {v}"))}}
    if !a[2].is_null(){let v=a[2].as_str().ok_or_else(fail)?;if !v.is_empty(){plates.push(v.to_owned())}}
   }
  }
  let mut d=Data{contract:1,source:source(),rows,owner,warehouse,suppliers,plates,count:0,combined:score(&[])?,rounds:vec![],read_only:true,isolation:"repeatable read".into()};
  summarize(&mut d,&p.kode)?;Ok(Some(d))
 }).await
}
