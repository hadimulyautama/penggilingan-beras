//! Signed company/room/actor scope; no tenant or actor accepted from public input.
use laravel::prelude::*;
use base64::{Engine,engine::general_purpose::URL_SAFE_NO_PAD};
use sha2::{Digest,Sha256};
use crate::business::services::qc_gabah_kering_detail::{Parameter,valid};
use crate::persistence::dao::qc_gabah_kering_detail as qc_dry_dao;
fn failed(s:StatusCode)->Response{(s,[("cache-control","private, no-store")],Json(serde_json::json!({"detail":"Detail QC gabah kering memakai pembaca kanonis."}))).into_response()}
pub async fn index(request:Request)->Response{
 let raw=request.header("x-reader-params").unwrap_or("");if raw.len()>16384{return failed(StatusCode::FORBIDDEN)}
 let p:Parameter=match URL_SAFE_NO_PAD.decode(raw).ok().and_then(|x|serde_json::from_slice(&x).ok()){Some(p)=>p,None=>return failed(StatusCode::FORBIDDEN)};
 if !valid(&p,&qc_dry_dao::source()){return failed(StatusCode::FORBIDDEN)}
 let path=format!("/qc-gabah-kering/detail?baca={:x}",Sha256::digest(raw.as_bytes()));
 if !crate::presentation::middleware::bukti::izinkan(&request,&path,"qc-gabah-kering-detail:baca"){return failed(StatusCode::FORBIDDEN)}
 match tokio::time::timeout(std::time::Duration::from_secs(3),qc_dry_dao::read(p)).await{
  Ok(Ok(Some(d)))=>(StatusCode::OK,[("cache-control","private, no-store"),("x-padiflow-qc-dry-reader","laravel-rust/0.2.0;qc-gabah-kering-detail-v1")],Json(d)).into_response(),
  Ok(Ok(None))=>failed(StatusCode::NOT_FOUND),_=>failed(StatusCode::SERVICE_UNAVAILABLE),
 }
}
