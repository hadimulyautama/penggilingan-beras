//! Close only the current Pengeringan pause; immutable earlier intervals and no stock/result writes.
use crate::business::services::jeda_kondisi::{self as business,Input,Error};
use serde_json::json;
pub fn basic(i:&Input)->Result<(),Error>{
 business::basic(i)?;
 if !i.sebab.is_empty()||i.sebab_lain.is_some()||!i.catatan.is_empty(){return Err(Error::Forbidden)}
 Ok(())
}
pub fn fingerprint(i:&Input)->String{business::hash(&json!(["pengeringan",i.kode,"lanjutkan","",null,i.waktu,i.alasan,""]))}
pub struct Facts{pub basis:String,pub future:bool,pub before_start:bool,pub after_finish:bool,pub before_last:bool,pub active:bool,pub current_cause:String}
pub fn decide(i:&Input,f:&Facts)->Result<String,Error>{
 if i.dasar!=f.basis{return Err(Error::Conflict("Keadaan jeda berubah sejak diperiksa. Periksa ulang sebelum menyimpan.".into()))}
 if f.future{return Err(Error::Conflict("Waktu kejadian tidak boleh di masa depan.".into()))}
 if f.before_start{return Err(Error::Conflict("Waktu kejadian tidak boleh sebelum proses dimulai.".into()))}
 if f.after_finish{return Err(Error::Conflict("Waktu kejadian melewati penyelesaian proses.".into()))}
 if i.waktu.is_some()&&business::trim(&i.alasan).is_empty(){return Err(Error::Conflict("Isi alasan keterlambatan pencatatan waktu aktual.".into()))}
 if !f.active{return Err(Error::Conflict("Proses tidak sedang dijeda. Periksa keadaan terbaru.".into()))}
 if f.before_last{return Err(Error::Conflict("Waktu kejadian mendahului kejadian jeda terakhir; urutkan catatannya.".into()))}
 Ok(f.current_cause.clone())
}
