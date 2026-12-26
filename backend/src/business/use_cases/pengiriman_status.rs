use crate::business::services::pengiriman_status::{Cuplikan, Status, ringkas};
pub trait Repository {
    async fn baca(&self, id: i32) -> Result<Cuplikan, ()>;
}
pub async fn baca(repo: &impl Repository, id: i32) -> Result<Status, ()> {
    if id <= 0 {
        return Err(());
    }
    Ok(ringkas(id, repo.baca(id).await?))
}
