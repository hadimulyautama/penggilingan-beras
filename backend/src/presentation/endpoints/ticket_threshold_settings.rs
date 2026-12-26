//! No public listener: typed presentation boundary of the authenticated host.
use serde::Deserialize;
use serde_json::{json,Value};
use crate::business::use_cases::ticket_threshold_settings as endpoint;
use crate::persistence::dao::ticket_threshold_settings as store;
use crate::business::services::threshold_resolution as resolution;
use crate::persistence::dao::ticket_threshold_authority::Issued;
#[derive(Deserialize)] #[serde(deny_unknown_fields)]
pub struct Input{pub authority:Issued,pub operation:String,pub fields:Vec<(String,String)>}
fn failure(e:resolution::StoreError)->Value{let r=resolution::response(&e);json!({"ok":false,"status":r.status,"message":r.message,"data":null})}
fn current(c:&crate::business::services::ticket_thresholds::Effective,ready:bool)->Value{
 let v=endpoint::view(c,ready);json!({"mode":v.mode,"health":v.health,"can_edit":v.can_edit,
 "policy_revision":v.policy_revision,"outgoing_min_kg":v.outgoing_min_kg,"return_min_kg":v.return_min_kg})
}
fn success(data:Value)->Value{json!({"ok":true,"status":200,"message":"","data":data})}
fn outcome(o:crate::business::ports::ticket_threshold_store::Outcome,ready:bool)->Value{
 let r=o.immutable_receipt;json!({"receipt":{"request_id":r.request_id,"policy_revision":r.policy_revision,
 "outgoing_min_kg":r.outgoing_min_kg,"return_min_kg":r.return_min_kg},"current":current(&o.current,ready)})
}
pub async fn handle(i:Input)->Value{
 use crate::persistence::dao::ticket_threshold_settings::Authority;
 let ready=i.authority.permits_new();
 match i.operation.as_str(){
  "read" if i.fields.is_empty()=>match store::read(&i.authority).await{Ok(c)=>success(current(&c,ready)),Err(e)=>failure(e)},
  "save"=>{
   let fields:Vec<_>=i.fields.iter().map(|(k,v)|(k.as_str(),v.as_str())).collect();
   let request=match endpoint::decode_form(&fields){Ok(r)=>r,Err(e)=>return failure(e.into())};
   match store::save(&i.authority,&request).await{Ok(o)=>success(outcome(o,ready)),Err(e)=>failure(e)}
  },
  "status" if i.fields.len()==1&&i.fields[0].0=="request_id"=>{
   let key=&i.fields[0].1;
   if key.len()!=36||key.bytes().enumerate().any(|(j,b)|if[8,13,18,23].contains(&j){b!=b'-'}else{!b.is_ascii_hexdigit()}){return failure(crate::business::services::ticket_thresholds::Fault::Invalid.into())}
   match store::status(&i.authority,key).await{Ok(o)=>success(match o{Some(o)=>outcome(o,ready),None=>Value::Null}),Err(e)=>failure(e)}
  },
  _=>failure(crate::business::services::ticket_thresholds::Fault::Invalid.into()),
 }
}
