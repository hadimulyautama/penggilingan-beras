//! Hentikan sementara Pengeringan only; no resume, result, stock or history rewrite.
use crate::business::services::jeda_kondisi::{self as business,Input,Error,Kind};
use serde_json::json;
pub fn fingerprint(i:&Input)->String{business::hash(&json!(["pengeringan",i.kode,"hentikan",i.sebab,i.sebab_lain,i.waktu,i.alasan,i.catatan]))}
pub struct Facts{pub basis:String,pub future:bool,pub before_start:bool,pub after_finish:bool,pub active:bool,pub overlap:bool}
pub fn decide(i:&Input,f:&Facts,configured:&[String])->Result<String,Error>{
 if i.dasar!=f.basis{return Err(Error::Conflict("Keadaan jeda berubah sejak diperiksa. Periksa ulang sebelum menyimpan.".into()))}
 if f.future{return Err(Error::Conflict("Waktu kejadian tidak boleh di masa depan.".into()))}
 if f.before_start{return Err(Error::Conflict("Waktu kejadian tidak boleh sebelum proses dimulai.".into()))}
 if f.after_finish{return Err(Error::Conflict("Waktu kejadian melewati penyelesaian proses.".into()))}
 if i.waktu.is_some()&&business::trim(&i.alasan).is_empty(){return Err(Error::Conflict("Isi alasan keterlambatan pencatatan waktu aktual.".into()))}
 if f.active{return Err(Error::Conflict("Proses sudah dijeda. Gunakan Perbarui kondisi jeda tanpa melanjutkan mesin.".into()))}
 if f.overlap{return Err(Error::Conflict("Waktu berhenti bertumpang tindih dengan jeda sebelumnya.".into()))}
 business::cause(i,configured)
}
pub fn kind()->Kind{Kind::Pengeringan}
