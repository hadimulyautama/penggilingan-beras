//! Server-owned SQL identifier, never request identity or an authorization grant.
use crate::business::services::ticket_thresholds::Fault;
#[derive(Clone,Debug,PartialEq,Eq)]pub struct OwnedSchema(String);
impl OwnedSchema{
 pub fn from_official_owned_name(name:String)->Result<Self,Fault>{
  let b=name.as_bytes();
  if b.is_empty()||b.len()>63||!b[0].is_ascii_lowercase()
   ||!b.iter().all(|c|c.is_ascii_lowercase()||c.is_ascii_digit()||*c==b'_'){return Err(Fault::Scope)}
  Ok(Self(name))
 }
 pub fn as_str(&self)->&str{&self.0}
 pub fn quoted(&self)->String{format!("\"{}\"",self.0)}
}
