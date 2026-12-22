//! One-shot Laravel runtime; no HTTP listener, dotenv, or stock writer.
#![allow(dead_code)]
#[path="../return_out_local/business.rs"] mod business;
#[path="../return_out_local/ticket_thresholds.rs"] mod ticket_thresholds;
#[path="../threshold_settings/threshold_endpoint.rs"] mod threshold_endpoint;
#[path="../threshold_settings/threshold_postgres.rs"] mod threshold_postgres;
#[path="../threshold_settings/threshold_persistence.rs"] mod threshold_persistence;
#[path="../threshold_settings/threshold_resolution.rs"] mod threshold_resolution;
#[path="../threshold_settings/threshold_namespace.rs"] mod threshold_namespace;
#[path="../../../backend/src/persistence/dao/ticket_threshold_authority.rs"] mod threshold_authority;
#[path="../../../backend/src/presentation/endpoints/ticket_threshold_settings.rs"] mod presentation;
use std::{io::{self,Read},str::FromStr};
use laravel::{foundation::Application,config::{Env,database::{Database,ConnectionConfig}},db::sqlx::postgres::PgConnectOptions};
use serde_json::{json,Value};
async fn run(raw:&[u8])->laravel::Result<Value>{
 let input=serde_json::from_slice::<presentation::Input>(raw)?;
 let url=std::env::var("DATABASE_URL")?.replacen("postgresql+asyncpg://","postgresql://",1);
 let options=PgConnectOptions::from_str(&url)?.application_name("padiflow-threshold-settings");
 let app=Application::configure().replace_env(Env::default()).with_config(move|config,_|{
  let db=config.section_mut::<Database>();db.default="postgres".into();
  db.add_connection("postgres",ConnectionConfig::postgres(options).max_connections(1)
   .acquire_timeout(std::time::Duration::from_millis(1500))
   .initialize("SET statement_timeout='5000ms'")
   .initialize("SET lock_timeout='1500ms'")
   .initialize("SET idle_in_transaction_session_timeout='10000ms'"));
 }).try_create()?;
 app.boot().await?;
 Ok(app.scope(async||presentation::handle(input).await).await)
}
#[tokio::main]
async fn main(){
 let mut raw=Vec::new();let read=io::stdin().take(131073).read_to_end(&mut raw);
 let invalid=json!({"ok":false,"status":422,"message":"Kiriman pengaturan tidak sah.","data":null});
 let answer=if read.is_err()||raw.len()>131072{invalid}else{
  match run(&raw).await{Ok(v)=>v,Err(_)=>json!({"ok":false,"status":503,"message":"Hasil Simpan belum dapat dipastikan. Periksa status kiriman yang sama.","data":null})}
 };
 println!("{}",answer);
}
