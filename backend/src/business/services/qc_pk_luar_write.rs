//! QC-only operation; never modifies batch physical weight, intake or price.
use serde::Deserialize;
use crate::business::services::jeda_kondisi::Actor;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Input {pub auth:Actor,pub kunci:String,pub permintaan:String,pub source:String}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Command {pub version:u8,pub kode:String,pub angka:[Option<String>;3],pub kualitatif:[String;3],pub catatan:Option<String>}
#[derive(Debug)]pub enum Error {Forbidden,Bad(String),Conflict(String),Unavailable}
pub const SOURCE:&str="4d8b6cdd704c4ae5081f0ec47e81fd6454edcb7a49a64bb0418e9230a24e8228";
pub const QUAL:[&str;5]=["bersih","sedikit","sedang","banyak","parah"];
pub fn command(i:&Input)->Result<Command,Error>{
 if i.auth.actor<=0||i.auth.account_id<=0||i.auth.session_version<=0||!i.auth.admin||!matches!(i.auth.base_role.as_str(),"admin"|"superadmin"){return Err(Error::Forbidden)}
 if i.source!=SOURCE{return Err(Error::Unavailable)}
 if i.kunci.is_empty()||i.kunci.len()>64||!i.kunci.bytes().all(|c|c.is_ascii_alphanumeric()||b"-_".contains(&c)){return Err(Error::Bad("Kunci kiriman QC tidak valid.".into()))}
 let c:Command=serde_json::from_str(&i.permintaan).map_err(|_|Error::Bad("Kiriman QC tidak valid.".into()))?;
 if c.version!=1||c.kode.trim().is_empty()||c.kualitatif.iter().any(|q|!QUAL.contains(&q.as_str()))||c.catatan.as_ref().is_some_and(|n|n.chars().count()>255){return Err(Error::Bad("Kiriman QC tidak valid.".into()))}
 for v in c.angka.iter().flatten(){let n=v.parse::<f64>().map_err(|_|Error::Bad("Persentase QC tidak valid.".into()))?;if !n.is_finite()||n<=0.0||n>100.0{return Err(Error::Bad("Persentase QC tidak valid.".into()))}}
 Ok(c)
}
pub fn decimal(v:&Option<String>)->Option<String>{v.as_ref().map(|s|crate::business::services::qc_gabah_kering_write::native_decimal(s.parse::<f64>().expect("validated")))}
/// PostgreSQL numeric AVG is exact to its emitted scale; no float conversion at category ties.
pub fn category(v:Option<String>)->Option<String>{
 let v=v?;let (whole,frac)=v.split_once('.').unwrap_or((&v,""));
 // Average of the fixed 0..4 scale is nonnegative. Compare only to exact half-integers.
 let n=whole.parse::<usize>().ok()?;if n>4{return None}
 let upper=frac.as_bytes().first().is_some_and(|c|*c>=b'5');Some(QUAL[(n+usize::from(upper)).min(4)].into())
}
#[cfg(test)]mod tests{use super::*;
 #[test]fn category_preserves_exact_half_and_missing(){assert_eq!(category(Some("1.49999999999999999999".into())),Some("sedikit".into()));assert_eq!(category(Some("1.50000000000000000000".into())),Some("sedang".into()));assert_eq!(category(Some("0.50000000000000000000".into())),Some("sedikit".into()));assert_eq!(category(None),None);assert_eq!(category(Some("4".into())),Some("parah".into()));}
}
