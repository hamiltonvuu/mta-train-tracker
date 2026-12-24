//! The real MTA realtime feeds, over HTTP.

use std::time::{Duration, Instant};

use super::decode::decode;
use crate::lines::FEEDS;
use crate::trips::{FeedGateway, FeedResult};

pub const MTA_URL: &str = "https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/nyct%2F";

pub struct Mta {
    base_url: String,
    /// One client, so connections are reused between refreshes.
    client: reqwest::Client,
}

impl Mta {
    pub fn new(base_url: String) -> Mta {
        let client = reqwest::Client::builder()
            // One HTTP/1.1 connection per feed, as in Python. A shared HTTP/2 one was slower.
            .http1_only()
            .gzip(true)
            .timeout(Duration::from_secs(10))
            .build()
            .expect("HTTP client");
        Mta { base_url, client }
    }
}

impl FeedGateway for Mta {
    /// In parallel.
    async fn fetch(&self) -> Vec<FeedResult> {
        let tasks: Vec<_> = FEEDS
            .iter()
            .map(|&(name, path)| {
                let url = format!("{}{path}", self.base_url);
                tokio::spawn(fetch_one(self.client.clone(), name, url))
            })
            .collect();
        let mut results = Vec::new();
        for task in tasks {
            results.push(task.await.expect("fetch task"));
        }
        results
    }
}

async fn fetch_one(client: reqwest::Client, name: &'static str, url: String) -> FeedResult {
    let start = Instant::now();
    let data = async {
        let response = client.get(&url).send().await?.error_for_status()?;
        response.bytes().await
    }
    .await
    .map_err(|e: reqwest::Error| e.to_string());
    let fetch = start.elapsed();
    let ms = fetch.as_secs_f64() * 1000.0;
    match &data {
        Ok(d) => println!("mta GET {name}: {} bytes in {ms:.0}ms", d.len()),
        Err(error) => eprintln!("mta GET {name}: failed after {ms:.0}ms: {error}"),
    }

    let fetched = Instant::now();
    let bytes = data.as_ref().map_or(0, |d| d.len());
    FeedResult {
        name,
        trips: data.and_then(|d| decode(&d, None)),
        bytes,
        fetch,
        parse: fetched.elapsed(),
    }
}
