//! Separate signed read abilities. Identity/tenant never comes from public form input.
use laravel::prelude::*;
use base64::{Engine,engine::general_purpose::URL_SAFE_NO_PAD};
use sha2::{Digest,Sha256};
use crate::{qc_pk_list_business::{Parameter,valid},qc_pk_list_dao};
fn failed(s:StatusCode)->Response{(s,[("cache-control","private, no-store")],Json(serde_json::json!({"detail":"Daftar QC PK luar memakai pembaca kanonis."}))).into_response()}
async fn read(request:Request,picker:bool)->Response{
 let raw=request.header("x-reader-params").unwrap_or("");if raw.len()>16384{return failed(StatusCode::FORBIDDEN)}
 let p:Parameter=match URL_SAFE_NO_PAD.decode(raw).ok().and_then(|x|serde_json::from_slice(&x).ok()){Some(p)=>p,None=>return failed(StatusCode::FORBIDDEN)};if !valid(&p,&qc_pk_list_dao::source()){return failed(StatusCode::FORBIDDEN)}
 let kind=if picker{"picker"}else{"list"};let path=format!("/qc-pk-luar/{kind}?baca={:x}",Sha256::digest(raw.as_bytes()));let ability=format!("qc-pk-luar-{kind}:baca");
 if !crate::pelanggan::izinkan(&request,&path,&ability){return failed(StatusCode::FORBIDDEN)}
 match tokio::time::timeout(std::time::Duration::from_secs(3),qc_pk_list_dao::read(p,picker)).await{Ok(Ok(data))=>(StatusCode::OK,[("cache-control","private, no-store")],Json(data)).into_response(),_=>failed(StatusCode::SERVICE_UNAVAILABLE)}
}
pub async fn list(r:Request)->Response{read(r,false).await}
pub async fn picker(r:Request)->Response{read(r,true).await}
