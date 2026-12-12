use crate::business::{jeda_service::{Input,Output},jeda_use_case::{self,Repository,Error}};
pub async fn baca(repo:&impl Repository,input:&Input)->Result<Output,Error>{jeda_use_case::baca(repo,input).await}
