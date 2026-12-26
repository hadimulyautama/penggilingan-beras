use crate::business::{services::pengiriman_status::Cuplikan, use_cases::pengiriman_status::Repository};
pub struct StatusPengiriman;
impl Repository for StatusPengiriman {
    async fn baca(&self, id: i32) -> Result<Cuplikan, ()> {
        crate::persistence::dao::pengiriman_status::baca(id).await.map_err(|_| ())
    }
}
