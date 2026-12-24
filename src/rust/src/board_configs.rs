//! /board-configs: saved boards. Each slot is a search plus the rows it takes on the sign.

use std::sync::Arc;

use axum::Router;
use axum::body::{Body, to_bytes};
use axum::extract::{Path, State};
use axum::http::{HeaderMap, StatusCode, header};
use axum::response::{IntoResponse, Response};
use axum::routing::{any, get};
use serde::Deserialize;
use serde_json::{Value, json};
use uuid::Uuid;

use crate::gateways::postgres::{Board, Boards, Draft, Replaced};
use crate::server::{MAX_BODY, check_search, json_response};

/// The sign has this many rows.
const ROWS: u64 = 4;
const DEFAULT_ROWS: u64 = 2;
const MAX_MINUTES: f64 = 180.0;
/// The only shape of `search_query` so far.
const VERSION: i16 = 1;

/// Every way a request can fail. The body is `{"error": "...", "code": "..."}`.
#[derive(Debug)]
enum Error {
    Invalid(String),
    TooLarge,
    NotFound,
    VersionConflict,
    MethodNotAllowed,
    NotConfigured,
    Database(sqlx::Error),
}

impl From<sqlx::Error> for Error {
    fn from(error: sqlx::Error) -> Error {
        Error::Database(error)
    }
}

impl IntoResponse for Error {
    fn into_response(self) -> Response {
        use StatusCode as S;
        let (status, code, message) = match self {
            Error::Invalid(message) => (S::BAD_REQUEST, "invalid_request", message),
            Error::TooLarge => (
                S::PAYLOAD_TOO_LARGE,
                "too_large",
                format!("send a JSON body of at most {MAX_BODY} bytes"),
            ),
            Error::NotFound => (S::NOT_FOUND, "not_found", "no config with that key".into()),
            Error::VersionConflict => (
                S::CONFLICT,
                "version_conflict",
                "the config changed since that version; read it again".into(),
            ),
            Error::MethodNotAllowed => (
                S::METHOD_NOT_ALLOWED,
                "method_not_allowed",
                "use GET or POST /board-configs, or GET, PUT, PATCH or DELETE /board-configs/{key}"
                    .into(),
            ),
            Error::NotConfigured => (
                S::SERVICE_UNAVAILABLE,
                "not_configured",
                "board configs need DATABASE_URL and API_TOKEN".into(),
            ),
            Error::Database(error) => {
                // Logged here; the caller isn't told the details.
                eprintln!("postgres: {error}");
                (
                    S::SERVICE_UNAVAILABLE,
                    "database_unavailable",
                    "database unavailable".into(),
                )
            }
        };
        let body = json!({ "error": message, "code": code });
        json_response(status, body.to_string().into_bytes())
    }
}

type Result<T = Response> = std::result::Result<T, Error>;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    name: String,
    #[serde(default)]
    description: String,
    search_query: Value,
    search_query_version: Option<i16>,
    /// The version being edited. Only for PUT.
    version: Option<i32>,
}

/// The body of PATCH: only the fields to change.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Changes {
    name: Option<String>,
    description: Option<String>,
    search_query: Option<Value>,
    search_query_version: Option<i16>,
    version: i32,
}

/// The saved board with the changes applied, as a whole request to check again.
fn merge(board: Board, changes: Changes) -> Request {
    Request {
        name: changes.name.unwrap_or(board.name),
        description: changes.description.unwrap_or(board.description),
        search_query: changes.search_query.unwrap_or(board.search_query.0),
        search_query_version: changes
            .search_query_version
            .or(Some(board.search_query_version)),
        version: Some(changes.version),
    }
}

/// A one-off search can be odd and just find nothing; a saved one shouldn't be.
fn check_saved(slot: &serde_json::Map<String, Value>) -> std::result::Result<(), String> {
    let set = |name: &str| slot.get(name).filter(|value| !value.is_null());
    if set("direction").is_some() && set("toward").is_some() {
        return Err("use direction or toward, not both".to_string());
    }
    if let Some(lines) = set("lines").and_then(Value::as_array) {
        if lines.is_empty() {
            return Err("leave lines out to mean every line".to_string());
        }
        if (1..lines.len()).any(|i| lines[..i].contains(&lines[i])) {
            return Err("lines must not repeat".to_string());
        }
    }
    if let Some(minutes) = set("within_minutes").and_then(Value::as_f64)
        && !(1.0..=MAX_MINUTES).contains(&minutes)
    {
        return Err(format!("within_minutes must be 1 to {MAX_MINUTES}"));
    }
    Ok(())
}

