//! Endpoint privat. Browser tidak dapat memasok snapshot izin tanpa HMAC native.
use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD};
use laravel::prelude::*;
use serde::Deserialize;
use sha2::{Digest,Sha256};
use crate::business::services::riwayat_navigasi::{Kapabilitas,Keputusan};


#[derive(Deserialize, laravel::validation::Validate)]
#[serde(deny_unknown_fields)]
struct Transport { payload: String }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Cap { portal: bool, admin: bool, g1: bool, g2: bool }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Payload {
    entry_path:String, actor:i64, account_id:i64, session_version:i64,
    capability:Cap, pairs:Vec<(String,String)>,
}
fn gagal(status:StatusCode,detail:&str)->Response {
    (status,[("cache-control","private, no-store")],Json(serde_json::json!({"detail":detail}))).into_response()
}
pub async fn masuk(request:Request)->Response {
    let Some(proof)=request.header("x-reader-proof") else {return gagal(StatusCode::FORBIDDEN,"Bukti aktor tidak sah.");};
    if request.header("x-reader-signature").is_none() {return gagal(StatusCode::FORBIDDEN,"Bukti aktor tidak sah.");}
    let Ok(body)=request.json::<Transport>() else {return gagal(StatusCode::FORBIDDEN,"Bukti aktor tidak sah.");};
    if body.payload.len()>65536 {return gagal(StatusCode::FORBIDDEN,"Bukti aktor tidak sah.");}
    let Ok(raw)=URL_SAFE_NO_PAD.decode(&body.payload) else {return gagal(StatusCode::FORBIDDEN,"Bukti aktor tidak sah.");};
    let Ok(p)=serde_json::from_slice::<Payload>(&raw) else {return gagal(StatusCode::FORBIDDEN,"Bukti aktor tidak sah.");};
    if !["/riwayat","/laporan-riwayat"].contains(&p.entry_path.as_str())
        || p.capability.portal || !(1..=2147483647).contains(&p.actor)
        || !(1..=2147483647).contains(&p.account_id)
        || !(1..=2147483647).contains(&p.session_version) {
        return gagal(StatusCode::FORBIDDEN,"Bukti aktor tidak sah.");
    }
    let path=format!("{}#riwayat-v1:{:x}",p.entry_path,Sha256::digest(body.payload.as_bytes()));
    if !crate::presentation::middleware::bukti::izinkan(&request,&path,"riwayat-navigasi:baca") {
        return gagal(StatusCode::FORBIDDEN,"Bukti aktor tidak sah.");
    }
    // Setelah MAC sah, cocokkan identitas aktor proof dengan relasi account payload.
    let actor=URL_SAFE_NO_PAD.decode(proof).ok()
        .and_then(|v|serde_json::from_slice::<serde_json::Value>(&v).ok())
        .and_then(|v|v["actor"].as_i64());
    if actor!=Some(p.actor) {return gagal(StatusCode::FORBIDDEN,"Bukti aktor tidak sah.");}
    let cap=Kapabilitas{portal:false,admin:p.capability.admin,g1:p.capability.g1,g2:p.capability.g2};
    let repo=crate::persistence::repositories::riwayat_navigasi::AkunPostgres;
    match crate::presentation::controllers::riwayat_navigasi::masuk_http(&repo,p.account_id,p.actor,p.session_version,cap,&p.pairs).await {
        Keputusan::Alihkan(location)=>(StatusCode::SEE_OTHER,[("location",location),("cache-control","private, no-store".into())]).into_response(),
        Keputusan::Tolak{status,detail}=>gagal(StatusCode::from_u16(status).expect("status tetap"),detail),
    }
}
