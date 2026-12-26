use super::*;
fn row(co:u32)->Row{Row{snapshot_id:Some("123e4567-e89b-42d3-a456-426614174000".into()),company:Some(co),namespace:Some("retur_supplier".into()),process_id:Some(7),flow:Some("return_out".into()),policy_revision:Some(4),rule:Some("threshold".into()),minimum_cents:Some(100000)}}
fn key(co:u32)->Key{crate::business::services::threshold_process_key::return_out(co,7).unwrap()}
#[test]fn two_companies_preserve_exact_policy_and_identity(){for co in [141,142]{let r=row(co);let(i,s)=decode(&key(co),Some(&r)).unwrap().into_parts();assert_eq!(i,r.snapshot_id.unwrap());assert_eq!(s.company,co);assert_eq!(s.policy_revision,4);assert_eq!(s.rule,Rule::Threshold(Minimum::from_form("1000.00").unwrap()));}}
#[test]fn missing_row_never_creates_or_uses_defaults(){assert!(matches!(decode(&key(141),None),Err(Fault::Unknown)));}
#[test]fn old_schema_without_namespace_and_identity_is_not_accepted(){let mut r=row(141);r.namespace=None;assert!(matches!(decode(&key(141),Some(&r)),Err(Fault::Scope)));r.namespace=Some("retur_supplier".into());r.snapshot_id=None;assert!(matches!(decode(&key(141),Some(&r)),Err(Fault::Unknown)));}
#[test]fn wrong_company_record_flow_and_namespace_are_denied(){for n in 0..5{let mut r=row(141);match n{0=>r.company=Some(142),1=>r.process_id=Some(8),2=>r.flow=Some("return_in".into()),3=>r.namespace=Some("retur_rincian".into()),_=>r.company=None};assert!(matches!(decode(&key(141),Some(&r)),Err(Fault::Scope)));}}
#[test]fn missing_revision_rule_or_threshold_cannot_be_optional(){for n in 0..3{let mut r=row(141);match n{0=>r.policy_revision=None,1=>r.rule=None,_=>r.minimum_cents=None};assert!(matches!(decode(&key(141),Some(&r)),Err(Fault::Unknown)));}}
#[test]fn explicit_zero_and_revision_zero_threshold_are_retained_not_defaults(){let mut r=row(141);r.minimum_cents=Some(0);r.policy_revision=Some(0);let(_,s)=decode(&key(141),Some(&r)).unwrap().into_parts();assert_eq!(s.policy_revision,0);assert_eq!(s.rule,Rule::Threshold(Minimum::from_form("0").unwrap()));}
#[test]fn standalone_requires_explicit_stored_rule_and_no_threshold(){let mut r=row(141);r.rule=Some("standalone".into());assert!(decode(&key(141),Some(&r)).is_err());r.minimum_cents=None;assert_eq!(decode(&key(141),Some(&r)).unwrap().into_parts().1.rule,Rule::Standalone);}
#[test]fn historical_return_rule_stays_required_and_cannot_gain_new_revision(){let mut r=row(141);r.rule=Some("legacy_return_required".into());r.minimum_cents=None;r.policy_revision=Some(0);assert_eq!(decode(&key(141),Some(&r)).unwrap().into_parts().1.rule,Rule::LegacyReturnRequired);r.policy_revision=Some(4);assert!(decode(&key(141),Some(&r)).is_err());}
#[test]fn empty_or_invalid_identity_is_denied_without_inventing_wire_format(){for id in ["", " ", "\n", "policy\n4", " policy-4"]{let mut r=row(141);r.snapshot_id=Some(id.into());assert!(decode(&key(141),Some(&r)).is_err());}}
#[test]fn invalid_or_wrong_legacy_rule_and_oversized_amount_are_held(){for n in 0..3{let mut r=row(141);match n{0=>r.rule=Some("legacy_outgoing".into()),1=>r.rule=Some("unknown".into()),_=>r.minimum_cents=Some(u64::MAX)};assert!(decode(&key(141),Some(&r)).is_err());}}

mod transaction_bridge_tests{
 use super::*;use crate::business::services::return_out_local::{Facts,Action,Role,Error};
 fn facts()->Facts{Facts{company:141,record:7,actor:17,origin:90,supplier:91,version:3,action:Action::Prepare,
  confirmed_local_quantities:true,source_basis:"a".repeat(64),item_digest:"b".repeat(64),weights:vec!["800".into()],linked_ticket:None,history_manual:false}}
 #[test]fn stored_policy_reaches_existing_core_without_default_substitution(){
  let k=key(141);let mut r=row(141);r.minimum_cents=Some(75000);
  let call=|row|plan_from_official_transaction(OfficialRead{key:&k,actor:17,active:true,role:Role::Load,origin:90,supplier:91,version:3,row},&facts());
  assert!(matches!(call(Some(&r)),Err(Error::TicketRequired)));
  let mut other=r.clone();other.minimum_cents=Some(100000);let plan=call(Some(&other)).unwrap();assert_eq!(plan.policy_revision,4);assert_eq!(plan.policy_snapshot,r.snapshot_id.unwrap());assert_eq!(plan.scale_result,None);
 }
 #[test]fn missing_snapshot_inactive_actor_and_stale_source_hold_at_bridge(){
  let k=key(141);let r=row(141);
  let call=|row,active,version|plan_from_official_transaction(OfficialRead{key:&k,actor:17,active,role:Role::Load,origin:90,supplier:91,version,row},&facts());
  assert!(matches!(call(None,true,3),Err(Error::Domain(Fault::Unknown))));
  assert!(matches!(call(Some(&r),false,3),Err(Error::Denied)));
  assert!(matches!(call(Some(&r),true,4),Err(Error::Stale)));
 }
}
