//! Configuration writer behind the authenticated private host. Laravel API/pin from
//! exact #191 backend/src/persistence/dao/jeda_kondisi.rs and module Cargo.toml.
//! Requires laravel-rust =0.2.0(database-postgres), serde_json=1, existing component.
//! No sync CanonicalSettingsStore implementation, block_on, second pool or HTTP.
use std::future::{Future,ready};
use laravel::db::{self,sqlx::Row};
use serde_json::Value;
use crate::business::services::ticket_policy::{Context,Metadata};
use crate::persistence::dao::threshold_namespace::OwnedSchema;
use crate::business::services::ticket_thresholds::{self,Effective,Stored,Values,Minimum,Edit,Fault};
use crate::business::use_cases::ticket_threshold_settings::Request;
use crate::business::ports::ticket_threshold_store::{Receipt,Outcome};

pub use crate::business::services::threshold_resolution::StoreError;
use crate::business::services::threshold_resolution::{Intent,ReplayEvidence,Replay,replay,DbStage,database_failure};
fn unsigned(value:i64)->laravel::Result<u64>{u64::try_from(value).map_err(|_|unavailable())}
// Called at the statement boundary only. Never inspect formatted Error text;
// outer transaction/commit errors are not statement rejections.
fn statement_fault(error:&laravel::Error)->StoreError{
 for cause in error.chain(){
  if let Some(laravel::db::sqlx::Error::Database(db_error))=cause.downcast_ref::<laravel::db::sqlx::Error>(){
   let code=db_error.code();
   return database_failure(DbStage::Statement,code.as_deref(),Some(db_error.message()));
  }
 }
 StoreError::CommitUnknown
}

pub struct VerifiedAdmin {ctx:Context,metadata:Metadata,actor:i64,schema:OwnedSchema}
impl VerifiedAdmin {
 /// Only official server authority may construct this, never request data.
 pub fn from_official_locked_authority(ctx:Context,metadata:Metadata,actor:i64,schema:String)->Result<Self,Fault>{
  ticket_thresholds::effective(&ctx,&metadata,None)?;
  if actor<=0{return Err(Fault::Scope)}
  let schema=OwnedSchema::from_official_owned_name(schema)?;
  Ok(Self{ctx,metadata,actor,schema})
 }
 // Audited dynamic SQL below contains ONLY this server-owned quoted identifier.
 // Every value (company, actor, request, revision, both amounts) remains bound.
 fn quoted_schema(&self)->String{self.schema.quoted()}
}
pub trait Authority:Sync {
 /// Same ambient transaction: official tenant fence, active actor/session/Admin
 /// grant and authoritative company/mode locks. Missing/revoked => None/error.
 /// The dedicated authority implementation checks the official issued facts.
 fn reauthorize_locked(&self)->impl Future<Output=laravel::Result<Option<VerifiedAdmin>>>+Send;
 fn permits_new(&self)->bool{false}
}
pub struct DenyUnwired;
impl Authority for DenyUnwired {
 fn reauthorize_locked(&self)->impl Future<Output=laravel::Result<Option<VerifiedAdmin>>>+Send{ready(Ok(None))}
}
fn unavailable()->laravel::Error{laravel::Error::msg("Threshold store unavailable")}
fn as_i64(n:u64)->laravel::Result<i64>{i64::try_from(n).map_err(|_|unavailable())}
fn from_cents(cents:u64)->laravel::Result<Minimum>{
 Minimum::from_form(&format!("{}.{:02}",cents/100,cents%100)).map_err(|_|unavailable())
}
fn number(v:&Value,key:&str)->laravel::Result<u64>{v.get(key).and_then(Value::as_u64).ok_or_else(unavailable)}
fn stored(v:&Value,company:u32)->laravel::Result<Stored>{
 if number(v,"company_id")?!=u64::from(company)||number(v,"revision")?==0{return Err(unavailable())}
 Ok(Stored{company,revision:number(v,"revision")?,values:Values{
  outgoing:from_cents(number(v,"outgoing_cents")?)?,returns:from_cents(number(v,"return_cents")?)?}})
}
fn decode(a:&VerifiedAdmin,receipt_raw:&str,current_raw:&str)->laravel::Result<Outcome>{
 let r:Value=serde_json::from_str(receipt_raw).map_err(|_|unavailable())?;
 let c:Value=serde_json::from_str(current_raw).map_err(|_|unavailable())?;
 if number(&r,"company_id")?!=u64::from(a.ctx.company())
  ||number(&r,"actor_id")?!=u64::try_from(a.actor).map_err(|_|unavailable())?
  ||number(&r,"revision")?==0{return Err(unavailable())}
 let s=stored(&c,a.ctx.company())?;
 let current=ticket_thresholds::effective(&a.ctx,&a.metadata,Some(&s)).map_err(|_|unavailable())?;
 Ok(Outcome{immutable_receipt:Receipt{
  request_id:r.get("request_id").and_then(Value::as_str).ok_or_else(unavailable)?.to_owned(),
  policy_revision:number(&r,"revision")?,
  outgoing_min_kg:from_cents(number(&r,"outgoing_cents")?)?.text(),
  return_min_kg:from_cents(number(&r,"return_cents")?)?.text()},current})
}
async fn namespace(a:&VerifiedAdmin)->laravel::Result<()>{
 let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
 let rows=conn.query("SELECT current_schema()::text AS own_schema").select().await?;
 let r=rows.first().ok_or_else(unavailable)?;
 if r.try_get::<String,_>("own_schema")?!=a.schema.as_str(){return Err(unavailable())}
 Ok(())
}
async fn current(a:&VerifiedAdmin)->laravel::Result<Effective>{
 let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
 let sql=format!("SELECT to_jsonb(p)::text AS policy FROM {}.ticket_threshold_policy p WHERE company_id=$1",a.quoted_schema());
 let rows=conn.query(laravel::db::sqlx::AssertSqlSafe(sql))
  .bind(i64::from(a.ctx.company())).select().await?;
 // Only a successful empty SELECT means defaults. Schema/query error propagates.
 let s=if let Some(row)=rows.first(){
  let raw:String=row.try_get("policy")?;
  Some(stored(&serde_json::from_str::<Value>(&raw).map_err(|_|unavailable())?,a.ctx.company())?)
 }else{None};
 ticket_thresholds::effective(&a.ctx,&a.metadata,s.as_ref()).map_err(|_|unavailable())
}

