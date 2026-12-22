//! Private pure requirement transport, not a stock or authorization writer.
#![allow(dead_code)]
#[path="../return_out_local/business.rs"] mod business;
#[path="../return_out_local/ticket_thresholds.rs"] mod ticket_thresholds;
#[path="../return_out_local/threshold_guard.rs"] mod threshold_guard;
#[path="../return_out_local/threshold_process_key.rs"] mod threshold_process_key;
use serde::Deserialize;
use serde_json::{json,Value};
use std::io::{self,Read};
#[derive(Deserialize)] #[serde(deny_unknown_fields)]struct Member{record_id:u64,kiriman_id:Option<u64>}
#[derive(Deserialize)] #[serde(deny_unknown_fields)]struct Context{company:u32,namespace:String,process_id:u64,selected_record:Option<u64>,group_id:Option<u64>,members:Vec<Member>}
#[derive(Deserialize)] #[serde(deny_unknown_fields)]struct Row{snapshot_id:String,company_id:u32,flow:String,process_namespace:String,process_id:u64,policy_revision:u64,rule:String,minimum_cents:Option<u64>}
#[derive(Deserialize)] #[serde(deny_unknown_fields)]struct Input{context:Context,snapshot:Option<Row>,weights:Vec<String>,linked:bool}
fn uuid(s:&str)->bool{s.len()==36&&s.bytes().enumerate().all(|(i,c)|if[8,13,18,23].contains(&i){c==b'-'}else{c.is_ascii_hexdigit()})}
fn decide(i:Input)->Result<Value,ticket_thresholds::Fault>{
 use ticket_thresholds::{Flow,Fault,Rule,Minimum,Snapshot,ProcessScope};
 let c=i.context;let s=i.snapshot.ok_or(Fault::Unknown)?;
 let flow=match c.namespace.as_str(){"outgoing_record"|"kiriman"=>Flow::Outgoing,"retur_rincian"=>Flow::ReturnIn,_=>return Err(Fault::Scope)};
 let key=if flow==Flow::Outgoing{
  let members:Vec<_>=c.members.iter().map(|m|threshold_process_key::Member{record_id:m.record_id,kiriman_id:m.kiriman_id}).collect();
  threshold_process_key::shipping(c.company,c.selected_record.ok_or(Fault::Scope)?,c.group_id,&members)?
 }else{
  if c.selected_record.is_some()||c.group_id.is_some()||!c.members.is_empty(){return Err(Fault::Scope)}
  threshold_process_key::return_in_draft(c.company,c.process_id)?
 };
 if key.parts()!=(c.company,c.namespace.as_str(),c.process_id)||!uuid(&s.snapshot_id)
  ||(s.company_id,s.process_namespace.as_str(),s.process_id)!=(c.company,c.namespace.as_str(),c.process_id)
  ||s.flow!=if flow==Flow::Outgoing{"outgoing"}else{"return_in"}{return Err(Fault::Scope)}
 let rule=match (s.rule.as_str(),s.minimum_cents){
  ("threshold",Some(n))=>Rule::Threshold(Minimum::from_form(&format!("{}.{:02}",n/100,n%100))?),
  ("standalone",None)=>Rule::Standalone,
  ("legacy_outgoing",Some(100000)) if flow==Flow::Outgoing&&s.policy_revision==0=>Rule::LegacyOutgoing,
  ("legacy_return_required",None) if flow==Flow::ReturnIn&&s.policy_revision==0=>Rule::LegacyReturnRequired,
  _=>return Err(Fault::Unknown),
 };
 let scope=ProcessScope::from_official_process_authorizer(c.company,flow,c.process_id)?;
 let snap=Snapshot{company:s.company_id,flow,process_id:s.process_id,policy_revision:s.policy_revision,rule};
 let rows:Vec<_>=i.weights.iter().map(String::as_str).collect();
 let requirement=if flow==Flow::Outgoing{threshold_guard::shipping(&scope,threshold_guard::SnapshotRead::Verified(&snap),&rows,i.linked)?}
  else{threshold_guard::return_in(&scope,threshold_guard::SnapshotRead::Verified(&snap),&rows,i.linked)?};
 Ok(json!({"ticket_required":requirement.ticket_required,"validate_any_provided_ticket":requirement.validate_any_provided_ticket,
 "linked_work_must_complete":requirement.linked_work_must_complete,"blocks_physical_weighing":requirement.blocks_physical_weighing,
 "snapshot_id":s.snapshot_id,"policy_revision":s.policy_revision}))
}
fn main(){
 let mut raw=Vec::new();let read=io::stdin().take(262145).read_to_end(&mut raw);
 let answer=if read.is_err()||raw.len()>262144{json!({"ok":false,"requirement":null})}
 else{match serde_json::from_slice::<Input>(&raw).ok().and_then(|i|decide(i).ok()){
 Some(r)=>json!({"ok":true,"requirement":r}),None=>json!({"ok":false,"requirement":null})}};
 println!("{}",answer);
}
