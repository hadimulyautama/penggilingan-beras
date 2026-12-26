//! Input/DTO for the server-issued private host; CSRF remains in app middleware.
use std::collections::BTreeMap;
use crate::business::services::ticket_policy::{Context,Metadata,Mode,Health};
use crate::business::services::ticket_thresholds::{self as rule,Fault,Effective,Edit,Values};
#[derive(Clone,Debug,PartialEq,Eq)]pub struct Request{pub request_id:String,pub expected_revision:u64,pub outgoing_min_kg:String,pub return_min_kg:String}
pub fn decode_form(fields:&[(&str,&str)])->Result<Request,Fault>{
 let mut m=BTreeMap::new();
 for(k,v)in fields{if !["_csrf","kembali_pengaturan","request_id","expected_revision","outgoing_min_kg","return_min_kg"].contains(k)||m.insert(*k,*v).is_some(){return Err(Fault::Invalid)}}
 let get=|key|m.get(key).copied().ok_or(Fault::Invalid);
 // CSRF existence here is NOT token validation; official host must validate it.
 if get("_csrf")?.is_empty(){return Err(Fault::Invalid)}
 let key=get("request_id")?;
 if key.len()!=36||key.bytes().enumerate().any(|(i,b)|if [8,13,18,23].contains(&i){b!=b'-'}else{!b.is_ascii_hexdigit()}){return Err(Fault::Invalid)}
 let revision=get("expected_revision")?;if revision.is_empty()||!revision.bytes().all(|b|b.is_ascii_digit()){return Err(Fault::Invalid)}
 Ok(Request{request_id:key.into(),expected_revision:revision.parse().map_err(|_|Fault::Invalid)?,outgoing_min_kg:get("outgoing_min_kg")?.into(),return_min_kg:get("return_min_kg")?.into()})
}
pub fn plan(ctx:&Context,metadata:&Metadata,current:&Effective,request:&Request)->Result<Values,Fault>{
 rule::edit_plan(ctx,metadata,current,&Edit{expected_revision:request.expected_revision,outgoing:request.outgoing_min_kg.clone(),returns:request.return_min_kg.clone()})
}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct View{
 pub mode:&'static str,pub health:&'static str,pub can_edit:bool,pub policy_revision:String,pub outgoing_min_kg:String,pub return_min_kg:String,
}
pub fn view(current:&Effective,canonical_edit_port_ready:bool)->View{
 View{mode:match current.mode{Mode::Standalone=>"Mandiri",Mode::Integrated=>"Terintegrasi",_=>"Tidak diketahui"},health:match current.health{Health::Available=>"Tersambung",Health::Interrupted=>"Gangguan sementara",Health::Unknown=>"Belum diketahui"},can_edit:canonical_edit_port_ready&&current.mode==Mode::Integrated,policy_revision:current.revision.to_string(),outgoing_min_kg:current.values.outgoing.text(),return_min_kg:current.values.returns.text()}
}
#[cfg(test)]mod tests{
 use super::*;
 fn body()->Vec<(&'static str,&'static str)>{vec![("_csrf","synthetic-only"),("request_id","11111111-1111-4111-8111-111111111111"),("expected_revision","0"),("outgoing_min_kg","1500,00"),("return_min_kg","750,00")]}
 #[test]fn allowlisted_fields_only_no_tenant_actor_or_mode_from_body(){let input=body();let r=decode_form(&input).unwrap();assert_eq!(r.outgoing_min_kg,"1500,00");for key in ["company_id","actor_id","mode","peer_company_id","transfer_pk","disconnect"]{let mut b=input.clone();b.push((key,"1"));assert_eq!(decode_form(&b),Err(Fault::Invalid));}}
 #[test]fn duplicate_fields_bad_revision_and_request_key_rejected(){let mut b=body();b.push(("return_min_kg","0"));assert_eq!(decode_form(&b),Err(Fault::Invalid));for(i,v)in[(1,"not-a-key"),(2,"-1"),(2,"1.1"),(0,"")]{let mut b=body();b[i].1=v;assert_eq!(decode_form(&b),Err(Fault::Invalid));}}
 #[test]fn settings_dto_has_both_defaults_but_is_not_editable_when_store_unwired(){let ctx=Context::from_verified_company_admin(141,true,false);let m=Metadata{company:141,revision:String::new(),mode:Mode::Integrated,peer_company:Some(241),health:Health::Interrupted,authoritative:true};let c=rule::effective(&ctx,&m,None).unwrap();let v=view(&c,false);assert_eq!((v.outgoing_min_kg.as_str(),v.return_min_kg.as_str()),("1000.00","1000.00"));assert_eq!(v.mode,"Terintegrasi");assert_eq!(v.health,"Gangguan sementara");assert!(!v.can_edit);assert!(view(&c,true).can_edit);}
}
