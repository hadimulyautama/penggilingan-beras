use std::collections::{BTreeMap,BTreeSet};

#[derive(Clone,Debug,PartialEq,Eq)]pub enum Error{Denied,MetadataUnknown,Scope,Stale,Invalid,ReturnRuleUnresolved}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct Context{company:u32,admin:bool,emergency_audit_ready:bool}
impl Context{
 /// Only the existing official company Admin authorizer may issue this.
 /// Not deserializable and not produced from form fields, role headers or Console.
 pub fn from_verified_company_admin(company:u32,admin:bool,emergency_audit_ready:bool)->Self{Self{company,admin,emergency_audit_ready}}
 pub fn company(&self)->u32{self.company}
 fn check(&self,company:u32)->Result<(),Error>{if self.company!=company||company==0{return Err(Error::Scope)}if !self.admin{return Err(Error::Denied)}Ok(())}
}
#[derive(Clone,Debug,PartialEq,Eq)]pub enum Mode{Standalone,Integrated,Draining,EmergencyHold}
#[derive(Clone,Debug,PartialEq,Eq)]pub enum Health{Available,Interrupted,Unknown}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct Metadata{
 pub company:u32,pub revision:String,pub mode:Mode,pub peer_company:Option<u32>,pub health:Health,pub authoritative:bool,
}
#[derive(Clone,Copy,Debug,PartialEq,Eq)]pub enum TruckTicket{Required,Optional,PreserveExistingUnknown}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct StoredPolicy{pub company:u32,pub revision:String,pub outgoing_min_centi_kg:u64,pub pk_truck:TruckTicket}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct Effective{
 pub company:u32,pub revision:String,pub mode:Mode,pub health:Health,
 pub outgoing_min_centi_kg:u64,pub pk_truck:TruckTicket,pub return_min_centi_kg:Option<u64>,
 /// Existing return guards stay in force; None never means optional or zero.
 pub preserve_return_rules:bool,
}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct ConnectionStatus{pub mode:Mode,pub health:Health,pub policy_revision_available:bool}
pub fn observed_status(ctx:&Context,m:&Metadata)->Result<ConnectionStatus,Error>{
 ctx.check(m.company)?;
 if !m.authoritative{return Err(Error::MetadataUnknown)}
 if m.mode!=Mode::Standalone&&m.peer_company.is_none(){return Err(Error::MetadataUnknown)}
 if m.mode==Mode::Standalone&&m.peer_company.is_some(){return Err(Error::MetadataUnknown)}
 Ok(ConnectionStatus{mode:m.mode.clone(),health:m.health.clone(),policy_revision_available:!m.revision.is_empty()})
}
pub fn effective(ctx:&Context,m:&Metadata,policy:Option<&StoredPolicy>,existing_outgoing_min:u64)->Result<Effective,Error>{
 ctx.check(m.company)?;
 if !m.authoritative||m.revision.is_empty(){return Err(Error::MetadataUnknown)}
 if m.mode!=Mode::Standalone&&m.peer_company.is_none(){return Err(Error::MetadataUnknown)}
 if m.mode==Mode::Standalone&&m.peer_company.is_some(){return Err(Error::MetadataUnknown)}
 let(outgoing,truck)=if let Some(p)=policy{
  if p.company!=m.company{return Err(Error::Scope)}if p.revision!=m.revision{return Err(Error::Stale)}
  (p.outgoing_min_centi_kg,p.pk_truck)
 }else{(existing_outgoing_min,TruckTicket::PreserveExistingUnknown)};
 Ok(Effective{company:m.company,revision:m.revision.clone(),mode:m.mode.clone(),health:m.health.clone(),
  outgoing_min_centi_kg:outgoing,pk_truck:truck,return_min_centi_kg:None,preserve_return_rules:true})
}
/// Stored numeric(12,2) ONLY, not a raw form weight. Database/native canonical
/// rounding happens before this API. No new business rounding is introduced.
#[derive(Clone,Copy,Debug,PartialEq,Eq)]pub struct StoredKg(u64);
impl StoredKg{
 pub fn from_persistence_decimal(s:&str)->Result<Self,Error>{
  let mut parts=s.split('.');let a=parts.next().unwrap_or("");let b=parts.next().unwrap_or("");
  if a.is_empty()||a.len()>10||b.len()>2||parts.next().is_some()||!a.bytes().all(|x|x.is_ascii_digit())||!b.bytes().all(|x|x.is_ascii_digit()){return Err(Error::Invalid)}
  let a=a.parse::<u64>().map_err(|_|Error::Invalid)?;let b=if b.is_empty(){0}else{b.parse::<u64>().map_err(|_|Error::Invalid)?*if b.len()==1{10}else{1}};
  Ok(Self(a.checked_mul(100).and_then(|a|a.checked_add(b)).ok_or(Error::Invalid)?))
 }
 pub fn sum_company_load(rows:&[StoredKg])->Result<Self,Error>{rows.iter().try_fold(Self(0),|s,x|s.0.checked_add(x.0).map(Self).ok_or(Error::Invalid))}
 pub fn requires_outgoing_ticket(self,policy:&Effective)->bool{self.0>=policy.outgoing_min_centi_kg}
}
pub fn transfer_requires_ticket(policy:&Effective,via_truck:bool)->Option<bool>{
 if !via_truck{return None}match policy.pk_truck{TruckTicket::Required=>Some(true),TruckTicket::Optional=>Some(false),TruckTicket::PreserveExistingUnknown=>None}
}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct Proposal{
 pub company:u32,pub expected_revision:String,pub outgoing_min_centi_kg:u64,pub pk_truck:TruckTicket,pub return_min_centi_kg:Option<u64>,
}
pub fn validate_proposal(ctx:&Context,current:&Effective,p:&Proposal)->Result<(),Error>{
 ctx.check(current.company)?;if p.company!=current.company{return Err(Error::Scope)}
 if p.expected_revision!=current.revision{return Err(Error::Stale)}
 if p.return_min_centi_kg.is_some(){return Err(Error::ReturnRuleUnresolved)}Ok(())
}
#[derive(Clone,Copy,Debug,PartialEq,Eq,PartialOrd,Ord)]pub enum Origin{
 IncomingUnrecorded,IncomingRecordedTemporary,OutgoingLinked,TransferTruck,ReturnsLinked,
 BindingAck,VerificationPending,LocalDeliveryAck,PeerOwnedCycles,PeerDeliveryAck,CorrectionsReweigh,
}
pub const REQUIRED:[Origin;11]=[Origin::IncomingUnrecorded,Origin::IncomingRecordedTemporary,Origin::OutgoingLinked,Origin::TransferTruck,Origin::ReturnsLinked,Origin::BindingAck,Origin::VerificationPending,Origin::LocalDeliveryAck,Origin::PeerOwnedCycles,Origin::PeerDeliveryAck,Origin::CorrectionsReweigh];
#[derive(Clone,Copy,Debug,PartialEq,Eq)]pub enum Coverage{WholeCompany,WarehouseSubset}
#[derive(Clone,Debug,PartialEq,Eq)]pub enum RowState{Pending,Settled,Unknown}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct Work{
 /// Canonical obligation key, not a name/plate/date/weight or UI row position.
 pub key:String,pub state:RowState,
}
#[derive(Clone,Debug,PartialEq,Eq)]pub enum Data{Complete(Vec<Work>),Unknown}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct SourceSnapshot{
 pub origin:Origin,pub company:u32,pub policy_revision:String,pub source_revision:String,pub coverage:Coverage,pub current:bool,pub data:Data,
}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct Inventory{
 pub company:u32,pub policy_revision:String,pub known_by_origin:BTreeMap<Origin,usize>,pub unknown:BTreeSet<Origin>,
 /// Number of distinct (origin,obligation-key), not number of shipments.
 pub total_obligations:Option<usize>,
}
pub fn inventory(ctx:&Context,cfg:&Effective,sources:&[SourceSnapshot])->Result<Inventory,Error>{
 ctx.check(cfg.company)?;
 let mut seen=BTreeSet::new();let mut unknown=BTreeSet::new();let mut counts=BTreeMap::new();
 for source in sources{
  if source.company!=cfg.company{return Err(Error::Scope)}
  if !seen.insert(source.origin){return Err(Error::Invalid)}
  if !source.current||source.coverage!=Coverage::WholeCompany||source.policy_revision!=cfg.revision||source.source_revision.is_empty(){unknown.insert(source.origin);continue}
  match &source.data{
   Data::Unknown=>{unknown.insert(source.origin);},
   Data::Complete(rows)=>{
    if rows.iter().any(|r|r.key.is_empty()||r.state==RowState::Unknown){unknown.insert(source.origin);continue}
    let keys:BTreeSet<_>=rows.iter().filter(|r|r.state==RowState::Pending).map(|r|r.key.clone()).collect();
    // Conflicting duplicate evidence is unknown, never silently settled.
    if rows.iter().any(|r|r.state==RowState::Settled&&keys.contains(&r.key)){unknown.insert(source.origin);continue}
    counts.insert(source.origin,keys.len());
   }
  }
 }
 for origin in REQUIRED{if !seen.contains(&origin){unknown.insert(origin);}}
 if cfg.mode!=Mode::Standalone&&cfg.health!=Health::Available{
  unknown.insert(Origin::PeerOwnedCycles);unknown.insert(Origin::PeerDeliveryAck);
  counts.remove(&Origin::PeerOwnedCycles);counts.remove(&Origin::PeerDeliveryAck);
 }
 let total=if unknown.is_empty(){Some(counts.values().sum())}else{None};
 Ok(Inventory{company:cfg.company,policy_revision:cfg.revision.clone(),known_by_origin:counts,unknown,total_obligations:total})
}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct Barrier{
 pub company:u32,pub policy_revision:String,pub local_new_links_stopped:bool,pub peer_new_links_stopped:bool,pub durable_ack_complete:bool,pub authoritative:bool,
}
#[derive(Clone,Debug,PartialEq,Eq)]pub enum Next{
 NoChange,StartDrainingOnly,HoldUnknownData,HoldPending,HoldBarrier,
 RequestAuditedRevocation,RequestAuditedEmergencyHold,
}
#[derive(Clone,Debug,PartialEq,Eq)]pub struct Preview{
 pub next:Next,pub requires_recheck_before_command:bool,pub automatic_write:bool,
 pub delete_history:bool,pub mutate_stock:bool,pub force_pending_to_standalone:bool,
}
fn plan(next:Next)->Preview{Preview{next,requires_recheck_before_command:true,automatic_write:false,delete_history:false,mutate_stock:false,force_pending_to_standalone:false}}
pub fn normal_preview(ctx:&Context,cfg:&Effective,inv:&Inventory,barrier:Option<&Barrier>,expected:&str)->Result<Preview,Error>{
 ctx.check(cfg.company)?;
 if expected!=cfg.revision||inv.policy_revision!=cfg.revision{return Err(Error::Stale)}
 if inv.company!=cfg.company{return Err(Error::Scope)}
 if cfg.mode==Mode::Standalone{return Ok(plan(Next::NoChange))}
 if cfg.mode==Mode::EmergencyHold{return Ok(plan(Next::HoldPending))}
 if cfg.health!=Health::Available||inv.total_obligations.is_none(){return Ok(plan(Next::HoldUnknownData))}
 if cfg.mode==Mode::Integrated{return Ok(plan(Next::StartDrainingOnly))}
 if inv.total_obligations!=Some(0){return Ok(plan(Next::HoldPending))}
 let ready=barrier.is_some_and(|b|b.company==cfg.company&&b.policy_revision==cfg.revision&&b.authoritative&&b.local_new_links_stopped&&b.peer_new_links_stopped&&b.durable_ack_complete);
 Ok(plan(if ready{Next::RequestAuditedRevocation}else{Next::HoldBarrier}))
}
pub fn emergency_preview(ctx:&Context,cfg:&Effective,reason:&str,expected:&str)->Result<Preview,Error>{
 ctx.check(cfg.company)?;if !ctx.emergency_audit_ready||reason.trim().is_empty(){return Err(Error::Denied)}
 if expected!=cfg.revision{return Err(Error::Stale)}
 // Only a preview of the official audited emergency command. No successful
 // revocation receipt, deletion, ownership transfer or manual fallback.
 Ok(plan(Next::RequestAuditedEmergencyHold))
}
