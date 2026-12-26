//! Required canonical storage boundary. Deliberately no SQL or config writes
//! without the existing authority/session adapter and a proven PostgreSQL UOW.
use crate::business::services::ticket_policy::Context;
use crate::business::services::ticket_thresholds::{Effective,Fault,Stored};
use crate::business::use_cases::ticket_threshold_settings::Request;
#[derive(Clone,Debug,PartialEq,Eq)]pub struct Receipt{pub request_id:String,pub policy_revision:u64,pub outgoing_min_kg:String,pub return_min_kg:String}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct Outcome{pub immutable_receipt:Receipt,pub current:Effective}
pub trait CanonicalSettingsStore{
 /// None only means authoritative absence; DB/schema/metadata errors are Err.
 fn read_scoped_current(&self,ctx:&Context)->Result<Option<Stored>,Fault>;
 /// One company-owned PostgreSQL transaction: official active Admin/scope,
 /// mode row and policy lock, request replay BEFORE CAS, two values + revision
 /// + one business-change audit + immutable receipt. No stock mutation.
 /// Unknown commit -> canonical status/replay of SAME intent, never new save.
 fn apply_in_one_transaction(&self,ctx:&Context,input:&Request)->Result<Outcome,Fault>;
 fn status(&self,ctx:&Context,request_id:&str)->Result<Outcome,Fault>;
}
pub struct DenyUnwired;
impl CanonicalSettingsStore for DenyUnwired{
 fn read_scoped_current(&self,_:&Context)->Result<Option<Stored>,Fault>{Err(Fault::Denied)}
 fn apply_in_one_transaction(&self,_:&Context,_:&Request)->Result<Outcome,Fault>{Err(Fault::Denied)}
 fn status(&self,_:&Context,_:&str)->Result<Outcome,Fault>{Err(Fault::Denied)}
}
#[cfg(test)]mod tests{
 use super::*;
 #[test]fn no_production_write_or_fake_success_from_unwired_store(){let ctx=Context::from_verified_company_admin(141,true,false);let r=Request{request_id:"11111111-1111-4111-8111-111111111111".into(),expected_revision:0,outgoing_min_kg:"1000".into(),return_min_kg:"1000".into()};assert_eq!(DenyUnwired.read_scoped_current(&ctx),Err(Fault::Denied));assert_eq!(DenyUnwired.apply_in_one_transaction(&ctx,&r),Err(Fault::Denied));assert_eq!(DenyUnwired.status(&ctx,&r.request_id),Err(Fault::Denied));}
}
