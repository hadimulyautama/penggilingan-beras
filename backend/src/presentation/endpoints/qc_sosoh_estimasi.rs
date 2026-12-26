//! Read-only projection of a complete authorized snapshot, at the caller's cutoff.
//! No database connection, mutation, or identity accepted from browser input.
use laravel::prelude::*;
use base64::{Engine,engine::general_purpose::URL_SAFE_NO_PAD};
use serde::Deserialize;
use sha2::{Digest,Sha256};
use crate::business::services::qc_sosoh_estimasi::{self as qc_estimate_business,Input};
static SLOT:tokio::sync::Semaphore=tokio::sync::Semaphore::const_new(1);
#[derive(Deserialize,laravel::validation::Validate)]
#[serde(deny_unknown_fields)]
struct Envelope{payload:String}
fn answer(status:StatusCode,value:serde_json::Value)->Response{
 (status,[("cache-control","private, no-store"),("x-padiflow-qc-estimate-reader","laravel-rust/0.2.0;qc-sosoh-estimasi-v1")],Json(value)).into_response()
}
fn failed(status:StatusCode)->Response{answer(status,serde_json::json!({"detail":"Estimasi QC memakai perhitungan kanonis."}))}
pub async fn index(request:Request)->Response{
 let Ok(body)=request.json::<Envelope>()else{return failed(StatusCode::BAD_REQUEST)};
 if body.payload.len()>1_400_000{return failed(StatusCode::PAYLOAD_TOO_LARGE)}
 let fingerprint=format!("{:x}",Sha256::digest(body.payload.as_bytes()));
 let path=format!("/qc-sosoh/estimasi#baca-v1:{fingerprint}");
 if !crate::presentation::middleware::bukti::izinkan(&request,&path,"qc-sosoh-estimasi:baca"){return failed(StatusCode::FORBIDDEN)}
 let Some(input)=URL_SAFE_NO_PAD.decode(body.payload).ok().filter(|r|r.len()<=1_048_576).and_then(|r|serde_json::from_slice::<Input>(&r).ok())else{return failed(StatusCode::BAD_REQUEST)};
 let Ok(permit)=SLOT.try_acquire()else{return failed(StatusCode::SERVICE_UNAVAILABLE)};
 let (id,kode,cutoff)=(input.process_id,input.kode.clone(),input.sampai.clone());
 // The static permit is owned by the blocking closure, including after timeout.
 // A timed-out calculation cannot accumulate behind new requests.
 let task=tokio::task::spawn_blocking(move||{let _permit=permit;qc_estimate_business::calculate(input)});
 match tokio::time::timeout(std::time::Duration::from_secs(3),task).await{
  Ok(Ok(Ok(projection)))=>answer(StatusCode::OK,serde_json::json!({"contract":1,"source":qc_estimate_business::SOURCE,"process_id":id,"kode":kode,"sampai":cutoff,"input_fingerprint":fingerprint,"projection":projection})),
  Ok(Ok(Err(qc_estimate_business::Error::Invalid)))=>failed(StatusCode::UNPROCESSABLE_ENTITY),
  _=>failed(StatusCode::SERVICE_UNAVAILABLE),
 }
}
