//! Fixed Pengeringan halt namespace; condition capabilities cannot authorize this action.
use laravel::prelude::*;
use base64::{Engine,engine::general_purpose::URL_SAFE_NO_PAD};
use serde::Deserialize;
use sha2::{Digest,Sha256};
use crate::business::services::jeda_kondisi::{Input,Error};
#[derive(Deserialize,laravel::validation::Validate)]
#[serde(deny_unknown_fields)]
struct Envelope{payload:String}
fn answer(status:StatusCode,value:serde_json::Value)->Response{(status,[("cache-control","private, no-store"),("x-padiflow-writer","laravel-rust/0.2.0;jeda-hentikan-pengeringan-v1")],Json(value)).into_response()}
fn failed(e:Error)->Response{match e{Error::Forbidden=>answer(StatusCode::FORBIDDEN,serde_json::json!({"detail":"Akses tidak tersedia."})),Error::Conflict(detail)=>answer(StatusCode::CONFLICT,serde_json::json!({"detail":detail})),Error::Unavailable=>answer(StatusCode::SERVICE_UNAVAILABLE,serde_json::json!({"detail":"Status penyimpanan belum dapat dipastikan. Baca status dengan kunci yang sama; jangan membuat kiriman pengganti."}))}}
fn input(request:&Request,status:bool)->Option<Input>{
 let body=request.json::<Envelope>().ok()?;let purpose=if status{"status-v1"}else{"simpan-v1"};
 let path=format!("/jeda-hentikan/pengeringan#{purpose}:{:x}",Sha256::digest(body.payload.as_bytes()));
 if !crate::presentation::middleware::bukti::izinkan(request,&path,if status{"jeda-hentikan:status"}else{"jeda-hentikan:simpan"}){return None}
 let raw=URL_SAFE_NO_PAD.decode(body.payload).ok()?;let i=serde_json::from_slice::<Input>(&raw).ok()?;
 let actor=URL_SAFE_NO_PAD.decode(request.header("x-reader-proof")?).ok().and_then(|v|serde_json::from_slice::<serde_json::Value>(&v).ok()).and_then(|v|v["actor"].as_i64());
 if actor!=Some(i.auth.actor){return None}Some(i)
}
pub async fn simpan(request:Request)->Response{
 let Some(i)=input(&request,false)else{return failed(Error::Forbidden)};
 match crate::persistence::dao::jeda_hentikan_pengeringan::simpan(&i).await{Ok(hasil)=>{
  let kali=hasil["kali"].as_u64().unwrap_or(0);let cause=hasil["sebab"].as_str().unwrap_or("");
  let pesan=format!("⏸ *{}* dihentikan sementara — {}.\nProsesnya tidak ditutup; bahan & catatannya tetap. Berhenti ke-{} untuk proses ini.",i.kode,cause,kali);
  answer(StatusCode::OK,serde_json::json!({"ok":true,"pesan":pesan,"hasil":hasil}))
 },Err(e)=>failed(e)}
}
pub async fn status(request:Request)->Response{let Some(i)=input(&request,true)else{return failed(Error::Forbidden)};match crate::persistence::dao::jeda_hentikan_pengeringan::status(&i).await{Ok(v)=>answer(StatusCode::OK,v),Err(e)=>failed(e)}}
