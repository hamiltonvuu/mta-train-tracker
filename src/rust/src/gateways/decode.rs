//! Translate the GTFS-realtime protobuf format into the core's trips.

use prost::Message;

use super::gtfsrt::FeedMessage;
use crate::trips::{Stop, Trip};

/// `rebase` shifts the times so that the feed's own timestamp becomes `rebase`.
pub fn decode(data: &[u8], rebase: Option<i64>) -> Result<Vec<Trip>, String> {
    let message = FeedMessage::decode(data).map_err(|e| format!("decode: {e}"))?;
    let offset = rebase.map_or(0, |start| start - message.header.timestamp() as i64);
    let trips = message.entity.into_iter().filter_map(|entity| {
        let update = entity.trip_update?;
        if update.stop_time_update.is_empty() {
            return None;
        }
        let stops = update.stop_time_update.into_iter().map(|s| {
            let arrival = s.arrival.and_then(|a| a.time).filter(|&t| t != 0);
            let departure = s.departure.and_then(|d| d.time).filter(|&t| t != 0);
            Stop {
                stop_id: s.stop_id.unwrap_or_default(),
                eta: arrival.or(departure).map_or(0, |t| t + offset),
            }
        });
        Some(Trip {
            route: update.trip.route_id.unwrap_or_default(),
            stops: stops.collect(),
        })
    });
    Ok(trips.collect())
}
