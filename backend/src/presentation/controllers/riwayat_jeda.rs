use crate::business::{services::riwayat_jeda::{Input,Output},use_cases::riwayat_jeda::{self as jeda_use_case,Repository,Error}};
pub async fn baca(repo:&impl Repository,input:&Input)->Result<Output,Error>{jeda_use_case::baca(repo,input).await}
