//! Strict decoder of an OFFICIAL persisted row, not an authority issuer/query.
//! No request Deserialize, default policy, capture-on-read or DB connection.
use crate::business::services::ticket_thresholds::{Fault,Flow,Minimum,Rule,Snapshot};
use crate::business::services::threshold_process_key::Key;
#[derive(Clone,Debug)]pub struct Row{
 pub snapshot_id:Option<String>,pub company:Option<u32>,pub namespace:Option<String>,
 pub process_id:Option<u64>,pub flow:Option<String>,pub policy_revision:Option<u64>,
 pub rule:Option<String>,pub minimum_cents:Option<u64>,
}
#[derive(Debug)]pub struct Frozen{identity:String,snapshot:Snapshot}
impl Frozen{pub fn into_parts(self)->(String,Snapshot){(self.identity,self.snapshot)}}
// Identity is opaque and MUST come from the official stored row. Shape is not auth.
fn stored_identity(s:&str)->bool{!s.is_empty()&&s.trim()==s&&!s.chars().any(char::is_control)}
pub fn decode(official_process:&Key,row:Option<&Row>)->Result<Frozen,Fault>{
 let r=row.ok_or(Fault::Unknown)?;let(co,namespace,id)=official_process.parts();
 if namespace!="retur_supplier"||r.company!=Some(co)||r.namespace.as_deref()!=Some(namespace)
  ||r.process_id!=Some(id)||r.flow.as_deref()!=Some("return_out"){return Err(Fault::Scope)}
 let revision=r.policy_revision.ok_or(Fault::Unknown)?;
 let identity=r.snapshot_id.as_deref().ok_or(Fault::Unknown)?;
 if !stored_identity(identity){return Err(Fault::Unknown)}
 let rule=match r.rule.as_deref(){
  Some("threshold")=>{let c=r.minimum_cents.ok_or(Fault::Unknown)?;
   Rule::Threshold(Minimum::from_form(&format!("{}.{:02}",c/100,c%100))?)},
  Some("standalone") if r.minimum_cents.is_none()=>Rule::Standalone,
  Some("legacy_return_required") if r.minimum_cents.is_none()&&revision==0=>Rule::LegacyReturnRequired,
  _=>return Err(Fault::Unknown),
 };
 Ok(Frozen{identity:identity.to_owned(),snapshot:Snapshot{company:co,flow:Flow::ReturnOut,process_id:id,policy_revision:revision,rule}})
}
/// Values exclusively issued by the official canonical transaction host.
/// No Deserialize/request constructor; this struct does not mint authority.
pub struct OfficialRead<'a>{pub key:&'a Key,pub actor:i64,pub active:bool,
 pub role:crate::business::services::return_out_local::Role,pub origin:u64,pub supplier:u64,pub version:u64,
 pub row:Option<&'a Row>}
pub fn plan_from_official_transaction(read:OfficialRead<'_>,facts:&crate::business::services::return_out_local::Facts)
 ->Result<crate::business::services::return_out_local::Plan,crate::business::services::return_out_local::Error>{
 use crate::business::services::return_out_local::{Context,AuthorityRead,prepare};
 let (identity,snapshot)=decode(read.key,read.row)?.into_parts();
 let context=Context::from_official_facts(read.key.clone(),read.actor,read.active,read.role,
  read.origin,read.supplier,read.version,snapshot,identity)?;
 prepare(AuthorityRead::Known(&context),facts)
}
#[cfg(test)]#[path="frozen_return_out_tests.rs"]mod tests;
