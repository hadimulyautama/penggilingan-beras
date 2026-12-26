use laravel::prelude::*;
use base64::{Engine,engine::general_purpose::URL_SAFE_NO_PAD};
use serde::Deserialize;
use sha2::{Digest,Sha256};
use crate::business::{services::riwayat_jeda::Input,use_cases::riwayat_jeda::Error};
#[derive(Deserialize,laravel::validation::Validate)]
#[serde(deny_unknown_fields)]
struct Envelope {payload:String}
fn gagal(status:StatusCode)->Response{(status,[("cache-control","private, no-store")],Json(serde_json::json!({"detail":if status==StatusCode::FORBIDDEN{"Riwayat jeda tidak tersedia untuk konteks ini."}else{"Riwayat jeda belum dapat dibaca."}}))).into_response()}
pub async fn baca(request:Request)->Response {baca_jenis(request,false).await}
pub async fn baca_rest(request:Request)->Response {baca_jenis(request,true).await}
async fn baca_jenis(request:Request,rest:bool)->Response {
 let (prefix,ability)=("/riwayat-pengeringan/",if rest {"riwayat-jeda-pengeringan-rest:baca"}else{"riwayat-jeda-pengeringan:baca"});
 let Some(proof)=request.header("x-reader-proof") else{return gagal(StatusCode::FORBIDDEN)};
 let Ok(body)=request.json::<Envelope>() else{return gagal(StatusCode::FORBIDDEN)};
 if body.payload.len()>65536{return gagal(StatusCode::FORBIDDEN)}
 let Some(input)=URL_SAFE_NO_PAD.decode(&body.payload).ok().and_then(|v|serde_json::from_slice::<Input>(&v).ok()) else{return gagal(StatusCode::FORBIDDEN)};
 let purpose=if rest {"jeda-rest-v1"} else {"jeda-v1"};
 let path=format!("{prefix}{}#{purpose}:{:x}",input.process_id,Sha256::digest(body.payload.as_bytes()));
 if !crate::presentation::middleware::bukti::izinkan(&request,&path,ability){return gagal(StatusCode::FORBIDDEN)}
 let actor=URL_SAFE_NO_PAD.decode(proof).ok().and_then(|v|serde_json::from_slice::<serde_json::Value>(&v).ok()).and_then(|v|v["actor"].as_i64());
 if actor!=Some(input.actor){return gagal(StatusCode::FORBIDDEN)}
 let data=crate::presentation::controllers::riwayat_jeda::baca(&crate::persistence::repositories::riwayat_jeda_pengeringan::PostgresPengeringan,&input).await;
 match data{
  Ok(data)=>(StatusCode::OK,[("cache-control","private, no-store")],Json(data)).into_response(),
  Err(Error::Forbidden)=>gagal(StatusCode::FORBIDDEN),Err(Error::Unavailable)=>gagal(StatusCode::SERVICE_UNAVAILABLE),
 }
}
