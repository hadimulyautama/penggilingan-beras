//! Satu pembacaan daftar QC, tanpa writer/penilaian QC atau pool baru.
use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD};
use laravel::{db::{self,sqlx::{self,Postgres,Row}},prelude::*};
use serde::{Deserialize,Serialize};
use serde_json::Value;
use sha2::{Digest,Sha256};
use std::collections::HashSet;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Parameter {jenis:String,page:i64,size:i64,cari:String,all:bool,warehouses:Vec<i32>,source:String}
#[derive(Serialize)]
struct Data {contract:u8,jenis:String,page:i64,size:i64,total:i64,identities:Vec<Value>,rows:Vec<Value>,owners:Vec<Value>,direct:Vec<Value>,lots:Vec<Value>}
fn error()->laravel::Error {laravel::Error::msg("Kontrak daftar QC tidak sesuai")}
fn definition()->Value {serde_json::from_str(include_str!("qc_sql.json")).expect("SQL build wajib valid")}
fn validate(p:&Parameter,defs:&Value)->bool {
    defs["kinds"].get(&p.jenis).is_some() && p.page>0 && [10,20,50,100].contains(&p.size)
    && p.cari.chars().count()<=120 && p.warehouses.len()<=1024
    && p.warehouses.iter().all(|id| *id>0)
    && p.warehouses.iter().collect::<HashSet<_>>().len()==p.warehouses.len()
    && (!p.all || p.warehouses.is_empty()) && defs["source_sha256"].as_str()==Some(p.source.as_str())
}
async fn simple(sql:&str,ids:&[i32])->laravel::Result<Vec<Value>> {
    let conn=db::default_connection_for::<Postgres>()?;
    conn.query(sqlx::AssertSqlSafe(sql.to_owned())).bind(ids.to_vec()).select().await?
        .into_iter().map(|r|r.try_get("data").map_err(Into::into)).collect()
}
async fn read(p:Parameter)->laravel::Result<Data> {
    let defs=definition();if !validate(&p,&defs){return Err(error());}
    let queries=defs["kinds"][&p.jenis].clone();
    db::transaction(async |_| {
        let conn=db::default_connection_for::<Postgres>()?;
        conn.query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY").statement().await?;
        conn.query("SET LOCAL TIME ZONE 'UTC'").statement().await?;
        crate::persistence::dao::ruang::pastikan_ruang().await?;
        let pattern=if p.cari.is_empty(){None}else{Some(format!("%{}%",p.cari.replace('\\',"\\\\").replace('%',"\\%").replace('_',"\\_")))};
        let total:i64=conn.query(sqlx::AssertSqlSafe(queries["count"].as_str().ok_or_else(error)?.to_owned()))
            .bind(p.all).bind(p.warehouses.clone()).bind(pattern.clone()).scalar().await?.ok_or_else(error)?;
        if total<0{return Err(error());}
        let pages=std::cmp::max(1,(total+p.size-1)/p.size);let page=p.page.min(pages);
        let ids=conn.query(sqlx::AssertSqlSafe(queries["page"].as_str().ok_or_else(error)?.to_owned()))
            .bind(p.all).bind(p.warehouses.clone()).bind(pattern).bind(p.size).bind((page-1)*p.size).select().await?;
        let identities:Vec<Value>=ids.into_iter().map(|r|r.try_get("data").map_err(Into::into)).collect::<laravel::Result<_>>()?;
        let selected:Vec<i32>=identities.iter().map(|v|v["id"].as_i64().and_then(|n|i32::try_from(n).ok()).ok_or_else(error)).collect::<laravel::Result<_>>()?;
        let mut result=Data{contract:1,jenis:p.jenis,page,size:p.size,total,identities,rows:vec![],owners:vec![],direct:vec![],lots:vec![]};
        if !selected.is_empty(){
            result.rows=conn.query(sqlx::AssertSqlSafe(queries["rows"].as_str().ok_or_else(error)?.to_owned()))
                .bind(p.all).bind(p.warehouses).bind(selected.clone()).select().await?
                .into_iter().map(|r|r.try_get("data").map_err(Into::into)).collect::<laravel::Result<_>>()?;
            if let Some(sql)=queries["owners"].as_str(){result.owners=simple(sql,&selected).await?;}
            if let Some(sql)=queries["direct"].as_str(){result.direct=simple(sql,&selected).await?;}
            if let Some(sql)=queries["lots"].as_str(){result.lots=simple(sql,&selected).await?;}
        }
        Ok(result)
    }).await
}
fn failed(status:StatusCode)->Response {(status,[("cache-control","no-store")],Json(serde_json::json!({"detail":"Daftar QC memakai pembaca kanonis."}))).into_response()}
pub async fn index(request:Request)->Response {
    let encoded=request.header("x-reader-params").unwrap_or("");
    if encoded.len()>16384{return failed(StatusCode::FORBIDDEN);}
    let p:Parameter=match URL_SAFE_NO_PAD.decode(encoded).ok().and_then(|v|serde_json::from_slice(&v).ok()){Some(p)=>p,None=>return failed(StatusCode::FORBIDDEN)};
    if !validate(&p,&definition()){return failed(StatusCode::FORBIDDEN);}
    let path=format!("/riwayat-qc/{}?baca={:x}",p.jenis,Sha256::digest(encoded.as_bytes()));
    if !crate::presentation::middleware::bukti::izinkan(&request,&path,"qc-daftar:baca"){return failed(StatusCode::FORBIDDEN);}
    match tokio::time::timeout(std::time::Duration::from_secs(3),read(p)).await {
        Ok(Ok(data))=>(StatusCode::OK,[("cache-control","no-store")],Json(data)).into_response(),
        _=>failed(StatusCode::SERVICE_UNAVAILABLE),
    }
}
pub async fn readiness(request:Request)->Response {
    if !crate::presentation::middleware::bukti::instansi(&request){return failed(StatusCode::FORBIDDEN);}
    let result=db::transaction(async |_| {
        db::query!("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY").statement().await?;
        crate::persistence::dao::ruang::pastikan_ruang().await?;
        let ro=db::query!("SHOW transaction_read_only").scalar::<String>().await?;
        let iso=db::query!("SHOW transaction_isolation").scalar::<String>().await?;
        if ro.as_deref()!=Some("on") || iso.as_deref()!=Some("repeatable read"){return Err(error());}Ok(())
    });
    match tokio::time::timeout(std::time::Duration::from_secs(3),result).await {
        Ok(Ok(()))=>(StatusCode::OK,Json(serde_json::json!({"reader":"padiflow-laravel-rust-qc","read_only":true,"isolation":"repeatable read","pool_max":2,"contract":1}))).into_response(),
        _=>failed(StatusCode::SERVICE_UNAVAILABLE),
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn sizes_and_scope_are_bounded(){
        let defs=definition();let mut p=Parameter{jenis:"gabah-basah".into(),page:1,size:20,cari:"%_\\é".into(),all:false,warehouses:vec![1],source:defs["source_sha256"].as_str().unwrap().into()};
        assert!(validate(&p,&defs));p.size=0;assert!(!validate(&p,&defs));p.size=100;p.warehouses.push(1);assert!(!validate(&p,&defs));p.warehouses=vec![];p.all=true;assert!(validate(&p,&defs));p.source="wrong".into();assert!(!validate(&p,&defs));
    }
}
