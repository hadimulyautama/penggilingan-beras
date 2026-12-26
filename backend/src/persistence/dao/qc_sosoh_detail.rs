//! Same authorized process predicate as existing QC list, one read-only snapshot.
use laravel::{db::{self,sqlx::{self,Postgres,Row}}};
use serde_json::Value;
use crate::business::services::qc_sosoh_detail::{Data,Parameter,summarize,valid};
fn error()->laravel::Error{laravel::Error::msg("QC detail canonical reader")}
fn definitions()->Value{serde_json::from_str(include_str!("qc_sosoh_detail_sql.json")).expect("QC read contract")}
pub fn source()->String{definitions()["source"].as_str().expect("QC source").to_owned()}
pub async fn read(p:Parameter)->laravel::Result<Option<Data>> {
 let defs=definitions();let source=source();if !valid(&p,&source){return Err(error());}
 db::transaction(async |_| {
  let c=db::default_connection_for::<Postgres>()?;
  c.query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY").statement().await?;
  c.query("SET LOCAL TIME ZONE 'UTC'").statement().await?;
  crate::persistence::dao::ruang::pastikan_ruang().await?;
  let ro=c.query("SHOW transaction_read_only").scalar::<String>().await?;
  let iso=c.query("SHOW transaction_isolation").scalar::<String>().await?;
  if ro.as_deref()!=Some("on") || iso.as_deref()!=Some("repeatable read"){return Err(error());}
  let q=&defs["queries"];
  let process=c.query(sqlx::AssertSqlSafe(q["process"].as_str().ok_or_else(error)?.to_owned()))
    .bind(p.all).bind(p.warehouses).bind(p.id).bind(p.kode).select().await?;
  if process.is_empty(){return Ok(None)}
  if process.len()!=1{return Err(error());}
  let process:Value=process[0].try_get("data")?;
  let mut data=Data{contract:1,source,process,catalog:vec![],byproducts:vec![],samples:vec![],outputs:vec![],pauses:vec![],names:vec![],active_ids:vec![],waiting:0,provisional:false,read_only:true,isolation:"repeatable read".into()};
  for name in ["catalog","samples","outputs","pauses"] {
   let sql=sqlx::AssertSqlSafe(q[name].as_str().ok_or_else(error)?.to_owned());
   let rows=if name=="catalog"{c.query(sql).select().await?}else{c.query(sql).bind(p.id).select().await?};
   let values=rows.into_iter().map(|r|r.try_get("data").map_err(Into::into)).collect::<laravel::Result<Vec<Value>>>()?;
   match name{"catalog"=>data.catalog=values,"samples"=>data.samples=values,"outputs"=>data.outputs=values,_=>data.pauses=values}
  }
  let byproducts=c.query(sqlx::AssertSqlSafe(q["byproducts"].as_str().ok_or_else(error)?.to_owned())).select().await?;
  for row in byproducts{let raw:String=row.try_get("data")?;data.byproducts.push(serde_json::from_str(&raw).map_err(|_|error())?);}
  let mut actors=std::collections::BTreeSet::new();
  for r in &data.samples{for k in ["pengambil_id","pemeriksa_id"]{if let Some(n)=r[k].as_i64(){actors.insert(i32::try_from(n).map_err(|_|error())?);}}}
  if !actors.is_empty(){data.names=c.query("SELECT jsonb_build_array(id,nama) AS data FROM users WHERE id=ANY($1::integer[]) ORDER BY id")
    .bind(actors.into_iter().collect::<Vec<_>>()).select().await?.into_iter().map(|r|r.try_get("data").map_err(Into::into)).collect::<laravel::Result<_>>()?;}
  summarize(&mut data)?;Ok(Some(data))
 }).await
}