/// Checks `{"slots": [...]}` and fills in each slot's default rows.
fn check_slots(mut query: Value) -> std::result::Result<Value, String> {
    let object = query
        .as_object_mut()
        .ok_or("search_query must be an object")?;
    if object.keys().any(|k| k != "slots") {
        return Err("search_query only has \"slots\"".to_string());
    }
    let slots = object
        .get_mut("slots")
        .and_then(Value::as_array_mut)
        .filter(|slots| (1..=ROWS as usize).contains(&slots.len()))
        .ok_or("slots must be a list of 1 to 4 searches")?;
    let mut total = 0;
    for (number, slot) in slots.iter_mut().enumerate() {
        let at = |message: String| format!("slot {}: {message}", number + 1);
        let fields = slot
            .as_object_mut()
            .ok_or_else(|| at("must be an object".to_string()))?;
        let rows = match fields.remove("rows") {
            None => DEFAULT_ROWS,
            Some(rows) => rows
                .as_u64()
                .filter(|rows| (1..=ROWS).contains(rows))
                .ok_or_else(|| at("rows must be 1 to 4".to_string()))?,
        };
        // Everything else follows the rules of /search-arrivals, plus some for a saved board.
        check_search(Value::Object(fields.clone())).map_err(&at)?;
        check_saved(fields).map_err(at)?;
        fields.insert("rows".to_string(), rows.into());
        total += rows;
    }
    if total > ROWS {
        return Err(format!(
            "the slots take {total} rows, but the sign has {ROWS}"
        ));
    }
    Ok(query)
}

fn parse(body: &[u8]) -> std::result::Result<(Draft, Option<i32>), String> {
    check(serde_json::from_slice(body).map_err(|e| e.to_string())?)
}

fn check(request: Request) -> std::result::Result<(Draft, Option<i32>), String> {
    let name = request.name.trim().to_string();
    if !(1..=50).contains(&name.chars().count()) {
        return Err("name must be 1 to 50 characters".to_string());
    }
    if request.description.chars().count() > 200 {
        return Err("description must be at most 200 characters".to_string());
    }
    // Postgres can't store this character in text or jsonb.
    if request.name.contains('\0') || request.description.contains('\0') {
        return Err("text must not contain NUL characters".to_string());
    }
    let version = request.search_query_version.unwrap_or(VERSION);
    if version != VERSION {
        return Err(format!("search_query_version must be {VERSION}"));
    }
    let draft = Draft {
        name,
        description: request.description,
        search_query: check_slots(request.search_query)?,
        search_query_version: version,
    };
    Ok((draft, request.version))
}

async fn bytes(body: Body) -> Result<Vec<u8>> {
    let body = to_bytes(body, MAX_BODY)
        .await
        .map_err(|_| Error::TooLarge)?;
    Ok(body.to_vec())
}

async fn read_body(body: Body) -> Result<(Draft, Option<i32>)> {
    parse(&bytes(body).await?).map_err(Error::Invalid)
}

/// A key that isn't a UUID can't be anyone's.
fn key_from(text: &str) -> Result<Uuid> {
    Uuid::parse_str(text).map_err(|_| Error::NotFound)
}

fn etag(board: &Board) -> String {
    format!("\"{}\"", board.version)
}

fn show(status: StatusCode, board: &Board) -> Response {
    let data = serde_json::to_vec(board).expect("a board always encodes");
    let mut response = json_response(status, data);
    let tag = etag(board).parse().expect("plain ASCII");
    response.headers_mut().insert(header::ETAG, tag);
    response
}

async fn create(State(boards): State<Arc<Boards>>, body: Body) -> Result {
    let (draft, version) = read_body(body).await?;
    if version.is_some() {
        return Err(Error::Invalid("a new config has no version".into()));
    }
    let board = boards.create(draft).await?;
    Ok(show(StatusCode::CREATED, &board))
}

async fn list(State(boards): State<Arc<Boards>>) -> Result {
    let all = boards.list().await?;
    let data = serde_json::to_vec(&json!({ "board_configs": all })).expect("boards encode");
    Ok(json_response(StatusCode::OK, data))
}

