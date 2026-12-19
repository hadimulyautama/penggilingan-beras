//! Existing list query/snapshot reused; picker uses the same location/status/count order as Native.
use laravel::db::{self,sqlx::{self,Postgres,Row}};
use serde_json::Value;
use crate::qc_pk_list_business::{Parameter,valid,scores,weight};
fn fail()->laravel::Error{laravel::Error::msg("QC PK luar read snapshot")}
fn definitions()->Value{serde_json::from_str(include_str!("qc_pk_luar_list_sql.json")).expect("QC PK list source")}
pub fn source()->String{definitions()["source"].as_str().expect("QC PK list source").into()}
pub async fn read(p:Parameter,picker:bool)->laravel::Result<Value>{
 if !valid(&p,&source()){return Err(fail())}let defs=definitions();
 if !picker{
  let old=serde_json::from_slice::<Value>(include_bytes!("../../../../rust-reader/src/qc_sql.json"))?;
  let args=serde_json::json!({"jenis":"pk-luar","page":p.page,"size":p.size,"cari":p.cari,"all":p.all,"warehouses":p.warehouses,"source":old["source_sha256"]});
  let data=serde_json::to_value(crate::qc::read(serde_json::from_value(args)?).await?)?;let combined=scores(&data)?;
  return Ok(serde_json::json!({"contract":1,"source":source(),"list":data,"scores":combined,"read_only":true,"isolation":"repeatable read"}))
 }
 db::transaction(async |_|{
  let c=db::default_connection_for::<Postgres>()?;c.query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY").statement().await?;c.query("SET LOCAL TIME ZONE 'UTC'").statement().await?;crate::pelanggan::pastikan_ruang().await?;
  if c.query("SHOW transaction_read_only").scalar::<String>().await?.as_deref()!=Some("on"){return Err(fail())}
  let mut rows:Vec<Value>=c.query(sqlx::AssertSqlSafe(defs["picker"].as_str().ok_or_else(fail)?.to_owned())).bind(p.all).bind(p.warehouses).select().await?.into_iter().map(|r|r.try_get("data").map_err(Into::into)).collect::<laravel::Result<_>>()?;
  for row in &mut rows{row["weight"]=serde_json::to_value(weight(&row["parent"])?)?;}
  Ok(serde_json::json!({"contract":1,"source":source(),"rows":rows,"read_only":true,"isolation":"repeatable read"}))
 }).await
}