/// Async boundary distinct from the old synchronous DenyUnwired storage trait.
/// Err(CommitUnknown) includes uncertain commit: caller must replay/status SAME intent,
/// never fallback-save or report failure as proof that commit did not happen.
pub async fn save<A:Authority>(authority:&A,input:&Request)->Result<Outcome,StoreError>{
 let outgoing=Minimum::from_form(&input.outgoing_min_kg)?;
 let returns=Minimum::from_form(&input.return_min_kg)?;
 if i64::try_from(input.expected_revision).is_err(){return Err(Fault::Invalid.into())}
 let rejected=std::sync::Mutex::new(None::<StoreError>);
 let result:laravel::Result<Result<Outcome,Fault>>=db::transaction(async |_|{
  let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
  conn.query("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE").statement().await?;
  let Some(a)=authority.reauthorize_locked().await? else{return Ok(Err(Fault::Denied))};
  namespace(&a).await?;
  let schema=a.quoted_schema();let company=i64::from(a.ctx.company());
  let sql=format!("INSERT INTO {schema}.threshold_company_lock(company_id) VALUES($1) ON CONFLICT DO NOTHING");
  conn.query(laravel::db::sqlx::AssertSqlSafe(sql))
   .bind(company).statement().await?;
  let sql=format!("SELECT company_id FROM {schema}.threshold_company_lock WHERE company_id=$1 FOR UPDATE");
  conn.query(laravel::db::sqlx::AssertSqlSafe(sql))
   .bind(company).select().await?;
  let sql=format!("SELECT company_id,actor_id,request_id::text AS request_id,expected_revision,revision,outgoing_cents,return_cents FROM {schema}.ticket_threshold_receipt WHERE company_id=$1 AND request_id=$2::text::uuid");
  let old=conn.query(laravel::db::sqlx::AssertSqlSafe(sql))
   .bind(company).bind(input.request_id.clone()).select().await?;
  if let Some(row)=old.first(){
   let evidence=ReplayEvidence{intent:Intent{
    company:u32::try_from(row.try_get::<i64,_>("company_id")?).map_err(|_|unavailable())?,
    actor:row.try_get("actor_id")?,request_id:row.try_get("request_id")?,
    expected_revision:unsigned(row.try_get("expected_revision")?)?,
    outgoing_cents:unsigned(row.try_get("outgoing_cents")?)?,return_cents:unsigned(row.try_get("return_cents")?)?,
   },saved_revision:unsigned(row.try_get("revision")?)?};
   let intent=Intent{company:a.ctx.company(),actor:a.actor,request_id:input.request_id.clone(),
    expected_revision:input.expected_revision,outgoing_cents:outgoing.cents(),return_cents:returns.cents()};
   if replay(Some(&evidence),&intent)!=Replay::SameReceipt{
    *rejected.lock().map_err(|_|unavailable())?=Some(StoreError::RequestConflict);
    return Err(unavailable());
   }
  }else{
   if !authority.permits_new(){return Ok(Err(Fault::Inactive))}
   let c=current(&a).await?;
   match ticket_thresholds::edit_plan(&a.ctx,&a.metadata,&c,&Edit{
    expected_revision:input.expected_revision,outgoing:input.outgoing_min_kg.clone(),returns:input.return_min_kg.clone()}){
    Ok(_)=>(),Err(f)=>{
     *rejected.lock().map_err(|_|unavailable())?=Some(StoreError::Domain(f));
     return Err(unavailable());
    },
   }
  }
  // SQL store validates replay actor + canonical payload + original expected rev
  // BEFORE CAS. It must not be invoked as a substitute for authority above.
  let sql=format!("SELECT receipt::text AS receipt,current_policy::text AS current_policy FROM {schema}.apply_ticket_thresholds($1,$2,$3::text::uuid,$4,$5,$6)");
  let rows=conn.query(laravel::db::sqlx::AssertSqlSafe(sql))
   .bind(company).bind(a.actor).bind(input.request_id.clone()).bind(as_i64(input.expected_revision)?)
   .bind(as_i64(outgoing.cents())?).bind(as_i64(returns.cents())?).select().await.map_err(|error|{
    if let Ok(mut fault)=rejected.lock(){*fault=Some(statement_fault(&error));}
    error
   })?;
  let row=rows.first().ok_or_else(unavailable)?;
  let receipt:String=row.try_get("receipt")?;let c:String=row.try_get("current_policy")?;
  Ok(Ok(decode(&a,&receipt,&c)?))
 }).await;
 match result{
  Ok(out)=>out.map_err(StoreError::Domain),
  Err(_)=>Err(rejected.into_inner().ok().flatten().unwrap_or(StoreError::CommitUnknown)),

 }
}

