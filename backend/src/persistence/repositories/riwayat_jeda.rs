use crate::business::{services::riwayat_jeda::{Input,Output},use_cases::riwayat_jeda::{Repository,Error}};
pub struct Postgres;
impl Repository for Postgres {
 async fn baca(&self,input:&Input)->Result<Output,Error>{
  tokio::time::timeout(std::time::Duration::from_secs(3),crate::persistence::dao::riwayat_jeda::baca(input)).await.map_err(|_|Error::Unavailable)?
 }
}

/// Separate endpoint repository; existing Giling contract remains unchanged.
pub struct PostgresSosoh;
impl Repository for PostgresSosoh {
 async fn baca(&self,input:&Input)->Result<Output,Error>{
  tokio::time::timeout(std::time::Duration::from_secs(3),crate::persistence::dao::riwayat_jeda::baca_sosoh(input)).await.map_err(|_|Error::Unavailable)?
 }
}

pub struct PostgresRestGiling;
impl Repository for PostgresRestGiling {
 async fn baca(&self,input:&Input)->Result<Output,Error>{
  tokio::time::timeout(std::time::Duration::from_secs(3),crate::persistence::dao::riwayat_jeda::baca_rest_giling(input)).await.map_err(|_|Error::Unavailable)?
 }
}

pub struct PostgresRestSosoh;
impl Repository for PostgresRestSosoh {
 async fn baca(&self,input:&Input)->Result<Output,Error>{
  tokio::time::timeout(std::time::Duration::from_secs(3),crate::persistence::dao::riwayat_jeda::baca_rest_sosoh(input)).await.map_err(|_|Error::Unavailable)?
 }
}
