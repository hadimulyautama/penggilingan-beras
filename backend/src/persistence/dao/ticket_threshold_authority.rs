//! Private server-issued authority, rechecked in the actual Laravel UOW.
//! The input is not an HTTP authorization API. No secret material is selected.
use laravel::db::{self,sqlx::Row};
use serde::Deserialize;
use serde_json::Value;
use crate::business::services::ticket_policy::{Context,Metadata,Mode,Health};
use crate::persistence::dao::ticket_threshold_settings::{Authority,VerifiedAdmin};
#[derive(Deserialize)] #[serde(deny_unknown_fields)]
pub struct Issued {pub company:u32,pub actor:i64,pub account:i64,pub schema:String,pub facts:Value}
fn unavailable()->laravel::Error{laravel::Error::msg("Threshold authority unavailable")}
impl Authority for Issued {
 fn permits_new(&self)->bool{std::env::var("PADIFLOW_TICKET_THRESHOLDS").as_deref()==Ok("1")}
 async fn reauthorize_locked(&self)->laravel::Result<Option<VerifiedAdmin>>{
  if self.company==0||self.actor<=0||self.account<=0{return Ok(None)}
  let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
  // Parent/FK locks also fence insertion of new membership/product grants.
  for sql in ["SELECT id FROM users WHERE id=CAST($1 AS bigint) FOR UPDATE",
              "SELECT id FROM produksi_akun WHERE user_id=CAST($1 AS bigint) FOR UPDATE"]{
   conn.query(sql).bind(self.actor).select().await?;
  }
  for sql in ["SELECT id FROM hmu_companies WHERE id=CAST($1 AS bigint) FOR UPDATE",
              "SELECT company_id FROM hmu_company_products WHERE company_id=CAST($1 AS bigint) FOR SHARE",
              "SELECT company_id FROM hmu_company_integrations WHERE company_id=CAST($1 AS bigint) FOR SHARE"]{
   conn.query(sql).bind(i64::from(self.company)).select().await?;
  }
  conn.query("SELECT id FROM hmu_company_memberships WHERE user_id=CAST($1 AS bigint) ORDER BY company_id,id FOR UPDATE").bind(self.actor).select().await?;
  conn.query("SELECT company_id FROM hmu_member_products WHERE user_id=CAST($1 AS bigint) AND company_id=CAST($2 AS bigint) FOR SHARE").bind(self.actor).bind(i64::from(self.company)).select().await?;
  conn.query("SELECT kunci FROM setelan_pabrik WHERE kunci='ruang_data_perusahaan' FOR SHARE").select().await?;
  let rows=conn.query(include_str!("../../../../app/services/threshold_authority.sql"))
   .bind(i64::from(self.company)).bind(self.actor).bind(self.account).select().await?;
  let raw:String=rows.first().ok_or_else(unavailable)?.try_get("authority_facts")?;
  let actual:Value=serde_json::from_str(&raw).map_err(|_|unavailable())?;
  if actual!=self.facts{return Ok(None)}
  // All role/session/fence semantics were issued by official Native policy;
  // their complete database inputs are equal and locked, not body role labels.
  if actual["user"]["id"].as_i64()!=Some(self.actor)
   ||actual["account"]["id"].as_i64()!=Some(self.account)
   ||actual["company"]["id"].as_u64()!=Some(u64::from(self.company))
   ||actual["company"]["active"]!=true{return Ok(None)}
  let integrated=actual["integration"]["active"]==true;
  let metadata=Metadata{company:self.company,revision:String::new(),
   mode:if integrated{Mode::Integrated}else{Mode::Standalone},
   peer_company:if integrated{Some(self.company)}else{None},health:Health::Unknown,authoritative:true};
  Ok(Some(VerifiedAdmin::from_official_locked_authority(
   Context::from_verified_company_admin(self.company,true,false),metadata,self.actor,self.schema.clone()).map_err(|_|unavailable())?))
 }
}
