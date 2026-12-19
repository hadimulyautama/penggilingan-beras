//! Aturan kondisi jeda yang sama dengan penulis lama, tanpa saldo/hasil/timbang.
use serde::{Deserialize,Serialize};
use serde_json::{Value,json};
use sha2::{Digest,Sha256};

#[derive(Clone,Copy,Debug,PartialEq)]
pub enum Kind {Giling,Penyosohan,Pengeringan}
impl Kind {
 pub fn wire(self)->&'static str {match self{Self::Giling=>"giling",Self::Penyosohan=>"penyosohan",Self::Pengeringan=>"pengeringan"}}
 pub fn title(self)->&'static str {match self{Self::Giling=>"Giling",Self::Penyosohan=>"Penyosohan",Self::Pengeringan=>"Pengeringan"}}
 pub fn closed(self,kode:&str)->String {match self{Self::Pengeringan=>format!("Pengeringan {kode} sudah tidak berjalan."),_=>format!("{} {kode} sudah ditutup.",self.title())}}
 pub fn warehouse(self)->&'static str {match self{Self::Giling|Self::Pengeringan=>"g1",Self::Penyosohan=>"g2"}}
}

#[derive(Clone,Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Actor {
 pub actor:i64,pub account_id:i64,pub session_version:i64,
 pub base_role:String,pub admin:bool,pub warehouse:Option<i64>,pub warehouse_filter:Option<i64>,
}
#[derive(Clone,Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Input {
 pub auth:Actor,pub kode:String,pub sebab:String,pub sebab_lain:Option<String>,
 pub waktu:Option<String>,pub alasan:String,pub catatan:String,
 pub dasar:String,pub kunci:String,pub zone:String,
}
pub type StatusInput = Input;
#[derive(Debug,Serialize)]
pub enum Error {Forbidden,Conflict(String),Unavailable}
#[derive(Serialize,Deserialize,Debug,PartialEq)]
pub struct Output {pub jenis:String,pub kode:String,pub sebab:String,pub kali:usize,pub tertahan_detik:Option<f64>}

pub fn trim(value:&str)->&str {value.trim_matches(|c:char|c.is_whitespace()||matches!(c,'\u{1c}'..='\u{1f}'))}
/// Python json.dumps default ASCII spelling, retained for old/new receipt replay.
pub fn legacy_json(v:&Value)->String {
 match v {
  Value::String(s)=>{
   let raw=serde_json::to_string(s).expect("string");
   let mut out=String::new();
   for c in raw.chars() {if (c as u32)>=127 {let mut b=[0u16;2];for unit in c.encode_utf16(&mut b){out.push_str(&format!("\\u{unit:04x}"));}}else{out.push(c)}}
   out
  },
  Value::Array(a)=>format!("[{}]",a.iter().map(legacy_json).collect::<Vec<_>>().join(", ")),
  Value::Object(a)=>format!("{{{}}}",a.iter().map(|(k,v)|format!("{}: {}",legacy_json(&json!(k)),legacy_json(v))).collect::<Vec<_>>().join(", ")),
  _=>v.to_string(),
 }
}
pub fn hash(v:&Value)->String {format!("{:x}",Sha256::digest(legacy_json(v).as_bytes()))}
pub fn fingerprint(i:&Input)->String {fingerprint_for(Kind::Giling,i)}
pub fn fingerprint_for(kind:Kind,i:&Input)->String {
 hash(&json!([kind.wire(),i.kode,"kondisi",i.sebab,i.sebab_lain,i.waktu,i.alasan,i.catatan]))
}
pub fn basic(i:&Input)->Result<(),Error>{
 if i.auth.actor<=0||i.auth.account_id<=0||i.auth.session_version<=0 {return Err(Error::Forbidden)}
 if i.kunci.is_empty()||i.kunci.chars().count()>64||i.dasar.is_empty(){return Err(Error::Conflict("Periksa keadaan jeda terbaru sebelum menyimpan.".into()))}
 Ok(())
}
pub fn cause(i:&Input,configured:&[String])->Result<String,Error>{
 let value=if i.sebab=="Lainnya" {
  let v=trim(i.sebab_lain.as_deref().unwrap_or(""));
  if v.is_empty(){return Err(Error::Conflict("Tulis sebabnya dulu bila memilih Lainnya.".into()))}v.to_owned()
 } else {
  if !configured.contains(&i.sebab){return Err(Error::Conflict("Pilih sebab yang sesuai jenis proses, atau pilih Lainnya.".into()))}i.sebab.clone()
 };
 if value.chars().count()>120{return Err(Error::Conflict("Sebab maksimal 120 karakter; gunakan catatan kondisi untuk rinciannya.".into()))}
 Ok(value)
}
pub struct Facts {
 pub future:bool,pub before_start:bool,pub after_finish:bool,pub before_last:bool,
 pub active:bool,pub current_cause:String,pub basis:String,
}
pub fn decide(i:&Input,f:&Facts,configured:&[String])->Result<String,Error>{
 if i.dasar!=f.basis{return Err(Error::Conflict("Keadaan jeda berubah sejak diperiksa. Periksa ulang sebelum menyimpan.".into()))}
 if f.future{return Err(Error::Conflict("Waktu kejadian tidak boleh di masa depan.".into()))}
 if f.before_start{return Err(Error::Conflict("Waktu kejadian tidak boleh sebelum proses dimulai.".into()))}
 if f.after_finish{return Err(Error::Conflict("Waktu kejadian melewati penyelesaian proses.".into()))}
 if i.waktu.is_some()&&trim(&i.alasan).is_empty(){return Err(Error::Conflict("Isi alasan keterlambatan pencatatan waktu aktual.".into()))}
 if !f.active{return Err(Error::Conflict("Proses tidak sedang dijeda. Periksa keadaan terbaru.".into()))}
 if f.before_last{return Err(Error::Conflict("Waktu kejadian mendahului kejadian jeda terakhir; urutkan catatannya.".into()))}
 let value=cause(i,configured)?;
 if value==f.current_cause&&trim(&i.catatan).is_empty(){return Err(Error::Conflict("Tuliskan perubahan kondisi atau pilih penyebab yang berubah.".into()))}
 Ok(value)
}
pub fn defaults()->Vec<String>{["Mesin giling rusak","Mesin pendukung rusak","Limbah produksi penuh","Listrik padam","Jam kerja habis"].into_iter().map(str::to_owned).collect()}

