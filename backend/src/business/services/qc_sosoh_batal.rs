//! Cancellation metadata only; immutable sample and lab values remain.
use serde::Deserialize;
use crate::business::services::jeda_kondisi::Actor;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Input{pub auth:Actor,pub sampel_id:i64,pub alasan:String}
#[derive(Debug)]
pub enum Error{Forbidden,Bad(String),Conflict(String),Unavailable}
pub fn reason(i:&Input)->Result<String,Error>{
 if i.sampel_id<=0||i.auth.actor<=0||i.auth.account_id<=0||i.auth.session_version<=0||!i.auth.admin||!matches!(i.auth.base_role.as_str(),"admin"|"superadmin"){return Err(Error::Forbidden)}
 let v=crate::business::services::jeda_kondisi::trim(&i.alasan);
 if v.is_empty()||v.chars().count()>500{return Err(Error::Bad("Isi alasan pembatalan, maksimal 500 karakter.".into()))}Ok(v.into())
}
