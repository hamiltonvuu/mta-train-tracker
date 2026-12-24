//! The HTTP API over the train cache. Mirrors server.py.

use std::sync::Arc;
use std::time::{Instant, SystemTime, UNIX_EPOCH};

use axum::Router;
use axum::body::{Body, to_bytes};
use axum::extract::{Request, State};
use axum::http::{HeaderMap, StatusCode, header};
use axum::middleware::{self, Next};
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use chrono::SecondsFormat;
use serde::{Deserialize, Serialize};
use serde_json::json;

use crate::arrivals::{Arrival, Query, search};
use crate::board_configs;
use crate::cache::{Cache, Stats, milliseconds};
use crate::docs;
use crate::gateways::postgres::Boards;
use crate::lines::{Borough, Direction, Line};
use crate::station::Station;

/// Bytes; a real search is under 200.
pub(crate) const MAX_BODY: usize = 10_000;
const NOT_READY: &str = "still loading the first set of feeds";

// The field types check themselves as serde decodes them, so an unknown name is
// refused before any of our code sees it.

/// Searches name boroughs "MANHATTAN", but replies say "Manhattan".
#[derive(Deserialize)]
#[serde(try_from = "String")]
struct BoroughName(Borough);

impl TryFrom<String> for BoroughName {
    type Error = String;
    fn try_from(name: String) -> Result<Self, String> {
        let borough = Borough::from_name(&name);
        borough
            .map(BoroughName)
            .ok_or_else(|| format!("unknown borough: {name}"))
    }
}

/// The body of POST /search-arrivals.
/// A misspelled filter would otherwise be ignored and return too many trains.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct SearchRequest {
    station: Station,
    direction: Option<Direction>,
    toward: Option<BoroughName>,
    lines: Option<Vec<Line>>,
    within_minutes: Option<f64>,
}

#[derive(Serialize)]
struct SearchResponse<'a> {
    arrivals: Vec<ArrivalJson<'a>>,
}

#[derive(Serialize)]
struct ArrivalJson<'a> {
    train: &'a str,
    toward: Option<Borough>,
    destination: &'a str,
    eta: String,
}

#[derive(Serialize)]
struct StatusResponse {
    #[serde(flatten)]
    stats: Stats,
    next_refresh_in: f64,
    refresh_seconds: f64,
}

/// Reads and checks a request body.
fn parse_search(body: &[u8]) -> Result<Query, String> {
    // Through Value first: serde would also accept an array as a struct.
    let value: serde_json::Value = serde_json::from_slice(body).map_err(|e| e.to_string())?;
    if !value.is_object() {
        return Err("the body must be a JSON object".to_string());
    }
    check_search(value)
}

/// Checks one search, given as a JSON object.
pub(crate) fn check_search(value: serde_json::Value) -> Result<Query, String> {
    // Serde lists every possible value after an unknown one: hundreds, for stations.
    let request = SearchRequest::deserialize(value).map_err(|e| {
        let message = e.to_string();
        message
            .split(", expected")
            .next()
            .unwrap_or(&message)
            .to_string()
    })?;
    Ok(Query {
        station: request.station,
        direction: request.direction,
        toward: request.toward.map(|b| b.0),
        lines: request.lines,
        within_minutes: request.within_minutes,
    })
}

fn serialize(found: &[Arrival]) -> Vec<u8> {
    let arrivals = found
        .iter()
        .map(|a| ArrivalJson {
            train: &a.train,
            toward: a.toward,
            destination: &a.destination,
            eta: a.eta.to_rfc3339_opts(SecondsFormat::Secs, false),
        })
        .collect();
    serde_json::to_vec(&SearchResponse { arrivals }).expect("these types always encode")
}

pub(crate) fn json_response(status: StatusCode, data: Vec<u8>) -> Response {
    (status, [(header::CONTENT_TYPE, "application/json")], data).into_response()
}

pub(crate) fn fail(status: StatusCode, message: &str) -> Response {
    json_response(status, json!({ "error": message }).to_string().into_bytes())
}

