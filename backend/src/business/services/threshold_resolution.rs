//! Transport/replay policy only. No raw DB errors or implicit fallback-save.
use crate::business::services::ticket_thresholds::Fault;
#[derive(Clone,Debug,PartialEq,Eq)]pub enum StoreError{Domain(Fault),RequestConflict,CommitUnknown}
impl From<Fault> for StoreError{fn from(f:Fault)->Self{Self::Domain(f)}}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]pub enum DbStage{Statement,Commit}
/// Only structured SQLSTATE + exact allowlisted server message may classify a
/// statement error. A commit failure is always ambiguous, even with a code.
pub fn database_failure(stage:DbStage,state:Option<&str>,message:Option<&str>)->StoreError{
 if stage==DbStage::Commit||state!=Some("P0001"){return StoreError::CommitUnknown}
 match message{
  Some("THRESHOLD_STALE")=>StoreError::Domain(Fault::Stale),
  Some("THRESHOLD_REQUEST_CONFLICT")=>StoreError::RequestConflict,
  Some("THRESHOLD_INVALID")=>StoreError::Domain(Fault::Invalid),
  _=>StoreError::CommitUnknown,
 }
}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]pub enum Next{NoWrite,Refresh,CorrectForm,SameIntentStatus}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct Response{pub status:u16,pub message:&'static str,pub next:Next}
pub fn response(e:&StoreError)->Response{
 let (status,message,next)=match e{
  StoreError::Domain(Fault::Denied|Fault::Scope)=>(403,"Akses pengaturan tidak tersedia.",Next::NoWrite),
  StoreError::Domain(Fault::Stale|Fault::Inactive)=>(409,"Pengaturan berubah. Baca data terbaru sebelum menyimpan.",Next::Refresh),
  StoreError::RequestConflict=>(409,"Kiriman ini sudah dipakai untuk perubahan lain. Periksa hasil sebelumnya.",Next::SameIntentStatus),
  StoreError::Domain(Fault::Invalid|Fault::WrongBasis)=>(422,"Nilai atau dasar bobot belum sah.",Next::CorrectForm),
  StoreError::Domain(Fault::Unknown)|StoreError::CommitUnknown=>(503,"Hasil Simpan belum dapat dipastikan. Periksa status kiriman yang sama.",Next::SameIntentStatus),
 };Response{status,message,next}
}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct Intent{
 pub company:u32,pub actor:i64,pub request_id:String,pub expected_revision:u64,
 pub outgoing_cents:u64,pub return_cents:u64,
}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct ReplayEvidence{pub intent:Intent,pub saved_revision:u64}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]pub enum Replay{NewIntentNeedsCas,SameReceipt,Conflict}
/// Receipt replay precedes CAS. Intent identity is server scoped; this function
/// is NOT authority, does not read metadata and cannot permit a fresh mutation.
pub fn replay(evidence:Option<&ReplayEvidence>,i:&Intent)->Replay{
 let Some(e)=evidence else{return Replay::NewIntentNeedsCas};
 let old=&e.intent;
 if e.saved_revision==0||old.company!=i.company||old.actor!=i.actor
  ||!old.request_id.eq_ignore_ascii_case(&i.request_id)||old.expected_revision!=i.expected_revision
  ||old.outgoing_cents!=i.outgoing_cents||old.return_cents!=i.return_cents{Replay::Conflict}
 else{Replay::SameReceipt}
}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]pub enum StatusResolution{SavedReceiptNoWrite,AbsentNoAutomaticWrite}
pub fn status_resolution(receipt_present:bool)->StatusResolution{
 if receipt_present{StatusResolution::SavedReceiptNoWrite}else{StatusResolution::AbsentNoAutomaticWrite}
}
