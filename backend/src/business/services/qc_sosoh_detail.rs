//! Read contract only. Native Fraction estimator remains the canonical projection.
use serde::{Deserialize,Serialize};
use serde_json::Value;
use std::collections::HashSet;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Parameter {pub id:i32,pub kode:String,pub all:bool,pub warehouses:Vec<i32>,pub source:String}
#[derive(Serialize)]
pub struct Data {
 pub contract:u8,pub source:String,pub process:Value,pub catalog:Vec<Value>,
 pub byproducts:Vec<Value>,pub samples:Vec<Value>,pub outputs:Vec<Value>,
 pub pauses:Vec<Value>,pub names:Vec<Value>,pub active_ids:Vec<i64>,
 pub waiting:usize,pub provisional:bool,pub read_only:bool,pub isolation:String,
}
pub fn valid(p:&Parameter,source:&str)->bool {
 p.id>0 && !p.kode.is_empty() && p.kode.chars().count()<=200 && p.source==source
 && p.warehouses.len()<=1024 && p.warehouses.iter().all(|x|*x>0)
 && p.warehouses.iter().collect::<HashSet<_>>().len()==p.warehouses.len()
 && (!p.all || p.warehouses.is_empty())
}
pub fn summarize(d:&mut Data)->laravel::Result<()> {
 d.active_ids=d.samples.iter().filter(|r|r["dibatalkan_pada"].is_null())
  .map(|r|r["id"].as_i64().ok_or_else(||laravel::Error::msg("QC sample identity")))
  .collect::<laravel::Result<_>>()?;
 d.waiting=d.samples.iter().filter(|r|r["dibatalkan_pada"].is_null() && r["hasil_pada"].is_null()).count();
 d.provisional=d.process["status"].as_str()!=Some("selesai");
 Ok(())
}
