//! Complete list summaries reuse the exact PK score implementation; picker weight mirrors the canonical batch state.
use serde::{Deserialize,Serialize};
use serde_json::Value;
use std::collections::{HashMap,HashSet};
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Parameter{pub page:i64,pub size:i64,pub cari:String,pub all:bool,pub warehouses:Vec<i32>,pub source:String}
pub fn valid(p:&Parameter,source:&str)->bool{p.source==source && p.page>0 && [10,20,50,100].contains(&p.size) && p.cari.chars().count()<=120 && p.warehouses.len()<=1024 && p.warehouses.iter().all(|x|*x>0) && p.warehouses.iter().collect::<HashSet<_>>().len()==p.warehouses.len() && (!p.all||p.warehouses.is_empty())}
fn fail()->laravel::Error{laravel::Error::msg("QC PK luar list contract")}
pub fn scores(data:&Value)->laravel::Result<Vec<Value>>{
 let mut grouped:HashMap<i64,Vec<Value>>=HashMap::new();
 for row in data["rows"].as_array().ok_or_else(fail)?{let id=row["parent"]["id"].as_i64().ok_or_else(fail)?;grouped.entry(id).or_default().push(row["qc"].clone());}
 let mut out=vec![];
 for item in data["identities"].as_array().ok_or_else(fail)?{let id=item["id"].as_i64().ok_or_else(fail)?;let logs=grouped.remove(&id).ok_or_else(fail)?;out.push(serde_json::json!({"id":id,"score":crate::qc_giling_business::score(&logs)?}));}
 if !grouped.is_empty(){return Err(fail())}Ok(out)
}
fn optional(v:&Value)->laravel::Result<Option<f64>>{if v.is_null(){return Ok(None)}let n=if let Some(s)=v.as_str(){s.parse::<f64>().map_err(|_|fail())?}else{v.as_f64().ok_or_else(fail)?};if !n.is_finite(){return Err(fail())}Ok(Some(n))}
#[derive(Serialize)]
pub struct Weight{kg:Option<f64>,keadaan:&'static str,tak_diketahui:u8,asal:&'static str}
pub fn weight(p:&Value)->laravel::Result<Weight>{
 let Some(kg)=optional(&p["berat_total_kg"])? else{return Ok(Weight{kg:None,keadaan:"tak_diketahui",tak_diketahui:1,asal:""})};
 let estimated=p["sumber_berat"].as_str()==Some("perkiraan");let tara=optional(&p["berat_perkiraan_kg"])?.is_some_and(|v|(kg-v).abs()<0.005);
 let bag=p["jumlah_karung"].as_i64().unwrap_or(0)!=0;let size=optional(&p["ukuran_karung_kg"])?.is_some_and(|v|v!=0.0);
 let asal=if !estimated{""}else if tara && bag{if size{"nota"}else{""}}else if tara{"tara"}else{"tiket"};
 let net=kg-optional(&p["retur_supplier_keluar_kg"])?.unwrap_or(0.0);if !net.is_finite(){return Err(fail())}
 Ok(Weight{kg:Some(net),keadaan:if estimated{"perkiraan"}else{"pasti"},tak_diketahui:0,asal})
}
