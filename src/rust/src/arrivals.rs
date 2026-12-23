//! Turns the feeds, which are organised by train, into arrivals by station. Mirrors arrivals.py.

use std::collections::{HashMap, HashSet};
use std::sync::Arc;

use chrono::{DateTime, TimeZone};
use chrono_tz::{America::New_York, Tz};

use crate::lines::{Borough, Direction, route_ids};
use crate::stations::STATIONS;
use crate::trips::{Stop, Trip};

pub struct Arrival {
    /// `Arc<str>` is a shared string: cloning it bumps a counter instead of copying text.
    /// A train's name and destination appear at every one of its stops.
    pub train: Arc<str>,
    /// The train's last stop.
    pub destination: Arc<str>,
    pub eta: DateTime<Tz>,
    pub toward: Option<Borough>,
}

pub struct Entry {
    /// Unix seconds.
    eta: i64,
    train: Arc<str>,
    destination: Arc<str>,
    toward: Option<Borough>,
}

/// Each station's trains in each direction, soonest first.
/// foldhash is much faster than the standard hasher, which guards against hostile keys
/// that we don't have here.
pub type Index = HashMap<(&'static str, Direction), Vec<Entry>, foldhash::fast::RandomState>;

/// One search. None in a filter means everything.
#[derive(Default)]
pub struct Query {
    /// A main station name.
    pub station: &'static str,
    pub direction: Option<Direction>,
    pub toward: Option<Borough>,
    pub lines: Option<Vec<String>>,
    pub within_minutes: Option<f64>,
}

/// A platform's stop ID, such as "R09N", without its last letter is its station's.
fn parent(stop_id: &str) -> &str {
    stop_id.get(..stop_id.len().saturating_sub(1)).unwrap_or("")
}

/// For each stop, the next borough after it that differs from its own, or else its own.
fn towards(stops: &[Stop]) -> Vec<Option<Borough>> {
    let mut result = vec![None; stops.len()];
    let (mut toward, mut after) = (None, None);
    for (i, stop) in stops.iter().enumerate().rev() {
        let here = STATIONS
            .stop_boroughs
            .get(parent(&stop.stop_id))
            .copied()
            .or(after);
        if here != after {
            toward = after.or(here);
        }
        result[i] = toward;
        after = here;
    }
    result
}

/// Regroup trains, each with its stops, into stations, each with its trains.
pub fn build_index<'a>(trips: impl IntoIterator<Item = &'a Trip>) -> Index {
    let mut index = Index::default();
    let station_of = |stop_id: &str| STATIONS.by_stop.get(parent(stop_id)).map(String::as_str);
    for trip in trips {
        let Some(last) = trip.stops.last() else {
            continue;
        };
        let destination = STATIONS
            .stop_names
            .get(parent(&last.stop_id))
            .unwrap_or(&last.stop_id);
        // Allocated once per train, then shared by all its stops.
        let train: Arc<str> = Arc::from(trip.route.as_str());
        let destination: Arc<str> = Arc::from(destination.as_str());
        // Nobody can board where a train ends, so its last station never lists it.
        let mut seen: HashSet<&str> = station_of(&last.stop_id).into_iter().collect();
        for (stop, toward) in trip.stops.iter().zip(towards(&trip.stops)) {
            let Some(station) = station_of(&stop.stop_id) else {
                continue;
            };
            let direction = match stop.stop_id.chars().last() {
                Some('N') => Direction::North,
                Some('S') => Direction::South,
                _ => continue,
            };
            if stop.eta == 0 || !seen.insert(station) {
                continue;
            }
            index.entry((station, direction)).or_default().push(Entry {
                eta: stop.eta,
                train: train.clone(),
                destination: destination.clone(),
                toward,
            });
        }
    }
    for entries in index.values_mut() {
        entries.sort_by_key(|e| e.eta); // stable
    }
    index
}

