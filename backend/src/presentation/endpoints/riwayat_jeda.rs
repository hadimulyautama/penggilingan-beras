use laravel::prelude::*;
use base64::{Engine,engine::general_purpose::URL_SAFE_NO_PAD};
use serde::Deserialize;
use sha2::{Digest,Sha256};
use crate::business::{services::riwayat_jeda::Input,use_cases::riwayat_jeda::Error};
#[derive(Deserialize,laravel::validation::Validate)]
#[serde(deny_unknown_fields)]
struct Envelope {payload:String}
fn gagal(status:StatusCode)->Response{(status,[("cache-control","private, no-store")],Json(serde_json::json!({"detail":if status==StatusCode::FORBIDDEN{"Riwayat jeda tidak tersedia untuk konteks ini."}else{"Riwayat jeda belum dapat dibaca."}}))).into_response()}
pub async fn baca(request:Request)->Response {baca_jenis(request,false,false).await}
pub async fn baca_sosoh(request:Request)->Response {baca_jenis(request,true,false).await}
pub async fn baca_rest_giling(request:Request)->Response {baca_jenis(request,false,true).await}
pub async fn baca_rest_sosoh(request:Request)->Response {baca_jenis(request,true,true).await}
async fn baca_jenis(request:Request,sosoh:bool,rest:bool)->Response {
 let (prefix,ability)=if rest&&sosoh {("/riwayat-sosoh/","riwayat-jeda-sosoh-rest:baca")}else if rest {("/riwayat-giling/","riwayat-jeda-rest:baca")}else if sosoh {("/riwayat-sosoh/","riwayat-jeda-sosoh:baca")}else{("/riwayat-giling/","riwayat-jeda:baca")};
 let Some(proof)=request.header("x-reader-proof") else{return gagal(StatusCode::FORBIDDEN)};
 let Ok(body)=request.json::<Envelope>() else{return gagal(StatusCode::FORBIDDEN)};
 if body.payload.len()>65536{return gagal(StatusCode::FORBIDDEN)}
 let Some(input)=URL_SAFE_NO_PAD.decode(&body.payload).ok().and_then(|v|serde_json::from_slice::<Input>(&v).ok()) else{return gagal(StatusCode::FORBIDDEN)};
 let purpose=if rest {"jeda-rest-v1"} else {"jeda-v1"};
 let path=format!("{prefix}{}#{purpose}:{:x}",input.process_id,Sha256::digest(body.payload.as_bytes()));
 if !crate::presentation::middleware::bukti::izinkan(&request,&path,ability){return gagal(StatusCode::FORBIDDEN)}
 let actor=URL_SAFE_NO_PAD.decode(proof).ok().and_then(|v|serde_json::from_slice::<serde_json::Value>(&v).ok()).and_then(|v|v["actor"].as_i64());
 if actor!=Some(input.actor){return gagal(StatusCode::FORBIDDEN)}
 let data=if rest&&sosoh {crate::presentation::controllers::riwayat_jeda::baca(&crate::persistence::repositories::riwayat_jeda::PostgresRestSosoh,&input).await}
          else if rest {crate::presentation::controllers::riwayat_jeda::baca(&crate::persistence::repositories::riwayat_jeda::PostgresRestGiling,&input).await}
          else if sosoh {crate::presentation::controllers::riwayat_jeda::baca(&crate::persistence::repositories::riwayat_jeda::PostgresSosoh,&input).await}
          else {crate::presentation::controllers::riwayat_jeda::baca(&crate::persistence::repositories::riwayat_jeda::Postgres,&input).await};
 match data{
  Ok(data)=>(StatusCode::OK,[("cache-control","private, no-store")],Json(data)).into_response(),
  Err(Error::Forbidden)=>gagal(StatusCode::FORBIDDEN),Err(Error::Unavailable)=>gagal(StatusCode::SERVICE_UNAVAILABLE),
 }
}
