//! Recorded feeds read from files, in place of the MTA. See tests/fixtures/.

use std::path::PathBuf;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use super::decode::decode;
use crate::lines::FEEDS;
use crate::trips::{FeedGateway, FeedResult};

pub struct Fixtures {
    dir: PathBuf,
    start: i64,
}

impl Fixtures {
    /// The recording is replayed as if it was taken at `start` (Unix seconds, default now).
    pub fn new(dir: PathBuf, start: Option<i64>) -> Fixtures {
        let now = || SystemTime::now().duration_since(UNIX_EPOCH).expect("clock");
        let start = start.unwrap_or_else(|| now().as_secs() as i64);
        Fixtures { dir, start }
    }
}

impl FeedGateway for Fixtures {
    async fn fetch(&self) -> Vec<FeedResult> {
        FEEDS
            .iter()
            .map(|&(name, path)| {
                let began = Instant::now();
                let data = std::fs::read(self.dir.join(format!("{path}.pb")));
                let fetch = began.elapsed();
                let bytes = data.as_ref().map_or(0, Vec::len);
                match &data {
                    Ok(_) => println!("fixtures read {name}: {bytes} bytes"),
                    Err(error) => eprintln!("fixtures read {name}: failed: {error}"),
                }
                let read = Instant::now();
                let trips = data
                    .map_err(|e| e.to_string())
                    .and_then(|d| decode(&d, Some(self.start)));
                let parse = if trips.is_ok() {
                    read.elapsed()
                } else {
                    Duration::ZERO
                };
                FeedResult {
                    name,
                    trips,
                    bytes,
                    fetch,
                    parse,
                }
            })
            .collect()
    }
}
