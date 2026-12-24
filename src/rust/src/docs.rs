//! Swagger UI at /docs, showing openapi.json. Update that file when the API changes.

use axum::Router;
use utoipa_swagger_ui::{Config, SwaggerUi};

/// Whether a path is part of the docs, which load without a token.
pub fn is_docs(path: &str) -> bool {
    path == "/docs" || path.starts_with("/docs/") || path == "/openapi.json"
}

pub fn router() -> Router {
    let spec = serde_json::from_str(include_str!("openapi.json")).expect("openapi.json");
    SwaggerUi::new("/docs")
        .external_url_unchecked("/openapi.json", spec)
        .config(Config::from("/openapi.json").try_it_out_enabled(true))
        .into()
}
