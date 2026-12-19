//! Read-only dry-paddy detail. The stored parent mean is canonical; never recalculate it.
use serde::{Deserialize,Serialize};
use serde_json::Value;
use std::collections::HashSet;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Parameter{pub kode:String,pub all:bool,pub warehouses:Vec<i32>,pub source:String}
#[derive(Serialize)]
pub struct Data{pub contract:u8,pub source:String,pub rows:Vec<Value>,pub owner:Option<String>,pub warehouse:String,pub closer:Option<String>,pub reason:Option<String>,pub count:usize,pub reading_count:usize,pub read_only:bool,pub isolation:String}
pub fn valid(p:&Parameter,source:&str)->bool{!p.kode.is_empty()&&p.kode.chars().count()<=200&&p.source==source&&p.warehouses.len()<=1024&&p.warehouses.iter().all(|x|*x>0)&&p.warehouses.iter().collect::<HashSet<_>>().len()==p.warehouses.len()&&(!p.all||p.warehouses.is_empty())}
fn fail()->laravel::Error{laravel::Error::msg("QC dry paddy read contract")}
pub fn summarize(d:&mut Data,kode:&str)->laravel::Result<()>{
 if d.rows.is_empty(){return Err(fail())}
 let parent=d.rows[0]["parent"].clone();let header=d.rows[0]["qc"].clone();
 let id=parent["id"].as_i64().ok_or_else(fail)?;let qid=header["id"].as_i64().ok_or_else(fail)?;
 if parent["kode_batch"].as_str()!=Some(kode)||parent["kondisi_gabah"].as_str()!=Some("kering")||!parent["dibatalkan_pada"].is_null()||header["purchase_batch_id"].as_i64()!=Some(id){return Err(fail())}
 let mut ids=HashSet::new();let mut keyed=Vec::new();
 for row in d.rows.drain(..){
  if row["parent"]!=parent||row["qc"]!=header||row["sample"]["purchase_batch_qc_id"].as_i64()!=Some(qid){return Err(fail())}
  let sample=&row["sample"];let sid=sample["id"].as_i64().ok_or_else(fail)?;if !ids.insert(sid){return Err(fail())}
  let number=sample["nomor_sampel"].as_i64().ok_or_else(fail)?;
  let stamp=sample["created_at"].as_str().ok_or_else(fail)?;
  let stamp=time::OffsetDateTime::parse(stamp,&time::format_description::well_known::Rfc3339).map_err(|_|fail())?.unix_timestamp_nanos();
  keyed.push((number,stamp,row));
 }
 // Stable ties retain the source query's created_at DESC, id DESC order.
 keyed.sort_by_key(|(n,t,_)|(*n,*t));d.rows=keyed.into_iter().map(|(_,_,r)|r).collect();
 d.count=d.rows.len();d.reading_count=d.count.checked_mul(2).ok_or_else(fail)?;Ok(())
}
#[cfg(test)] mod tests{
 use super::*;use serde_json::json;
 fn data()->Data{Data{contract:1,source:"s".into(),rows:vec![],owner:None,warehouse:"g".into(),closer:None,reason:None,count:0,reading_count:0,read_only:true,isolation:"repeatable read".into()}}
 fn row(id:i64,n:i64)->Value{json!({"parent":{"id":1,"kode_batch":"UJI","kondisi_gabah":"kering","dibatalkan_pada":null,"kadar_air_awal_persen":0.0},"qc":{"id":2,"purchase_batch_id":1},"sample":{"id":id,"purchase_batch_qc_id":2,"nomor_sampel":n,"created_at":"2026-12-19T12:00:00Z","kadar_air_1":30.0,"kadar_air_2":40.0}})}
 #[test]fn scope(){let mut p=Parameter{kode:"UJI".into(),all:false,warehouses:vec![1],source:"s".into()};assert!(valid(&p,"s"));p.warehouses.push(1);assert!(!valid(&p,"s"));p.warehouses=vec![1];p.all=true;assert!(!valid(&p,"s"));p.warehouses.clear();assert!(valid(&p,"s"));assert!(!valid(&p,"stale"));}
 #[test]fn full_order_and_stored_mean(){let mut d=data();d.rows=(1..=205).rev().map(|i|row(i,i)).collect();summarize(&mut d,"UJI").unwrap();assert_eq!(d.count,205);assert_eq!(d.reading_count,410);assert_eq!(d.rows[0]["sample"]["id"],1);assert_eq!(d.rows[204]["sample"]["id"],205);assert_eq!(d.rows[0]["parent"]["kadar_air_awal_persen"],0.0);}
 #[test]fn stable_ties(){let mut d=data();d.rows=vec![row(2,1),row(1,1)];summarize(&mut d,"UJI").unwrap();assert_eq!(d.rows[0]["sample"]["id"],2);}
 #[test]fn invalid_rows(){for case in 0..6{let mut d=data();d.rows=vec![row(1,1),row(2,2)];match case{0=>d.rows.clear(),1=>d.rows[1]=row(1,2),2=>d.rows[1]["qc"]["id"]=json!(3),3=>d.rows[0]["parent"]["kondisi_gabah"]=json!("basah"),4=>d.rows[1]["sample"]["purchase_batch_qc_id"]=json!(9),_=>d.rows[1]["sample"]["created_at"]=json!("bad")};assert!(summarize(&mut d,"UJI").is_err());}}
}
