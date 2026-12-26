use crate::business::{services::riwayat_jeda::{Input,Output},use_cases::riwayat_jeda::{Repository,Error}};
pub struct PostgresPengeringan;
impl Repository for PostgresPengeringan {
 async fn baca(&self,input:&Input)->Result<Output,Error>{
  tokio::time::timeout(std::time::Duration::from_secs(3),crate::persistence::dao::riwayat_jeda_pengeringan::baca(input)).await.map_err(|_|Error::Unavailable)?
 }
}
