//! What the core knows about the outside feeds: plain trips, and the trait that supplies them.
//! Nothing here (or in the rest of the core) knows about protobuf or the MTA's servers.

use std::future::Future;
use std::time::Duration;

/// One station a train will call at.
pub struct Stop {
    pub stop_id: String,
    /// Unix seconds; 0 if the feed gave no time.
    pub eta: i64,
}

/// One train. Stops are in the order it will make them.
pub struct Trip {
    pub route: String,
    pub stops: Vec<Stop>,
}

/// What one feed gave.
pub struct FeedResult {
    pub name: &'static str,
    pub trips: Result<Vec<Trip>, String>,
    pub bytes: usize,
    pub fetch: Duration,
    pub parse: Duration,
}

/// Anything that implements this is a gateway: the real MTA, recorded files, or a test fake.
pub trait FeedGateway {
    /// One result per feed, in the order of FEEDS. Failures are reported in the result.
    /// (`impl Future + Send` is an async method whose result can cross threads.)
    fn fetch(&self) -> impl Future<Output = Vec<FeedResult>> + Send;
}
