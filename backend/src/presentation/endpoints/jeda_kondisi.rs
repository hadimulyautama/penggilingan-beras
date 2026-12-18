use laravel::{prelude::*,db};
use base64::{Engine,engine::general_purpose::URL_SAFE_NO_PAD};
use serde::Deserialize;
use sha2::{Digest,Sha256};
use crate::business::{Input,StatusInput,Error};
#[derive(Deserialize,laravel::validation::Validate)]
#[serde(deny_unknown_fields)]
struct Envelope{payload:String}
fn answer(status:StatusCode,value:serde_json::Value)->Response{
 (status,[("cache-control","private, no-store"),("x-padiflow-writer","laravel-rust/0.2.0;jeda-kondisi-v1")],Json(value)).into_response()
}
fn failed(error:Error)->Response{match error{
 Error::Forbidden=>answer(StatusCode::FORBIDDEN,serde_json::json!({"detail":"Akses tidak tersedia."})),
 Error::Conflict(detail)=>answer(StatusCode::CONFLICT,serde_json::json!({"detail":detail})),
 Error::Unavailable=>answer(StatusCode::SERVICE_UNAVAILABLE,serde_json::json!({"detail":"Status penyimpanan belum dapat dipastikan. Baca status dengan kunci yang sama; jangan membuat kiriman pengganti."})),
}}
fn payload(request:&Request,purpose:&str)->Option<Vec<u8>>{
 let body=request.json::<Envelope>().ok()?;
 let path=format!("/jeda-kondisi/giling#{purpose}:{:x}",Sha256::digest(body.payload.as_bytes()));
 if !crate::pelanggan::izinkan(request,&path,if purpose=="status-v1"{"jeda-kondisi:status"}else{"jeda-kondisi:simpan"}){return None}
 URL_SAFE_NO_PAD.decode(body.payload).ok()
}
fn actor(request:&Request)->Option<i64>{
 URL_SAFE_NO_PAD.decode(request.header("x-reader-proof")?).ok().and_then(|v|serde_json::from_slice::<serde_json::Value>(&v).ok()).and_then(|v|v["actor"].as_i64())
}
pub async fn simpan(request:Request)->Response{
 let Some(raw)=payload(&request,"simpan-v1")else{return failed(Error::Forbidden)};
 let Ok(input)=serde_json::from_slice::<Input>(&raw)else{return failed(Error::Forbidden)};
 if actor(&request)!=Some(input.auth.actor){return failed(Error::Forbidden)}
 match crate::persistence::simpan(&input).await{
  Ok(hasil)=>answer(StatusCode::OK,serde_json::json!({"ok":true,"pesan":"Kondisi jeda diperbarui. Mesin tetap dijeda; riwayat penyebab sebelumnya tersimpan.","hasil":hasil})),
  Err(e)=>failed(e),
 }
}
pub async fn status(request:Request)->Response{
 let Some(raw)=payload(&request,"status-v1")else{return failed(Error::Forbidden)};
 let Ok(input)=serde_json::from_slice::<StatusInput>(&raw)else{return failed(Error::Forbidden)};
 if actor(&request)!=Some(input.auth.actor){return failed(Error::Forbidden)}
 match crate::persistence::status(&input).await{Ok(v)=>answer(StatusCode::OK,v),Err(e)=>failed(e)}
}
pub async fn readiness(request:Request)->Response{
 if !crate::pelanggan::instansi(&request){return failed(Error::Forbidden)}
 let result:laravel::Result<()>=db::transaction(async |_|{
  crate::pelanggan::pastikan_ruang().await?;
  let row=db::query!("SELECT current_setting('transaction_read_only')").scalar::<String>().await?;
  if row.as_deref()!=Some("off"){return Err(laravel::Error::msg("Writer pool is not writable"))}
  Ok(())
 }).await;
 match result{Ok(_)=>answer(StatusCode::OK,serde_json::json!({"instance":request.header("x-reader-instance"),"database":"write-ready","framework":"laravel-rust/0.2.0","contract":"jeda-kondisi-v1"})),Err(_)=>failed(Error::Unavailable)}
}
