//! One request identity, one QC operation; no stock or drying completion.
use serde::Deserialize;
use crate::business::services::jeda_kondisi::Actor;
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Input { pub auth:Actor, pub kunci:String, pub permintaan:String }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Command {pub aksi:String,pub kode:String,pub air1:Option<String>,pub air2:Option<String>,pub biji:Option<String>,pub densiti:Option<String>,pub alasan:String,pub dasar:String}
#[derive(Debug)]
pub enum Error {Forbidden,Bad(String),Conflict(String),Unavailable}
pub fn command(i:&Input)->Result<Command,Error>{
 if i.auth.actor<=0||i.auth.account_id<=0||i.auth.session_version<=0||!matches!(i.auth.base_role.as_str(),"admin"|"superadmin"|"operator"){return Err(Error::Forbidden)}
 if i.auth.admin&&!matches!(i.auth.base_role.as_str(),"admin"|"superadmin"){return Err(Error::Forbidden)}
 if i.kunci.is_empty()||i.kunci.len()>64||!i.kunci.bytes().all(|c|c.is_ascii_alphanumeric()||b"-_".contains(&c)){return Err(Error::Bad("Kunci kiriman QC tidak valid.".into()))}
 let c:Command=serde_json::from_str(&i.permintaan).map_err(|_|Error::Bad("Kiriman QC tidak valid.".into()))?;
 if !matches!(c.aksi.as_str(),"catat"|"tutup")||c.kode.is_empty(){return Err(Error::Bad("Kiriman QC tidak valid.".into()))} Ok(c)
}
pub fn moisture(c:&Command)->Result<(f64,f64),Error>{
 let parse=|v:&Option<String>|v.as_ref().and_then(|s|s.parse::<f64>().ok()).ok_or_else(||Error::Bad("Dua pembacaan kadar air wajib diisi.".into()));
 let a=parse(&c.air1)?; let b=parse(&c.air2)?;
 if !(0.0..=100.0).contains(&a)||!(0.0..=100.0).contains(&b){return Err(Error::Bad("Kadar air harus antara 0–100%.".into()))}
 if !matches!(c.biji.as_deref(),Some("hampir_tidak_ada"|"sedikit"|"sedang"|"banyak")){return Err(Error::Bad("Pilih kondisi biji hijau.".into()))}
 if !matches!(c.densiti.as_deref(),Some("padat"|"sedang"|"empuk")){return Err(Error::Bad("Pilih densiti gabah.".into()))} Ok((a,b))
}
pub fn mean(values:&[(f64,f64)])->f64 {let mut total=0.0;for (a,b) in values {total+=a;total+=b;}total/((values.len()*2) as f64)}
/// Exact finite IEEE-754 value as decimal, matching asyncpg Decimal(float).
/// Shortest display text would change Numeric(5,2) ties such as 1.005/2.675.
pub fn native_decimal(v:f64)->String {
 assert!(v.is_finite() && (0.0..=100.0).contains(&v));
 if v==0.0{return "0".into()}
 let bits=v.to_bits();let exponent=((bits>>52)&0x7ff) as i32;
 let mantissa=if exponent==0{bits&((1u64<<52)-1)}else{(1u64<<52)|(bits&((1u64<<52)-1))};
 let power=if exponent==0{-1074}else{exponent-1023-52};
 let mut digits:Vec<u8>=mantissa.to_string().bytes().rev().map(|b|b-b'0').collect();
 let multiplier=if power<0{5}else{2};
 for _ in 0..power.unsigned_abs(){let mut carry=0u16;for digit in &mut digits{let n=u16::from(*digit)*multiplier+carry;*digit=(n%10) as u8;carry=n/10;}while carry>0{digits.push((carry%10) as u8);carry/=10;}}
 let raw:String=digits.iter().rev().map(|n|char::from(b'0'+*n)).collect();
 if power>=0{return raw}
 let scale=(-power) as usize;
 let mut out=if raw.len()<=scale{format!("0.{}{}","0".repeat(scale-raw.len()),raw)}else{format!("{}.{}",&raw[..raw.len()-scale],&raw[raw.len()-scale..])};
 while out.ends_with('0'){out.pop();}if out.ends_with('.'){out.pop();}out
}
#[cfg(test)]mod tests{
 use super::*;
 #[test]fn decimal_matches_python311_decimal_float(){
  assert_eq!(native_decimal(1.005),"1.00499999999999989341858963598497211933135986328125");
  assert_eq!(native_decimal(2.675),"2.67499999999999982236431605997495353221893310546875");
  assert_eq!(native_decimal(100.0),"100");assert_eq!(native_decimal(-0.0),"0");
  assert_eq!(native_decimal(0.5),"0.5");
 }
}