pub fn defaults_for(kind:Kind)->Vec<String>{match kind {
 Kind::Giling=>defaults(),
 Kind::Pengeringan=>["Listrik padam","Mesin dryer rusak","Mesin pendukung rusak","Bahan bakar habis","Jam kerja habis"].into_iter().map(str::to_owned).collect(),
 Kind::Penyosohan=>["Mesin sosoh rusak","Mesin pendukung rusak","Listrik padam","Jam kerja habis"].into_iter().map(str::to_owned).collect(),
}}

#[cfg(test)]
mod tests{
 use super::*;
 #[test]fn canonical_json_matches_python_ascii(){assert_eq!(legacy_json(&json!(["é","😀","\u{7f}",1.0,null,"a\nb"])),r#"["\u00e9", "\ud83d\ude00", "\u007f", 1.0, null, "a\nb"]"#);}
 #[test]fn canonical_payload_fields_not_trimmed_for_retry(){
  let mut i=Input{auth:Actor{actor:1,account_id:1,session_version:1,base_role:"operator".into(),admin:false,warehouse:Some(1),warehouse_filter:None},kode:"GIL".into(),sebab:"Lainnya".into(),sebab_lain:Some(" é ".into()),waktu:None,alasan:"".into(),catatan:"".into(),dasar:"x".into(),kunci:"k".into(),zone:"Asia/Jakarta".into()};
  let old=fingerprint(&i);assert_eq!(cause(&i,&defaults()).unwrap(),"é");i.sebab_lain=Some("é".into());assert_ne!(old,fingerprint(&i));
 }
 #[test]fn no_relabel_or_resume(){let i=Input{auth:Actor{actor:1,account_id:1,session_version:1,base_role:"operator".into(),admin:false,warehouse:Some(1),warehouse_filter:None},kode:"GIL".into(),sebab:"Listrik padam".into(),sebab_lain:None,waktu:None,alasan:"".into(),catatan:"".into(),dasar:"x".into(),kunci:"k".into(),zone:"Asia/Jakarta".into()};
 let f=Facts{future:false,before_start:false,after_finish:false,before_last:false,active:true,current_cause:"Listrik padam".into(),basis:"x".into()};
 assert!(matches!(decide(&i,&f,&defaults()),Err(Error::Conflict(_))));
 }
}