/// Read-only resolution of an ambiguous save, including after mode changes.
/// None is canonical absent receipt, NOT an automatic fallback-save decision.
pub async fn status<A:Authority>(authority:&A,request_id:&str)->Result<Option<Outcome>,StoreError>{
 let result:laravel::Result<Result<Option<Outcome>,Fault>>=db::transaction(async |_|{
  let Some(a)=authority.reauthorize_locked().await? else{return Ok(Err(Fault::Denied))};
  namespace(&a).await?;
  let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
  let schema=a.quoted_schema();
  let sql=format!("SELECT to_jsonb(r)::text AS receipt,to_jsonb(p)::text AS current_policy FROM {schema}.ticket_threshold_receipt r LEFT JOIN {schema}.ticket_threshold_policy p ON p.company_id=r.company_id WHERE r.company_id=$1 AND r.request_id=$2::text::uuid");
  let rows=conn.query(laravel::db::sqlx::AssertSqlSafe(sql))
   .bind(i64::from(a.ctx.company())).bind(request_id.to_owned()).select().await?;
  let Some(row)=rows.first()else{return Ok(Ok(None))};
  let receipt:String=row.try_get("receipt")?;let c:Option<String>=row.try_get("current_policy")?;
  let c=c.ok_or_else(unavailable)?;
  Ok(Ok(Some(decode(&a,&receipt,&c)?)))
 }).await;
 match result{Ok(out)=>out.map_err(StoreError::Domain),Err(_)=>Err(StoreError::CommitUnknown)}
}

/// Read current settings under the same authority and owned namespace guard.
pub async fn read<A:Authority>(authority:&A)->Result<Effective,StoreError>{
 let result:laravel::Result<Result<Effective,Fault>>=db::transaction(async |_|{
  let Some(a)=authority.reauthorize_locked().await? else{return Ok(Err(Fault::Denied))};
  namespace(&a).await?;
  Ok(Ok(current(&a).await?))
 }).await;
 match result{Ok(out)=>out.map_err(StoreError::Domain),Err(_)=>Err(StoreError::CommitUnknown)}
}
