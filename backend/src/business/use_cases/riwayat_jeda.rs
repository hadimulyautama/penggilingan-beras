use crate::business::services::riwayat_jeda::{Input,Output};
#[derive(Debug)]
pub enum Error {Forbidden,Unavailable}
pub trait Repository {
 fn baca(&self,input:&Input)->impl std::future::Future<Output=Result<Output,Error>>+Send;
}
pub async fn baca(repo:&impl Repository,input:&Input)->Result<Output,Error>{
 if !(1..=2147483647).contains(&input.actor)||!(1..=2147483647).contains(&input.account_id)||!(1..=2147483647).contains(&input.session_version)||!(1..=2147483647).contains(&input.process_id)||input.zone.is_empty()||input.zone.len()>80||input.warehouse.is_some_and(|x|x<=0)||input.warehouse_filter.is_some_and(|x|x<=0){return Err(Error::Forbidden)}
 repo.baca(input).await
}
