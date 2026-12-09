use crate::pengiriman_status::business::{services::Cuplikan, use_cases::Repository};
pub struct StatusPengiriman;
impl Repository for StatusPengiriman {
    async fn baca(&self, id: i32) -> Result<Cuplikan, ()> {
        super::dao::baca(id).await.map_err(|_| ())
    }
}
