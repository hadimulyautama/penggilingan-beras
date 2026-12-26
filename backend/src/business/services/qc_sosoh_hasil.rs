//! Complete one immutable sample's result, never its identity or material balance.
use serde::Deserialize;
use crate::business::services::jeda_kondisi::Actor;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Input{pub auth:Actor,pub sampel_id:i64,pub angka:[Option<String>;5],pub catatan:Option<String>}
#[derive(Debug)]
pub enum Error{Forbidden,Bad(String),Conflict(String),Unavailable}
pub const FIELDS:[&str;5]=["kadar_air","broken_persen","md","transparant","whiteness"];
pub const LABELS:[&str;5]=["Kadar air","Broken","MD","Transparant","Whiteness"];
pub fn note(i:&Input)->Result<Option<String>,Error>{
 let s=crate::business::services::jeda_kondisi::trim(i.catatan.as_deref().unwrap_or(""));
 if s.chars().count()>500{return Err(Error::Bad("Catatan lab maksimal 500 karakter.".into()))}
 Ok(if s.is_empty(){None}else{Some(s.into())})
}
pub fn basic(i:&Input)->Result<(),Error>{
 if i.sampel_id<=0||i.auth.actor<=0||i.auth.account_id<=0||i.auth.session_version<=0||!i.auth.admin||!matches!(i.auth.base_role.as_str(),"admin"|"superadmin"){return Err(Error::Forbidden)}
 for (n,s) in i.angka.iter().enumerate(){if let Some(s)=s{
  if s.len()>120||s.is_empty()||!s.chars().all(|c|c.is_ascii_digit()||matches!(c,'+'|'-'|'.'|'e'|'E'))||!s.parse::<f64>().is_ok_and(|v|v.is_finite()) {return Err(Error::Bad(format!("{} harus berupa angka.",LABELS[n])))}
 }}
 note(i)?;Ok(())
}