/// The trains still to come at a station, soonest first. `now` is Unix seconds.
pub fn search(index: &Index, query: &Query, now: f64) -> Vec<Arrival> {
    let routes: Option<HashSet<&str>> = query.lines.as_ref().map(|lines| {
        lines
            .iter()
            .filter_map(|line| route_ids(line))
            .flatten()
            .copied()
            .collect()
    });

    let mut found: Vec<&Entry> = Vec::new();
    for direction in [Direction::North, Direction::South] {
        if query.direction.is_some_and(|wanted| wanted != direction) {
            continue;
        }
        let Some(entries) = index.get(&(query.station, direction)) else {
            continue;
        };
        // Binary search, as the entries are sorted by ETA.
        let first = entries.partition_point(|e| (e.eta as f64) < now);
        let end = query.within_minutes.map_or(entries.len(), |minutes| {
            entries.partition_point(|e| e.eta as f64 <= now + minutes * 60.0)
        });
        found.extend(
            entries[first..end.max(first)]
                .iter()
                .filter(|e| routes.as_ref().is_none_or(|r| r.contains(&*e.train)))
                .filter(|e| query.toward.is_none() || e.toward == query.toward),
        );
    }
    found.sort_by_key(|e| e.eta); // merges the two directions

    found
        .into_iter()
        .map(|e| Arrival {
            train: e.train.clone(),
            destination: e.destination.clone(),
            eta: New_York
                .timestamp_opt(e.eta, 0)
                .single()
                .expect("valid time"),
            toward: e.toward,
        })
        .collect()
}

/// How many stations and arrivals an index holds.
pub fn size(index: &Index) -> (usize, usize) {
    let stations: HashSet<&str> = index.keys().map(|&(station, _)| station).collect();
    (stations.len(), index.values().map(Vec::len).sum())
}

#[cfg(test)]
mod tests {
    use super::*;
    const NOW: i64 = 2_000_000_000;

    /// Each stop is (stop ID, seconds from now).
    fn trip(route: &str, stops: &[(&str, i64)]) -> Trip {
        let stops = stops
            .iter()
            .map(|&(id, after)| Stop {
                stop_id: id.into(),
                eta: NOW + after,
            })
            .collect();
        Trip {
            route: route.into(),
            stops,
        }
    }

    #[test]
    fn search_filters() {
        let trips = [
            trip("N", &[("R09S", 600), ("R16S", 1200), ("D43S", 3000)]),
            trip("W", &[("R09S", 300), ("R27S", 1500)]),
            trip("N", &[("R09N", 60), ("R01N", 900)]),
            trip("W", &[("R09S", -30), ("R27S", 1000)]), // already gone
            trip("N", &[("R16N", 60), ("R09N", 500)]),   // ends here
            trip("7X", &[("718S", 400), ("726S", 1300)]),
        ];
        let index = build_index(&trips);
        let trains = |query: Query| -> Vec<String> {
            let query = Query {
                station: "QUEENSBORO_PLAZA",
                ..query
            };
            search(&index, &query, NOW as f64)
                .into_iter()
                .map(|a| a.train.to_string())
                .collect()
        };

        assert_eq!(trains(Query::default()), ["N", "W", "7X", "N"]);
        let north = Some(Direction::North);
        assert_eq!(
            trains(Query {
                direction: north,
                ..Default::default()
            }),
            ["N"]
        );
        let toward = Some(Borough::Manhattan);
        assert_eq!(
            trains(Query {
                toward,
                ..Default::default()
            }),
            ["W", "7X", "N"]
        );
        let lines = Some(vec!["SEVEN".to_string()]);
        assert_eq!(
            trains(Query {
                lines,
                ..Default::default()
            }),
            ["7X"]
        );
        assert!(
            trains(Query {
                lines: Some(vec![]),
                ..Default::default()
            })
            .is_empty()
        );
        let within_minutes = Some(6.0);
        assert_eq!(
            trains(Query {
                within_minutes,
                ..Default::default()
            }),
            ["N", "W"]
        );
    }
}
