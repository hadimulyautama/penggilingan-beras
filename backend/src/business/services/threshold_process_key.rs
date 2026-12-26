//! Canonical key projection from #191 server-owned, scoped/locked records only.
//! Not an authorization grant, policy snapshot, weigh-cycle UUID or DB writer.
use std::collections::BTreeSet;
use crate::business::services::ticket_thresholds::Fault;
#[derive(Clone,Copy,Debug,PartialEq,Eq)]pub enum Namespace{ShippingRecord,ShippingGroup,ReturnDraft,ReturnSupplier}
impl Namespace{pub fn wire(self)->&'static str{match self{Self::ShippingRecord=>"outgoing_record",Self::ShippingGroup=>"kiriman",Self::ReturnDraft=>"retur_rincian",Self::ReturnSupplier=>"retur_supplier"}}}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct Key{company:u32,namespace:Namespace,id:u64}
impl Key{pub fn parts(&self)->(u32,&'static str,u64){(self.company,self.namespace.wire(),self.id)}}
fn key(company:u32,namespace:Namespace,id:u64)->Result<Key,Fault>{if company==0||id==0{return Err(Fault::Scope)}Ok(Key{company,namespace,id})}
#[derive(Clone,Copy,Debug)]pub struct Member{pub record_id:u64,pub kiriman_id:Option<u64>}
/// Mirrors anggota_kiriman(...,kunci=True): no arbitrary first-recipient anchor.
/// Metadata must come from the SAME officially authorized company transaction.
pub fn shipping(company:u32,selected_record:u64,kiriman_id:Option<u64>,members:&[Member])->Result<Key,Fault>{
 if selected_record==0||members.is_empty(){return Err(Fault::Unknown)}
 let mut ids=BTreeSet::new();
 for m in members{if m.record_id==0||m.kiriman_id!=kiriman_id||!ids.insert(m.record_id){return Err(Fault::Scope)}}
 if !ids.contains(&selected_record){return Err(Fault::Scope)}
 match kiriman_id{
  Some(id)=>key(company,Namespace::ShippingGroup,id),
  None=>if members.len()==1{key(company,Namespace::ShippingRecord,selected_record)}else{Err(Fault::Scope)},
 }
}
pub fn return_in_draft(company:u32,rincian_id:u64)->Result<Key,Fault>{key(company,Namespace::ReturnDraft,rincian_id)}
/// Inverse ReturRincian.customer_return_id (unique FK), never fuzzy ticket/name.
/// The stock receipt ID is NOT a replacement for the original draft ID.
pub fn return_in_receipt(company:u32,receipt_id:u64,canonical_links:&[(u64,u64)])->Result<Key,Fault>{
 if receipt_id==0{return Err(Fault::Scope)}
 match canonical_links{[(rincian,receipt)] if *receipt==receipt_id=>return_in_draft(company,*rincian),[]=>Err(Fault::Unknown),_=>Err(Fault::Scope)}
}
/// Matches the existing immutable event key retur_supplier_keluar:<rec.id>.
pub fn return_out(company:u32,retur_supplier_id:u64)->Result<Key,Fault>{key(company,Namespace::ReturnSupplier,retur_supplier_id)}
// No conversion to old (flow,process_id) Snapshot or SQL capture API is provided:
// its current private schema lacks process_namespace. Until a reviewed schema+
// adapter change supports all parts, these keys cannot activate a guard/write.
