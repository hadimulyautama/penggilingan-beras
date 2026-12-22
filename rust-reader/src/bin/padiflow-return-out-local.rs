//! Private stdin transport. Only the canonical authenticated Native issuer calls
//! this process; JSON fields are not public authorization credentials.
#[path="../return_out_local/business.rs"] mod business;
#[path="../return_out_local/ticket_thresholds.rs"] mod ticket_thresholds;
#[path="../return_out_local/threshold_guard.rs"] mod threshold_guard;
#[path="../return_out_local/threshold_process_key.rs"] mod threshold_process_key;
#[path="../return_out_local/return_out_local.rs"] mod return_out_local;
#[path="../return_out_local/frozen_return_out.rs"] mod frozen_return_out;
use std::io::{self, Read};
use serde::Deserialize;
use serde_json::{json,Value};
#[derive(Deserialize)] #[serde(deny_unknown_fields)]
struct Input { context: Context, snapshot: Stored, weights: Vec<String> }
#[derive(Deserialize)] #[serde(deny_unknown_fields)]
struct Context { company_id:u32, record_id:u64, actor_id:i64, actor_role:String,
 actor_warehouse_id:Option<i64>, supplier_id:u64, origin_id:u64, operation:String,
 version:u64, source_basis:String, items_digest:String, linked_ticket_id:Option<u64>, history_manual:bool }
#[derive(Deserialize)] #[serde(deny_unknown_fields)]
struct Stored { snapshot_id:String,company_id:u32,process_namespace:String,process_id:u64,
 flow:String,policy_revision:u64,rule:String,minimum_cents:Option<u64> }
fn decide(i:Input)->Result<Value,return_out_local::Error>{
 use return_out_local::{Action,Role,Error,Facts};
 let c=i.context; let s=i.snapshot;
 // Role spelling is the existing effective Native role, not a new permission.
 let role=match c.actor_role.as_str(){"admin"=>Role::Admin,"operator"=>Role::Load,_=>return Err(Error::Denied)};
 if c.actor_warehouse_id.is_some_and(|x|x<=0){return Err(Error::Denied)}
 let action=match c.operation.as_str(){"prepare"=>Action::Prepare,"correct_quantity"=>Action::CorrectQuantity,
  "metadata"=>Action::Metadata,"cancel"=>Action::AdministrativeCancel,_=>return Err(Error::Denied)};
 let key=threshold_process_key::return_out(c.company_id,c.record_id)?;
 let row=frozen_return_out::Row{snapshot_id:Some(s.snapshot_id),company:Some(s.company_id),
  namespace:Some(s.process_namespace),process_id:Some(s.process_id),flow:Some(s.flow),
  policy_revision:Some(s.policy_revision),rule:Some(s.rule),minimum_cents:s.minimum_cents};
 let facts=Facts{company:c.company_id,record:c.record_id,actor:c.actor_id,origin:c.origin_id,
  supplier:c.supplier_id,version:c.version,action,confirmed_local_quantities:true,
  source_basis:c.source_basis,item_digest:c.items_digest,weights:i.weights,
  linked_ticket:c.linked_ticket_id,history_manual:c.history_manual};
 let plan=frozen_return_out::plan_from_official_transaction(frozen_return_out::OfficialRead{
  key:&key,actor:c.actor_id,active:true,role,origin:c.origin_id,supplier:c.supplier_id,
  version:c.version,row:Some(&row)},&facts)?;
 Ok(json!({"company_id":plan.company,"namespace":"retur_supplier","record_id":plan.record,
  "policy_snapshot":plan.policy_snapshot,"policy_revision":plan.policy_revision}))
}
fn main(){
 let mut raw=Vec::new(); let input=io::stdin().take(262145).read_to_end(&mut raw);
 let answer=if input.is_err()||raw.len()>262144{json!({"ok":false,"basis":null,"error":"invalid"})}
 else{match serde_json::from_slice::<Input>(&raw){
  Err(_)=>json!({"ok":false,"basis":null,"error":"invalid"}),
  Ok(i)=>match decide(i){Ok(b)=>json!({"ok":true,"basis":b,"error":null}),
   Err(return_out_local::Error::TicketRequired)=>json!({"ok":false,"basis":null,"error":"ticket_required"}),
   Err(_)=>json!({"ok":false,"basis":null,"error":"denied"})}}};
 println!("{}",answer);
}
