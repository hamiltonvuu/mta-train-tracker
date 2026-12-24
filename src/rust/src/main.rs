//! Fetch every MTA feed each 30 seconds and serve arrivals from memory.
//!
//!     cargo run --release
//!
//! Set API_TOKEN to require `Authorization: Bearer <token>` on everything but /status.
//! With DATABASE_URL set too, /board-configs saves boards in Postgres.
//!
//!     curl localhost:8902/search-arrivals -d '{"station": "QUEENS_PLAZA", "within_minutes": 10}'

mod arrivals;
mod board_configs;
mod cache;
mod docs;
mod gateways;
mod lines;
mod server;
mod station;
mod stations;
mod trips;

use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use axum::serve::ListenerExt;
use clap::Parser;

use crate::gateways::fixtures::Fixtures;
use crate::gateways::mta::{MTA_URL, Mta};
use crate::gateways::postgres::Boards;

#[derive(Parser)]
struct Args {
    /// 0.0.0.0 lets other devices on your network connect
    #[arg(long, default_value = "127.0.0.1")]
    host: String,
    #[arg(long, default_value_t = 8902)]
    port: u16,
    /// Base URL to fetch feeds from
    #[arg(long, default_value = MTA_URL)]
    feeds: String,
    /// Folder of recorded feeds to use instead of any URL
    #[arg(long)]
    fixtures: Option<PathBuf>,
    /// Unix time to replay the recording from [default: now]
    #[arg(long)]
    fixture_start: Option<i64>,
    /// Seconds between refreshes
    #[arg(long, default_value_t = 30.0)]
    refresh: f64,
}

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args = Args::parse();
    // Bind first, so a taken port fails right away.
    let listener = tokio::net::TcpListener::bind((args.host.as_str(), args.port)).await?;
    println!("serving on http://{}", listener.local_addr()?);

    let cache = Arc::new(cache::Cache::new(Duration::from_secs_f64(args.refresh)));
    // Each gateway is its own type, so each gets its own copy of the generic refresh loop.
    match args.fixtures {
        Some(dir) => {
            let gateway = Fixtures::new(dir, args.fixture_start);
            tokio::spawn(cache::refresh_forever(cache.clone(), gateway));
        }
        None => {
            tokio::spawn(cache::refresh_forever(cache.clone(), Mta::new(args.feeds)));
        }
    }

    // Without nodelay, small replies can wait about 40ms.
    let listener = listener.tap_io(|stream| {
        let _ = stream.set_nodelay(true);
    });
    // From the environment, not a flag, so it doesn't show in the process list.
    let token = std::env::var("API_TOKEN").ok().filter(|t| !t.is_empty());
    println!("auth: {}", if token.is_some() { "on" } else { "off" });
    // Holds the password, so it too comes from the environment and is never printed.
    let boards = match std::env::var("DATABASE_URL").ok().filter(|u| !u.is_empty()) {
        Some(url) => Some(Arc::new(Boards::new(&url)?)),
        None => None,
    };
    let saving = token.is_some() && boards.is_some();
    println!("board configs: {}", if saving { "on" } else { "off" });
    // Migrate now rather than on the first request. If it fails, that request retries.
    if let Some(boards) = boards.clone() {
        tokio::spawn(async move {
            match boards.ready().await {
                Ok(_) => println!("postgres: ready"),
                Err(error) => eprintln!("postgres: not ready: {error}"),
            }
        });
    }
    axum::serve(listener, server::router(cache, token, boards)).await?;
    Ok(())
}