async fn search_arrivals(State(cache): State<Arc<Cache>>, body: Body) -> Response {
    let Ok(body) = to_bytes(body, MAX_BODY).await else {
        let message = format!("send a JSON body of at most {MAX_BODY} bytes");
        return fail(StatusCode::BAD_REQUEST, &message);
    };
    let Some(snapshot) = cache.current() else {
        return fail(StatusCode::SERVICE_UNAVAILABLE, NOT_READY);
    };

    let start = Instant::now();
    let query = match parse_search(&body) {
        Ok(query) => query,
        Err(message) => return fail(StatusCode::BAD_REQUEST, &message),
    };
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .expect("clock")
        .as_secs_f64();
    let found = search(&snapshot.index, &query, now);
    let looked_up = Instant::now();
    let data = serialize(&found);
    let timing = format!(
        "lookup;dur={:.4}, serialize;dur={:.4}",
        milliseconds(looked_up - start),
        milliseconds(looked_up.elapsed()),
    );
    let mut response = json_response(StatusCode::OK, data);
    let value = timing.parse().expect("plain ASCII");
    response.headers_mut().insert("Server-Timing", value);
    response
}

async fn status(State(cache): State<Arc<Cache>>) -> Response {
    let Some(snapshot) = cache.current() else {
        return fail(StatusCode::SERVICE_UNAVAILABLE, NOT_READY);
    };
    let body = StatusResponse {
        stats: snapshot.stats.clone(),
        next_refresh_in: snapshot
            .next_at
            .saturating_duration_since(Instant::now())
            .as_secs_f64(),
        refresh_seconds: cache.every.as_secs_f64(),
    };
    json_response(StatusCode::OK, serde_json::to_vec(&body).expect("encodes"))
}

async fn use_post() -> Response {
    fail(StatusCode::METHOD_NOT_ALLOWED, "use POST with a JSON body")
}

async fn not_found() -> Response {
    fail(
        StatusCode::NOT_FOUND,
        "try POST /search-arrivals or GET /status",
    )
}

/// Whether the request carries `Authorization: Bearer <token>`.
fn authorized(headers: &HeaderMap, token: &str) -> bool {
    let given = headers
        .get(header::AUTHORIZATION)
        .and_then(|value| value.as_bytes().strip_prefix(b"Bearer "));
    // Compare every byte, so the time taken doesn't reveal how much of a guess was right.
    given.is_some_and(|given| {
        given.len() == token.len()
            && given
                .iter()
                .zip(token.as_bytes())
                .fold(0, |diff, (a, b)| diff | (a ^ b))
                == 0
    })
}

/// Refuses requests without the token. /status stays open for health checks, and the docs for browsers.
async fn require_token(State(token): State<Arc<str>>, request: Request, next: Next) -> Response {
    let path = request.uri().path();
    if path == "/status" || docs::is_docs(path) || authorized(request.headers(), &token) {
        return next.run(request).await;
    }
    fail(StatusCode::UNAUTHORIZED, "missing or wrong bearer token")
}

/// With no token, anyone may call, but /board-configs stays off: it can be written to.
pub fn router(cache: Arc<Cache>, token: Option<String>, boards: Option<Arc<Boards>>) -> Router {
    let boards = boards.filter(|_| token.is_some());
    let router = Router::new()
        .route("/search-arrivals", post(search_arrivals).fallback(use_post))
        .route("/status", get(status).fallback(not_found))
        .fallback(not_found)
        .with_state(cache)
        .merge(board_configs::router(boards))
        .merge(docs::router());
    match token {
        Some(token) => router.layer(middleware::from_fn_with_state(
            Arc::<str>::from(token),
            require_token,
        )),
        None => router,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_exact_bearer_token_is_accepted() {
        let with = |value: &str| {
            let mut headers = HeaderMap::new();
            headers.insert(header::AUTHORIZATION, value.parse().unwrap());
            authorized(&headers, "secret")
        };
        assert!(with("Bearer secret"));
        for wrong in [
            "Bearer secreT",
            "Bearer secret2",
            "Bearer ",
            "secret",
            "Basic secret",
        ] {
            assert!(!with(wrong), "{wrong}");
        }
        assert!(!authorized(&HeaderMap::new(), "secret"));
    }
}
