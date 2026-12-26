//! Reuse the unchanged PK score rules; validate and order one authorised external PK batch.
pub use crate::business::services::qc_giling_detail::{Data,Parameter,valid,score};
use std::collections::HashSet;
fn fail()->laravel::Error{laravel::Error::msg("QC PK luar detail contract")}
pub fn summarize(d:&mut Data,kode:&str)->laravel::Result<()>{
 if d.rows.is_empty(){return Err(fail())}let parent=d.rows[0]["parent"].clone();let pid=parent["id"].as_i64().ok_or_else(fail)?;if parent["kode_batch"].as_str()!=Some(kode){return Err(fail())}
 let mut ids=HashSet::new();let mut keyed=vec![];
 for row in d.rows.drain(..){let q=&row["qc"];let id=q["id"].as_i64().ok_or_else(fail)?;if row["parent"]!=parent||q["pk_purchase_batch_id"].as_i64()!=Some(pid)||!ids.insert(id){return Err(fail())}
 let t=q["waktu"].as_str().ok_or_else(fail)?;let t=time::OffsetDateTime::parse(t,&time::format_description::well_known::Rfc3339).map_err(|_|fail())?.unix_timestamp_nanos();keyed.push((t,id,row));}
 keyed.sort_by_key(|(t,id,_)|(*t,*id));d.rows=keyed.into_iter().map(|(_,_,r)|r).collect();let logs=d.rows.iter().map(|r|r["qc"].clone()).collect::<Vec<_>>();
 d.combined=score(&logs)?;d.rounds=logs.iter().map(|q|score(std::slice::from_ref(q))).collect::<laravel::Result<_>>()?;d.count=logs.len();
 // Native uses sets then Unicode-sorted supplier/plate labels; owner takes precedence.
 d.suppliers.sort();d.suppliers.dedup();d.plates.sort();d.plates.dedup();Ok(())
}
