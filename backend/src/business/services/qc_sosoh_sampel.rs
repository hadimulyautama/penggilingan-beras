//! One existing process, one immutable sample identity; no result or stock write.
use serde::Deserialize;
use crate::business::services::jeda_kondisi::Actor;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Input{pub auth:Actor,pub kode:String,pub jenis:String,pub waktu:String,pub kunci:String}
#[derive(Debug)]
pub enum Error{Forbidden,Bad(String),Conflict(String),Unavailable}
pub fn basic(i:&Input)->Result<(),Error>{
 if i.auth.actor<=0||i.auth.account_id<=0||i.auth.session_version<=0||!i.auth.admin||!matches!(i.auth.base_role.as_str(),"admin"|"superadmin"){return Err(Error::Forbidden)}
 if i.kunci.is_empty()||i.kunci.chars().count()>80{return Err(Error::Bad("Kunci pengiriman sampel tidak valid.".into()))}
 Ok(())
}
