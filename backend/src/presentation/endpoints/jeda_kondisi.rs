use laravel::{prelude::*,db};
use base64::{Engine,engine::general_purpose::URL_SAFE_NO_PAD};
use serde::Deserialize;
use sha2::{Digest,Sha256};
use crate::business::services::jeda_kondisi::{Input,StatusInput,Error,Kind};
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
fn payload(request:&Request,purpose:&str,kind:Kind)->Option<Vec<u8>>{
 let body=request.json::<Envelope>().ok()?;
 let path=format!("/jeda-kondisi/{}#{purpose}:{:x}",kind.wire(),Sha256::digest(body.payload.as_bytes()));
 if !crate::presentation::middleware::bukti::izinkan(request,&path,if purpose=="status-v1"{"jeda-kondisi:status"}else{"jeda-kondisi:simpan"}){return None}
 URL_SAFE_NO_PAD.decode(body.payload).ok()
}
fn actor(request:&Request)->Option<i64>{
 URL_SAFE_NO_PAD.decode(request.header("x-reader-proof")?).ok().and_then(|v|serde_json::from_slice::<serde_json::Value>(&v).ok()).and_then(|v|v["actor"].as_i64())
}
pub async fn simpan(request:Request)->Response{write(request,Kind::Giling).await}
pub async fn simpan_penyosohan(request:Request)->Response{write(request,Kind::Penyosohan).await}
pub async fn simpan_pengeringan(request:Request)->Response{write(request,Kind::Pengeringan).await}
async fn write(request:Request,kind:Kind)->Response{
 let Some(raw)=payload(&request,"simpan-v1",kind)else{return failed(Error::Forbidden)};
 let Ok(input)=serde_json::from_slice::<Input>(&raw)else{return failed(Error::Forbidden)};
 if actor(&request)!=Some(input.auth.actor){return failed(Error::Forbidden)}
 match crate::persistence::dao::jeda_kondisi::simpan(kind,&input).await{
  Ok(hasil)=>answer(StatusCode::OK,serde_json::json!({"ok":true,"pesan":"Kondisi jeda diperbarui. Mesin tetap dijeda; riwayat penyebab sebelumnya tersimpan.","hasil":hasil})),
  Err(e)=>failed(e),
 }
}
pub async fn status(request:Request)->Response{read_status(request,Kind::Giling).await}
pub async fn status_penyosohan(request:Request)->Response{read_status(request,Kind::Penyosohan).await}
pub async fn status_pengeringan(request:Request)->Response{read_status(request,Kind::Pengeringan).await}
async fn read_status(request:Request,kind:Kind)->Response{
 let Some(raw)=payload(&request,"status-v1",kind)else{return failed(Error::Forbidden)};
 let Ok(input)=serde_json::from_slice::<StatusInput>(&raw)else{return failed(Error::Forbidden)};
 if actor(&request)!=Some(input.auth.actor){return failed(Error::Forbidden)}
 match crate::persistence::dao::jeda_kondisi::status(kind,&input).await{Ok(v)=>answer(StatusCode::OK,v),Err(e)=>failed(e)}
}
pub async fn readiness(request:Request)->Response{
 if !crate::presentation::middleware::bukti::instansi(&request){return failed(Error::Forbidden)}
 let result:laravel::Result<(bool,bool)>=db::transaction(async |_|{
  crate::persistence::dao::ruang::pastikan_ruang().await?;
  let row=db::query!("SELECT current_setting('transaction_read_only')").scalar::<String>().await?;
  if row.as_deref()!=Some("off"){return Err(laravel::Error::msg("Writer pool is not writable"))}
  let row=db::query!("SELECT to_regclass('public.qc_gabah_kiriman') IS NOT NULL AS ready").scalar::<bool>().await?;
  let pk=db::query!("SELECT to_regclass('public.qc_pk_luar_kiriman') IS NOT NULL AS ready").scalar::<bool>().await?;
  Ok((row==Some(true),pk==Some(true)))
 }).await;
 match result{Ok((qc_gabah_ready,qc_pk_ready))=>answer(StatusCode::OK,serde_json::json!({"instance":request.header("x-reader-instance"),"database":"write-ready","framework":"laravel-rust/0.2.0","contract":"jeda-kondisi-v1","kondisi_jenis":["giling","penyosohan","pengeringan"],"hentikan_jenis":["giling","penyosohan","pengeringan"],"lanjutkan_jenis":["giling","penyosohan","pengeringan"],"qc_gabah_kering_write_v1":qc_gabah_ready,"qc_pk_luar_write_v1":qc_pk_ready,"qc_sosoh_hasil_v1":true,"qc_sosoh_sampel_v1":true,"qc_sosoh_batal_v1":true})),Err(_)=>failed(Error::Unavailable)}
}
