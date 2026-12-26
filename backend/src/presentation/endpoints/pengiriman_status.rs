use laravel::prelude::*;
pub async fn status(request: Request) -> Response {
    crate::presentation::controllers::pengiriman_status::status(request).await
}
