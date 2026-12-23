//! Every upcoming train, held in memory. Mirrors cache.py.

use std::sync::{Arc, RwLock};
use std::time::{Duration, Instant};

use chrono::{SecondsFormat, Utc};
use chrono_tz::America::New_York;
use serde::Serialize;

use crate::arrivals::{Index, build_index, size};
use crate::lines::FEEDS;
use crate::trips::{FeedGateway, Trip};

/// How long to keep using a failing feed's last good answer.
const MAX_FEED_AGE: Duration = Duration::from_secs(300);

/// What the last refresh cost. Times are in milliseconds.
#[derive(Clone, Serialize)]
pub struct Stats {
    pub refreshed_at: String,
    /// Wall time for all feeds together.
    pub download_ms: f64,
    /// Decoding the feeds, summed.
    pub parse_ms: f64,
    /// Regrouping trains by station and direction.
    pub index_ms: f64,
    pub kilobytes: f64,
    pub feeds_ok: usize,
    pub feeds_total: usize,
    pub stations: usize,
    pub arrivals: usize,
}

/// The result of one refresh. It is never changed after it is published.
pub struct Snapshot {
    pub index: Index,
    pub stats: Stats,
    /// When the next refresh is due.
    pub next_at: Instant,
}

/// Written by one task and read by many. Each refresh swaps in a whole new snapshot,
/// so the lock is only ever held long enough to copy a pointer.
pub struct Cache {
    pub every: Duration,
    current: RwLock<Option<Arc<Snapshot>>>,
}

impl Cache {
    pub fn new(every: Duration) -> Cache {
        Cache {
            every,
            current: RwLock::new(None),
        }
    }

    /// None until the first refresh has finished.
    pub fn current(&self) -> Option<Arc<Snapshot>> {
        self.current.read().expect("cache lock").clone()
    }
}

pub fn milliseconds(duration: Duration) -> f64 {
    duration.as_secs_f64() * 1000.0
}

pub async fn refresh_forever(cache: Arc<Cache>, gateway: impl FeedGateway) {
    // Each feed's last good answer, in the same order as FEEDS.
    let mut last_good: LastGood = FEEDS.iter().map(|_| None).collect();
    let mut ticker = tokio::time::interval(cache.every);
    loop {
        ticker.tick().await; // the first tick is immediate
        refresh(&cache, &gateway, &mut last_good).await;
    }
}

/// Each feed's last good answer, in the same order as FEEDS.
type LastGood = Vec<Option<(Instant, Vec<Trip>)>>;

async fn refresh(cache: &Cache, gateway: &impl FeedGateway, last_good: &mut LastGood) {
    let start = Instant::now();
    let results = gateway.fetch().await;
    let download = start.elapsed();

    let (mut parse, mut bytes, mut ok) = (Duration::ZERO, 0, 0);
    for (result, last) in results.into_iter().zip(last_good.iter_mut()) {
        parse += result.parse;
        bytes += result.bytes;
        match result.trips {
            Ok(trips) => {
                ok += 1;
                *last = Some((Instant::now(), trips));
            }
            Err(error) => eprintln!(
                "feed {} failed after {:.0}ms: {error}",
                result.name,
                milliseconds(result.fetch)
            ),
        }
    }
    let usable = last_good
        .iter()
        .flatten()
        .filter(|(at, _)| at.elapsed() <= MAX_FEED_AGE)
        .flat_map(|(_, trips)| trips);

    let indexing = Instant::now();
    let index = build_index(usable);
    let indexed = indexing.elapsed();

    let (stations, arrivals) = size(&index);
    let stats = Stats {
        refreshed_at: Utc::now()
            .with_timezone(&New_York)
            .to_rfc3339_opts(SecondsFormat::Micros, false),
        download_ms: milliseconds(download),
        parse_ms: milliseconds(parse),
        index_ms: milliseconds(indexed),
        kilobytes: bytes as f64 / 1024.0,
        feeds_ok: ok,
        feeds_total: FEEDS.len(),
        stations,
        arrivals,
    };
    println!(
        "refreshed: {arrivals} arrivals at {stations} stations from {ok}/{} feeds, {:.0} KB \
             (download {:.0}ms, parse {:.1}ms, index {:.1}ms)",
        FEEDS.len(),
        stats.kilobytes,
        stats.download_ms,
        stats.parse_ms,
        stats.index_ms,
    );
    let snapshot = Snapshot {
        index,
        stats,
        next_at: start + cache.every,
    };
    *cache.current.write().expect("cache lock") = Some(Arc::new(snapshot));
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::trips::{FeedResult, Stop};

    /// A gateway that gives one train, or fails.
    struct Fake {
        fail: bool,
    }

    impl FeedGateway for Fake {
        async fn fetch(&self) -> Vec<FeedResult> {
            let stop = |id: &str, eta| Stop {
                stop_id: id.into(),
                eta,
            };
            let train = Trip {
                route: "7".into(),
                stops: vec![stop("718N", 2_000_000_000), stop("701N", 2_000_000_900)],
            };
            vec![FeedResult {
                name: "NUMBERED",
                trips: if self.fail {
                    Err("boom".into())
                } else {
                    Ok(vec![train])
                },
                bytes: 0,
                fetch: Duration::ZERO,
                parse: Duration::ZERO,
            }]
        }
    }

    #[tokio::test]
    async fn a_failing_feed_keeps_its_last_trains() {
        let cache = Cache::new(Duration::from_secs(1));
        let mut last_good: LastGood = vec![None];
        refresh(&cache, &Fake { fail: false }, &mut last_good).await;
        refresh(&cache, &Fake { fail: true }, &mut last_good).await;
        let stats = &cache.current().expect("refreshed").stats;
        assert_eq!((stats.feeds_ok, stats.arrivals), (0, 1));
    }
}
