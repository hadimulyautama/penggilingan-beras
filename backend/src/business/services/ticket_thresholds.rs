//! Two ticket thresholds only. No pairing, stock, Transfer PK or disconnect writes.
use crate::business::services::ticket_policy::{Context, Metadata, Mode, Health, observed_status};
#[derive(Clone,Debug,PartialEq,Eq)] pub enum Fault { Denied,Scope,Unknown,Inactive,Stale,Invalid,WrongBasis }
#[derive(Clone,Copy,Debug,PartialEq,Eq)] pub struct Minimum(u64);
impl Minimum {
 pub const DEFAULT:Self=Self(100_000);
 pub fn from_form(s:&str)->Result<Self,Fault>{
  let s=s.trim(); if s.contains('.')&&s.contains(','){return Err(Fault::Invalid)}
  let normalized=s.replace(',',".");let n=Decimal::parse(&normalized)?;
  if n.scale>2{return Err(Fault::Invalid)}
  let cents=n.coefficient.checked_mul(pow10(2-n.scale)?).ok_or(Fault::Invalid)?;
  if cents>=1_000_000_000_000_000_000{return Err(Fault::Invalid)}
  Ok(Self(u64::try_from(cents).map_err(|_|Fault::Invalid)?))
 }
 pub fn cents(self)->u64{self.0}
 pub fn text(self)->String{format!("{}.{:02}",self.0/100,self.0%100)}
}
#[derive(Clone,Copy,Debug,PartialEq,Eq)] struct Decimal{coefficient:u128,scale:u32}
fn pow10(n:u32)->Result<u128,Fault>{10u128.checked_pow(n).ok_or(Fault::Invalid)}
impl Decimal{
 fn parse(s:&str)->Result<Self,Fault>{
  if s.is_empty()||s.len()>40{return Err(Fault::Invalid)}let mut parts=s.split('.');
  let a=parts.next().unwrap_or("");let b=parts.next().unwrap_or("");
  if a.is_empty()||b.len()>18||parts.next().is_some()||!a.bytes().all(|x|x.is_ascii_digit())||!b.bytes().all(|x|x.is_ascii_digit()){return Err(Fault::Invalid)}
  if s.ends_with('.') {return Err(Fault::Invalid)}
  let coefficient=format!("{a}{b}").parse::<u128>().map_err(|_|Fault::Invalid)?;
  Ok(Self{coefficient,scale:b.len() as u32})
 }
 fn add(self,other:Self)->Result<Self,Fault>{let scale=self.scale.max(other.scale);Ok(Self{coefficient:self.coefficient.checked_mul(pow10(scale-self.scale)?).and_then(|a|other.coefficient.checked_mul(pow10(scale-other.scale).ok()?).and_then(|b|a.checked_add(b))).ok_or(Fault::Invalid)?,scale})}
 fn at_least(self,m:Minimum)->Result<bool,Fault>{let scale=self.scale.max(2);let a=self.coefficient.checked_mul(pow10(scale-self.scale)?).ok_or(Fault::Invalid)?;let b=(m.0 as u128).checked_mul(pow10(scale-2)?).ok_or(Fault::Invalid)?;Ok(a>=b)}
}
#[derive(Clone,Copy,Debug,PartialEq,Eq)] pub enum Flow{Outgoing,ReturnIn,ReturnOut}
#[derive(Clone,Debug,PartialEq,Eq)] pub struct CanonicalTotal{flow:Flow,total:Decimal}
impl CanonicalTotal {
 /// Already-stored numeric(?,2) quantities, never raw form/plan/bridge weight.
 pub fn outgoing_rows(rows:&[&str])->Result<Self,Fault>{Self::rows(Flow::Outgoing,rows,true)}
 /// Recorded canonical return item weights; retain their original precision.
 pub fn return_rows(flow:Flow,rows:&[&str])->Result<Self,Fault>{if flow==Flow::Outgoing{return Err(Fault::WrongBasis)}Self::rows(flow,rows,false)}
 fn rows(flow:Flow,rows:&[&str],two_places:bool)->Result<Self,Fault>{
  if rows.is_empty(){return Err(Fault::Unknown)}let mut total=Decimal{coefficient:0,scale:0};
  for row in rows{let value=Decimal::parse(row)?;if two_places&&value.scale>2{return Err(Fault::WrongBasis)}total=total.add(value)?;}
  if total.coefficient==0{return Err(Fault::Unknown)}Ok(Self{flow,total})
 }
}
#[derive(Clone,Debug,PartialEq,Eq)] pub struct Values{pub outgoing:Minimum,pub returns:Minimum}
impl Default for Values{fn default()->Self{Self{outgoing:Minimum::DEFAULT,returns:Minimum::DEFAULT}}}
#[derive(Clone,Debug,PartialEq,Eq)] pub struct Stored{pub company:u32,pub revision:u64,pub values:Values}
#[derive(Clone,Debug,PartialEq,Eq)] pub struct Effective{pub company:u32,pub revision:u64,pub values:Values,pub mode:Mode,pub health:Health}
fn check(ctx:&Context,m:&Metadata)->Result<(),Fault>{observed_status(ctx,m).map(|_|()).map_err(|e|match e{crate::business::services::ticket_policy::Error::Scope=>Fault::Scope,crate::business::services::ticket_policy::Error::Denied=>Fault::Denied,_=>Fault::Unknown})}
pub fn effective(ctx:&Context,m:&Metadata,stored:Option<&Stored>)->Result<Effective,Fault>{
 check(ctx,m)?;if let Some(s)=stored{if s.company!=m.company{return Err(Fault::Scope)}if s.revision==0{return Err(Fault::Unknown)}}
 Ok(Effective{company:m.company,revision:stored.map(|s|s.revision).unwrap_or(0),values:stored.map(|s|s.values.clone()).unwrap_or_default(),mode:m.mode.clone(),health:m.health.clone()})
}
#[derive(Clone,Debug,PartialEq,Eq)] pub struct Edit{pub expected_revision:u64,pub outgoing:String,pub returns:String}
/// A plan only. Official PostgreSQL UOW must reauthorize/lock mode and CAS it.
pub fn edit_plan(ctx:&Context,m:&Metadata,current:&Effective,input:&Edit)->Result<Values,Fault>{
 check(ctx,m)?;if current.company!=m.company{return Err(Fault::Scope)}
 if m.mode!=Mode::Integrated{return Err(Fault::Inactive)}
 if input.expected_revision!=current.revision{return Err(Fault::Stale)}
 Ok(Values{outgoing:Minimum::from_form(&input.outgoing)?,returns:Minimum::from_form(&input.returns)?})
}
#[derive(Clone,Debug,PartialEq,Eq)] pub enum Rule{Threshold(Minimum),Standalone,LegacyOutgoing,LegacyReturnRequired}
#[derive(Clone,Debug,PartialEq,Eq)] pub struct Snapshot{pub company:u32,pub flow:Flow,pub process_id:u64,pub policy_revision:u64,pub rule:Rule}
/// Issued only after the existing process/record authorizer, not a company-Admin grant.
/// No Deserialize implementation; never construct from request company/record fields.
#[derive(Clone,Debug,PartialEq,Eq)] pub struct ProcessScope{company:u32,flow:Flow,process_id:u64}
impl ProcessScope{
 pub fn from_official_process_authorizer(company:u32,flow:Flow,process_id:u64)->Result<Self,Fault>{if company==0||process_id==0{return Err(Fault::Scope)}Ok(Self{company,flow,process_id})}
 fn check(&self,company:u32,flow:Flow,process_id:u64)->Result<(),Fault>{if self.company!=company||self.flow!=flow||self.process_id!=process_id{return Err(Fault::Scope)}Ok(())}
}
#[derive(Clone,Copy,Debug,PartialEq,Eq)] pub enum Lifecycle{NewAtCanonicalCreation,LegacyRuleProven,Unknown}
pub fn capture(scope:&ProcessScope,m:&Metadata,current:&Effective,flow:Flow,process_id:u64,lifecycle:Lifecycle,existing:Option<&Snapshot>)->Result<Snapshot,Fault>{
 scope.check(m.company,flow,process_id)?;if current.company!=m.company{return Err(Fault::Scope)}
 if let Some(s)=existing{scope.check(s.company,s.flow,s.process_id)?;return Ok(s.clone())}
 if !m.authoritative||(m.mode==Mode::Standalone)!=m.peer_company.is_none(){return Err(Fault::Unknown)}
 let rule=match lifecycle{
 Lifecycle::Unknown=>return Err(Fault::Unknown),
 Lifecycle::LegacyRuleProven=>if flow==Flow::Outgoing{Rule::LegacyOutgoing}else{Rule::LegacyReturnRequired},
 Lifecycle::NewAtCanonicalCreation=>match m.mode{Mode::Standalone=>Rule::Standalone,Mode::Integrated=>Rule::Threshold(if flow==Flow::Outgoing{current.values.outgoing}else{current.values.returns}),_=>return Err(Fault::Inactive)},
 };
 Ok(Snapshot{company:m.company,flow,process_id,policy_revision:if lifecycle==Lifecycle::LegacyRuleProven{0}else{current.revision},rule})
}
#[derive(Clone,Debug,PartialEq,Eq)] pub struct Requirement{pub ticket_required:bool,pub validate_any_provided_ticket:bool,pub linked_work_must_complete:bool,pub blocks_physical_weighing:bool}
/// Requirement only, NOT transaction permission or evidence/ticket verification.
pub fn requirement(scope:&ProcessScope,snapshot:&Snapshot,flow:Flow,total:&CanonicalTotal,already_linked:bool)->Result<Requirement,Fault>{
 scope.check(snapshot.company,snapshot.flow,snapshot.process_id)?;
 if snapshot.flow!=flow||total.flow!=flow{return Err(Fault::WrongBasis)}
 let required=match snapshot.rule{Rule::Threshold(m)=>total.total.at_least(m)?,Rule::Standalone=>false,Rule::LegacyOutgoing=>total.total.at_least(Minimum::DEFAULT)?,Rule::LegacyReturnRequired=>true};
 Ok(Requirement{ticket_required:required,validate_any_provided_ticket:true,linked_work_must_complete:already_linked,blocks_physical_weighing:false})
}
#[cfg(test)] mod tests{
 use super::*;
 fn ctx(co:u32)->Context{Context::from_verified_company_admin(co,true,false)}
 fn meta(co:u32,mode:Mode)->Metadata{Metadata{company:co,revision:String::new(),peer_company:if mode==Mode::Standalone{None}else{Some(co+100)},mode,health:Health::Available,authoritative:true}}
 fn scope(co:u32,flow:Flow,id:u64)->ProcessScope{ProcessScope::from_official_process_authorizer(co,flow,id).unwrap()}
 fn config(co:u32,mode:Mode)->Effective{effective(&ctx(co),&meta(co,mode),None).unwrap()}
 fn snap(co:u32,mode:Mode,flow:Flow)->Snapshot{let m=meta(co,mode.clone());capture(&scope(co,flow,1),&m,&config(co,mode),flow,1,Lifecycle::NewAtCanonicalCreation,None).unwrap()}
 #[test]fn both_defaults_are_1000_and_stored_values_not_overwritten(){let c=config(141,Mode::Integrated);assert_eq!(c.values,Values::default());assert_eq!(c.revision,0);let p=Stored{company:141,revision:4,values:Values{outgoing:Minimum::from_form("1500").unwrap(),returns:Minimum::from_form("750").unwrap()}};assert_eq!(effective(&ctx(141),&meta(141,Mode::Integrated),Some(&p)).unwrap().values,p.values);}
 #[test]fn independent_edits_locale_and_bad_inputs(){let m=meta(141,Mode::Integrated);let c=config(141,Mode::Integrated);let p=edit_plan(&ctx(141),&m,&c,&Edit{expected_revision:0,outgoing:"1500,50".into(),returns:"750.00".into()}).unwrap();assert_eq!(p.outgoing.text(),"1500.50");assert_eq!(p.returns.text(),"750.00");for s in ["","-1","NaN","Infinity","1e3","1.000,00","1000.001","1.","  "]{assert_eq!(Minimum::from_form(s),Err(Fault::Invalid),"{s}");}assert_eq!(Minimum::from_form("0").unwrap().cents(),0);}
 #[test]fn boundaries_all_three_flows_both_companies(){for co in [141,142]{for flow in [Flow::Outgoing,Flow::ReturnIn,Flow::ReturnOut]{let s=snap(co,Mode::Integrated,flow);for(kg,want)in [("16.00",false),("999.99",false),("1000.00",true),("1000.01",true)]{let t=if flow==Flow::Outgoing{CanonicalTotal::outgoing_rows(&[kg])}else{CanonicalTotal::return_rows(flow,&[kg])}.unwrap();assert_eq!(requirement(&scope(s.company,s.flow,s.process_id),&s,flow,&t,false).unwrap().ticket_required,want);}}}}
 #[test]fn all_recipients_summed_not_each_line(){let s=snap(141,Mode::Integrated,Flow::Outgoing);let t=CanonicalTotal::outgoing_rows(&["500.00","499.99","0.01"]).unwrap();assert!(requirement(&scope(s.company,s.flow,s.process_id),&s,Flow::Outgoing,&t,false).unwrap().ticket_required);}
 #[test]fn raw999999_rejected_stored100000_required(){assert_eq!(CanonicalTotal::outgoing_rows(&["999.999"]),Err(Fault::WrongBasis));let s=snap(141,Mode::Integrated,Flow::Outgoing);assert!(requirement(&scope(s.company,s.flow,s.process_id),&s,Flow::Outgoing,&CanonicalTotal::outgoing_rows(&["1000.00"]).unwrap(),false).unwrap().ticket_required);}
 #[test]fn returns_keep_canonical_precision_without_new_rounding(){let s=snap(141,Mode::Integrated,Flow::ReturnIn);for(v,want)in[("999.999",false),("1000.000",true)]{let t=CanonicalTotal::return_rows(Flow::ReturnIn,&[v]).unwrap();assert_eq!(requirement(&scope(s.company,s.flow,s.process_id),&s,Flow::ReturnIn,&t,false).unwrap().ticket_required,want);}}
 #[test]fn standalone_no_ticket_above_limit_optional_ticket_still_validated(){for flow in [Flow::Outgoing,Flow::ReturnIn,Flow::ReturnOut]{let s=snap(142,Mode::Standalone,flow);let t=if flow==Flow::Outgoing{CanonicalTotal::outgoing_rows(&["5000"])}else{CanonicalTotal::return_rows(flow,&["5000"])}.unwrap();let d=requirement(&scope(s.company,s.flow,s.process_id),&s,flow,&t,true).unwrap();assert!(!d.ticket_required);assert!(d.validate_any_provided_ticket&&d.linked_work_must_complete&&!d.blocks_physical_weighing);}}
 #[test]fn outage_does_not_downgrade_mode_or_requirement(){let mut m=meta(141,Mode::Integrated);m.health=Health::Interrupted;let c=effective(&ctx(141),&m,None).unwrap();assert_eq!(c.mode,Mode::Integrated);let s=capture(&scope(141,Flow::Outgoing,1),&m,&c,Flow::Outgoing,1,Lifecycle::NewAtCanonicalCreation,None).unwrap();assert!(requirement(&scope(s.company,s.flow,s.process_id),&s,Flow::Outgoing,&CanonicalTotal::outgoing_rows(&["1000"]).unwrap(),false).unwrap().ticket_required);}
 #[test]fn role_tenant_unknown_and_inactive_edits_denied(){let c=config(141,Mode::Integrated);let e=Edit{expected_revision:0,outgoing:"1000".into(),returns:"1000".into()};assert_eq!(edit_plan(&ctx(142),&meta(141,Mode::Integrated),&c,&e),Err(Fault::Scope));let op=Context::from_verified_company_admin(141,false,false);assert_eq!(edit_plan(&op,&meta(141,Mode::Integrated),&c,&e),Err(Fault::Denied));let mut m=meta(141,Mode::Integrated);m.authoritative=false;assert_eq!(edit_plan(&ctx(141),&m,&c,&e),Err(Fault::Unknown));assert_eq!(edit_plan(&ctx(141),&meta(141,Mode::Standalone),&c,&e),Err(Fault::Inactive));}
 #[test]fn stale_edit_is_not_silently_last_write_wins(){let mut c=config(141,Mode::Integrated);c.revision=2;assert_eq!(edit_plan(&ctx(141),&meta(141,Mode::Integrated),&c,&Edit{expected_revision:1,outgoing:"1".into(),returns:"2".into()}),Err(Fault::Stale));}
 #[test]fn active_process_snapshot_survives_settings_and_mode_change(){let s=snap(141,Mode::Integrated,Flow::Outgoing);let m=meta(141,Mode::Standalone);let mut c=config(141,Mode::Standalone);c.revision=9;c.values.outgoing=Minimum::from_form("5000").unwrap();let again=capture(&scope(141,Flow::Outgoing,1),&m,&c,Flow::Outgoing,1,Lifecycle::NewAtCanonicalCreation,Some(&s)).unwrap();assert_eq!(again,s);assert!(requirement(&scope(again.company,again.flow,again.process_id),&again,Flow::Outgoing,&CanonicalTotal::outgoing_rows(&["1000"]).unwrap(),true).unwrap().ticket_required);}
 #[test]fn old_process_is_not_reflagged_using_new_defaults(){let m=meta(141,Mode::Integrated);let c=config(141,Mode::Integrated);let s=capture(&scope(141,Flow::ReturnOut,3),&m,&c,Flow::ReturnOut,3,Lifecycle::LegacyRuleProven,None).unwrap();assert!(requirement(&scope(s.company,s.flow,s.process_id),&s,Flow::ReturnOut,&CanonicalTotal::return_rows(Flow::ReturnOut,&["16"]).unwrap(),false).unwrap().ticket_required);assert_eq!(capture(&scope(141,Flow::Outgoing,3),&m,&c,Flow::Outgoing,3,Lifecycle::Unknown,None),Err(Fault::Unknown));}
 #[test]fn optional_does_not_authorize_bad_ticket_or_unknown_weight(){assert_eq!(CanonicalTotal::outgoing_rows(&[]),Err(Fault::Unknown));assert_eq!(CanonicalTotal::outgoing_rows(&["0"]),Err(Fault::Unknown));let s=snap(141,Mode::Integrated,Flow::ReturnOut);let t=CanonicalTotal::return_rows(Flow::ReturnIn,&["16"]).unwrap();assert_eq!(requirement(&scope(s.company,s.flow,s.process_id),&s,Flow::ReturnOut,&t,false),Err(Fault::WrongBasis));}
 #[test]fn process_authority_is_not_company_admin_and_cross_tenant_snapshot_is_rejected(){let s=snap(141,Mode::Integrated,Flow::Outgoing);let total=CanonicalTotal::outgoing_rows(&["1000"]).unwrap();assert_eq!(requirement(&scope(142,Flow::Outgoing,1),&s,Flow::Outgoing,&total,false),Err(Fault::Scope));let operator_process=scope(141,Flow::Outgoing,1);assert!(requirement(&operator_process,&s,Flow::Outgoing,&total,false).unwrap().ticket_required);}
 #[test]fn zero_config_requires_ticket_for_every_positive_canonical_weight(){let m=meta(141,Mode::Integrated);let mut c=config(141,Mode::Integrated);c.values.outgoing=Minimum::from_form("0").unwrap();let s=capture(&scope(141,Flow::Outgoing,1),&m,&c,Flow::Outgoing,1,Lifecycle::NewAtCanonicalCreation,None).unwrap();assert!(requirement(&scope(141,Flow::Outgoing,1),&s,Flow::Outgoing,&CanonicalTotal::outgoing_rows(&["0.01"]).unwrap(),false).unwrap().ticket_required);}
 #[test]fn tenant_settings_and_each_threshold_are_independent(){let mut a=config(141,Mode::Integrated);let mut b=config(142,Mode::Integrated);a.values=Values{outgoing:Minimum::from_form("1500").unwrap(),returns:Minimum::from_form("500").unwrap()};b.values=Values{outgoing:Minimum::from_form("800").unwrap(),returns:Minimum::from_form("2000").unwrap()};for(co,c,want_o,want_r)in[(141,a,false,true),(142,b,true,false)]{let m=meta(co,Mode::Integrated);for(flow,want)in[(Flow::Outgoing,want_o),(Flow::ReturnIn,want_r),(Flow::ReturnOut,want_r)]{let sc=scope(co,flow,1);let sn=capture(&sc,&m,&c,flow,1,Lifecycle::NewAtCanonicalCreation,None).unwrap();let t=if flow==Flow::Outgoing{CanonicalTotal::outgoing_rows(&["1000"])}else{CanonicalTotal::return_rows(flow,&["1000"])}.unwrap();assert_eq!(requirement(&sc,&sn,flow,&t,false).unwrap().ticket_required,want);}}}
 #[test]fn frozen_snapshot_does_not_need_peer_or_new_policy_metadata(){let s=snap(141,Mode::Integrated,Flow::Outgoing);let mut m=meta(141,Mode::Integrated);m.authoritative=false;m.health=Health::Unknown;let c=config(141,Mode::Integrated);assert_eq!(capture(&scope(141,Flow::Outgoing,1),&m,&c,Flow::Outgoing,1,Lifecycle::Unknown,Some(&s)).unwrap(),s);}

}
