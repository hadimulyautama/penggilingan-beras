use laravel::prelude::*;
pub async fn status(request: Request) -> Response {
    super::controllers::status(request).await
}