async fn read(
    State(boards): State<Arc<Boards>>,
    Path(key): Path<String>,
    headers: HeaderMap,
) -> Result {
    let board = boards.get(key_from(&key)?).await?.ok_or(Error::NotFound)?;
    let tag = etag(&board);
    let known = headers.get(header::IF_NONE_MATCH);
    if known.is_some_and(|known| known.as_bytes() == tag.as_bytes()) {
        return Ok((StatusCode::NOT_MODIFIED, [(header::ETAG, tag)]).into_response());
    }
    Ok(show(StatusCode::OK, &board))
}

/// Writes `draft` over the board, if it is still at `version`.
async fn save(boards: &Boards, key: Uuid, version: i32, draft: Draft) -> Result {
    match boards.replace(key, version, draft).await? {
        Replaced::Saved(board) => Ok(show(StatusCode::OK, &board)),
        Replaced::Stale => Err(Error::VersionConflict),
        Replaced::Missing => Err(Error::NotFound),
    }
}

async fn replace(State(boards): State<Arc<Boards>>, Path(key): Path<String>, body: Body) -> Result {
    let key = key_from(&key)?;
    let (draft, version) = read_body(body).await?;
    let version =
        version.ok_or_else(|| Error::Invalid("send the version you are editing".into()))?;
    save(&boards, key, version, draft).await
}

async fn change(State(boards): State<Arc<Boards>>, Path(key): Path<String>, body: Body) -> Result {
    let key = key_from(&key)?;
    let changes: Changes = serde_json::from_slice(&bytes(body).await?)
        .map_err(|error| Error::Invalid(error.to_string()))?;
    if changes.name.is_none()
        && changes.description.is_none()
        && changes.search_query.is_none()
        && changes.search_query_version.is_none()
    {
        return Err(Error::Invalid("nothing to change".into()));
    }
    let version = changes.version;
    let board = boards.get(key).await?.ok_or(Error::NotFound)?;
    if board.version != version {
        return Err(Error::VersionConflict);
    }
    let (draft, _) = check(merge(board, changes)).map_err(Error::Invalid)?;
    // Saving checks the version again, in case of a write in between.
    save(&boards, key, version, draft).await
}

async fn remove(State(boards): State<Arc<Boards>>, Path(key): Path<String>) -> Result {
    if !boards.delete(key_from(&key)?).await? {
        return Err(Error::NotFound);
    }
    Ok(StatusCode::NO_CONTENT.into_response())
}

async fn wrong_method() -> Error {
    Error::MethodNotAllowed
}

async fn not_configured() -> Error {
    Error::NotConfigured
}

/// With no store, the routes answer 503.
pub fn router(boards: Option<Arc<Boards>>) -> Router {
    match boards {
        Some(boards) => Router::new()
            .route(
                "/board-configs",
                get(list).post(create).fallback(wrong_method),
            )
            .route(
                "/board-configs/{key}",
                get(read)
                    .put(replace)
                    .patch(change)
                    .delete(remove)
                    .fallback(wrong_method),
            )
            .with_state(boards),
        None => Router::new()
            .route("/board-configs", any(not_configured))
            .route("/board-configs/{key}", any(not_configured)),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn slot(rows: u64) -> Value {
        json!({ "station": "QUEENS_PLAZA", "rows": rows })
    }

    #[test]
    fn rows_default_to_two() {
        let query = json!({ "slots": [{ "station": "QUEENS_PLAZA" }] });
        assert_eq!(check_slots(query).unwrap()["slots"][0]["rows"], 2);
    }

    #[test]
    fn slots_must_fit_the_sign() {
        assert!(check_slots(json!({ "slots": [slot(2), slot(1), slot(1)] })).is_ok());
        for slots in [
            json!([]),
            json!([slot(3), slot(2)]),
            json!([slot(0)]),
            json!([slot(1), slot(1), slot(1), slot(1), slot(1)]),
            json!([{ "station": "NOPE" }]),
            json!([{ "station": "QUEENS_PLAZA", "direction": "N", "toward": "QUEENS" }]),
            json!([{ "station": "QUEENS_PLAZA", "lines": [] }]),
            json!([{ "station": "QUEENS_PLAZA", "lines": ["N", "N"] }]),
            json!([{ "station": "QUEENS_PLAZA", "within_minutes": 0 }]),
            json!([{ "station": "QUEENS_PLAZA", "within_minutes": 500 }]),
            json!([{ "station": "QUEENS_PLAZA", "towards": "MANHATTAN" }]),
        ] {
            assert!(check_slots(json!({ "slots": slots })).is_err(), "{slots}");
        }
        assert!(check_slots(json!({ "slots": [slot(1)], "extra": 1 })).is_err());
    }
}
