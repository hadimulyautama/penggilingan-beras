//! Local-only ReturnOut rules. Callable core, not a mounted/authorized writer.
use crate::business::services::ticket_thresholds::{Fault,Flow,ProcessScope,Snapshot,Requirement};
use crate::business::services::threshold_guard::{self,SnapshotRead};
use crate::business::services::threshold_process_key::Key;
#[derive(Clone,Copy,Debug,PartialEq,Eq)]pub enum Action{Prepare,CorrectQuantity,Metadata,AdministrativeCancel}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]pub enum Role{ReadOnly,Load,Admin}
#[derive(Clone,Debug,PartialEq,Eq)]pub enum Error{Domain(Fault),Denied,Stale,TicketRequired,LinkedWork,HistoricalDiscrepancy,UnknownEvidence}
impl From<Fault> for Error{fn from(f:Fault)->Self{Self::Domain(f)}}
pub struct Context{key:Key,actor:i64,active:bool,role:Role,origin:u64,supplier:u64,version:u64,scope:ProcessScope,policy:Snapshot,policy_id:String}
impl Context{
 /// Issued from the official same-transaction authorizer/local reader only.
 /// This constructor validates consistency, not a request's claimed identity.
 pub fn from_official_facts(key:Key,actor:i64,active:bool,role:Role,origin:u64,supplier:u64,version:u64,policy:Snapshot,policy_id:String)->Result<Self,Error>{
  let(co,namespace,id)=key.parts();
  if actor<=0||origin==0||supplier==0||namespace!="retur_supplier"||policy_id.is_empty(){return Err(Error::Denied)}
  if policy.company!=co||policy.flow!=Flow::ReturnOut||policy.process_id!=id{return Err(Error::Domain(Fault::Scope))}
  let scope=ProcessScope::from_official_process_authorizer(co,Flow::ReturnOut,id)?;
  Ok(Self{key,actor,active,role,origin,supplier,version,scope,policy,policy_id})
 }
}
pub enum AuthorityRead<'a>{Unwired,Known(&'a Context)}
pub struct Facts{pub company:u32,pub record:u64,pub actor:i64,pub origin:u64,pub supplier:u64,pub version:u64,pub action:Action,pub confirmed_local_quantities:bool,pub source_basis:String,pub item_digest:String,pub weights:Vec<String>,pub linked_ticket:Option<u64>,pub history_manual:bool}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct Plan{pub company:u32,pub record:u64,pub actor:i64,pub version:u64,pub policy_snapshot:String,pub policy_revision:u64,pub source_basis:String,pub item_digest:String,pub requirement:Requirement,pub scale_result:Option<String>,pub scale_difference:Option<String>,pub scale_tolerance:Option<String>}
fn digest(s:&str)->bool{s.len()==64&&s.bytes().all(|c|c.is_ascii_hexdigit())}
pub fn prepare(authority:AuthorityRead<'_>,f:&Facts)->Result<Plan,Error>{
 let a=match authority{AuthorityRead::Unwired=>return Err(Error::Denied),AuthorityRead::Known(a)=>a};
 if !a.active||a.role==Role::ReadOnly||a.actor!=f.actor{return Err(Error::Denied)}
 if f.action!=Action::Prepare&&a.role!=Role::Admin{return Err(Error::Denied)}
 if a.key.parts()!=(f.company,"retur_supplier",f.record)||a.origin!=f.origin||a.supplier!=f.supplier{return Err(Error::Domain(Fault::Scope))}
 if a.version!=f.version{return Err(Error::Stale)}
 if f.linked_ticket.is_some(){return Err(Error::LinkedWork)}
 if f.history_manual{return Err(Error::HistoricalDiscrepancy)}
 if !f.confirmed_local_quantities||!digest(&f.source_basis)||!digest(&f.item_digest){return Err(Error::UnknownEvidence)}
 let weights:Vec<&str>=f.weights.iter().map(String::as_str).collect();
 let requirement=threshold_guard::return_out(&a.scope,SnapshotRead::Verified(&a.policy),&weights,false)?;
 if requirement.ticket_required{return Err(Error::TicketRequired)}
 Ok(Plan{company:f.company,record:f.record,actor:f.actor,version:f.version,policy_snapshot:a.policy_id.clone(),policy_revision:a.policy.policy_revision,source_basis:f.source_basis.clone(),item_digest:f.item_digest.clone(),requirement,scale_result:None,scale_difference:None,scale_tolerance:None})
}

#[cfg(test)]
#[path="return_out_local_tests.rs"] mod tests;
