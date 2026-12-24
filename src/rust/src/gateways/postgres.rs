//! Board configs in Postgres. Only this file knows the table.

use std::time::{Duration, Instant};

use chrono::{DateTime, Utc};
use serde::Serialize;
use serde_json::Value;
use sqlx::migrate::Migrator;
use sqlx::postgres::{PgPool, PgPoolOptions};
use sqlx::types::Json;
use tokio::sync::OnceCell;
use uuid::Uuid;

static MIGRATOR: Migrator = sqlx::migrate!("../database/migrations");

/// A saved board, as the API returns it.
#[derive(Serialize, sqlx::FromRow)]
pub struct Board {
    pub id: i32,
    pub key: Uuid,
    pub name: String,
    pub description: String,
    pub search_query: Json<Value>,
    pub search_query_version: i16,
    pub version: i32,
    pub created_at: DateTime<Utc>,
    pub updated_at: DateTime<Utc>,
}

/// What a caller may set.
pub struct Draft {
    pub name: String,
    pub description: String,
    pub search_query: Value,
    pub search_query_version: i16,
}

pub enum Replaced {
    Saved(Board),
    /// Someone else saved since the version that was edited.
    Stale,
    Missing,
}

pub struct Boards {
    pool: PgPool,
    migrated: OnceCell<()>,
}

macro_rules! columns {
    () => {
        "id, key, name, description, search_query, search_query_version, \
         version, created_at, updated_at"
    };
}

impl Boards {
    /// Connects on first use, so trains are still served while the database is down.
    pub fn new(url: &str) -> Result<Boards, sqlx::Error> {
        let pool = PgPoolOptions::new()
            .max_connections(5)
            .acquire_timeout(Duration::from_secs(5))
            .connect_lazy(url)?;
        Ok(Boards {
            pool,
            migrated: OnceCell::new(),
        })
    }

    /// The pool, once the tables are up to date. A failure is retried on the next call.
    pub async fn ready(&self) -> Result<&PgPool, sqlx::Error> {
        self.migrated
            .get_or_try_init(|| async { MIGRATOR.run(&self.pool).await })
            .await?;
        Ok(&self.pool)
    }

    pub async fn create(&self, draft: Draft) -> Result<Board, sqlx::Error> {
        let pool = self.ready().await?;
        let start = Instant::now();
        let result = sqlx::query_as(concat!(
            "INSERT INTO boards (name, description, search_query, search_query_version) \
             VALUES ($1, $2, $3, $4) RETURNING ",
            columns!()
        ))
        .bind(draft.name)
        .bind(draft.description)
        .bind(Json(draft.search_query))
        .bind(draft.search_query_version)
        .fetch_one(pool)
        .await;
        log("insert board", start, &result);
        result
    }

    pub async fn get(&self, key: Uuid) -> Result<Option<Board>, sqlx::Error> {
        let pool = self.ready().await?;
        let start = Instant::now();
        let result = sqlx::query_as(concat!(
            "SELECT ",
            columns!(),
            " FROM boards WHERE key = $1"
        ))
        .bind(key)
        .fetch_optional(pool)
        .await;
        log("select board", start, &result);
        result
    }

    /// Every board, oldest first.
    pub async fn list(&self) -> Result<Vec<Board>, sqlx::Error> {
        let pool = self.ready().await?;
        let start = Instant::now();
        let result = sqlx::query_as(concat!("SELECT ", columns!(), " FROM boards ORDER BY id"))
            .fetch_all(pool)
            .await;
        log("list boards", start, &result);
        result
    }

    /// False if there was no such board.
    pub async fn delete(&self, key: Uuid) -> Result<bool, sqlx::Error> {
        let pool = self.ready().await?;
        let start = Instant::now();
        let result = sqlx::query("DELETE FROM boards WHERE key = $1")
            .bind(key)
            .execute(pool)
            .await;
        log("delete board", start, &result);
        Ok(result?.rows_affected() > 0)
    }

    /// Saves only if the board is still at `version`.
    pub async fn replace(
        &self,
        key: Uuid,
        version: i32,
        draft: Draft,
    ) -> Result<Replaced, sqlx::Error> {
        let pool = self.ready().await?;
        let start = Instant::now();
        let result: Result<Option<Board>, _> = sqlx::query_as(concat!(
            "UPDATE boards SET name = $3, description = $4, search_query = $5, \
             search_query_version = $6, version = version + 1, updated_at = now() \
             WHERE key = $1 AND version = $2 RETURNING ",
            columns!()
        ))
        .bind(key)
        .bind(version)
        .bind(draft.name)
        .bind(draft.description)
        .bind(Json(draft.search_query))
        .bind(draft.search_query_version)
        .fetch_optional(pool)
        .await;
        log("update board", start, &result);
        Ok(match result? {
            Some(board) => Replaced::Saved(board),
            None if self.get(key).await?.is_some() => Replaced::Stale,
            None => Replaced::Missing,
        })
    }
}

fn log<T>(what: &str, start: Instant, result: &Result<T, sqlx::Error>) {
    let ms = start.elapsed().as_secs_f64() * 1000.0;
    match result {
        Ok(_) => println!("postgres {what}: ok in {ms:.0}ms"),
        Err(error) => eprintln!("postgres {what}: failed after {ms:.0}ms: {error}"),
    }
}
