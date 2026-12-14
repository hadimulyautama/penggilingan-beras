use crate::business::{jeda_service::{Input,Output},jeda_use_case::{Repository,Error}};
pub struct PostgresPengeringan;
impl Repository for PostgresPengeringan {
 async fn baca(&self,input:&Input)->Result<Output,Error>{
  tokio::time::timeout(std::time::Duration::from_secs(3),super::jeda_pengeringan_dao::baca(input)).await.map_err(|_|Error::Unavailable)?
 }
}
