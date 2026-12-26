//! Pure guards for the three canonical writer seams. No DB/authority/UI writes.
use crate::business::services::ticket_thresholds::{self,CanonicalTotal,Fault,Flow,ProcessScope,Requirement,Snapshot};
#[derive(Clone,Copy,Debug)]pub enum SnapshotRead<'a>{Verified(&'a Snapshot),Missing,Unavailable}
fn check(scope:&ProcessScope,read:SnapshotRead<'_>,flow:Flow,total:CanonicalTotal,linked:bool)->Result<Requirement,Fault>{
 let snapshot=match read{SnapshotRead::Verified(s)=>s,SnapshotRead::Missing|SnapshotRead::Unavailable=>return Err(Fault::Unknown)};
 ticket_thresholds::requirement(scope,snapshot,flow,&total,linked)
}
pub fn shipping(scope:&ProcessScope,read:SnapshotRead<'_>,stored_rows:&[&str],linked:bool)->Result<Requirement,Fault>{
 check(scope,read,Flow::Outgoing,CanonicalTotal::outgoing_rows(stored_rows)?,linked)
}
pub fn return_in(scope:&ProcessScope,read:SnapshotRead<'_>,stored_item_rows:&[&str],linked:bool)->Result<Requirement,Fault>{
 check(scope,read,Flow::ReturnIn,CanonicalTotal::return_rows(Flow::ReturnIn,stored_item_rows)?,linked)
}
pub fn return_out(scope:&ProcessScope,read:SnapshotRead<'_>,stored_item_rows:&[&str],linked:bool)->Result<Requirement,Fault>{
 check(scope,read,Flow::ReturnOut,CanonicalTotal::return_rows(Flow::ReturnOut,stored_item_rows)?,linked)
}
// No Legacy/Standalone default on missing reads. Caller must obtain an existing
// or newly captured canonical snapshot with proven lifecycle and scoped access.
// A non-required ticket is NOT permission to post stock, and any supplied/linked
// ticket still needs canonical validation and completion in the existing writer.
