//! Station lookup tables. Mirrors stations.py.

use std::collections::HashMap;
use std::sync::LazyLock;

use serde::Deserialize;

use crate::lines::Borough;
use crate::station::Station;

pub struct Stations {
    /// Parent stop ID -> station.
    pub by_stop: HashMap<String, Station>,
    /// Parent stop ID -> display name.
    pub stop_names: HashMap<String, String>,
    pub stop_boroughs: HashMap<String, Borough>,
}

/// The layout of stations.json, written by scripts/generate_static.py.
#[derive(Deserialize)]
struct File {
    stations: HashMap<Station, Vec<String>>,
    stop_names: HashMap<String, String>,
    stop_boroughs: HashMap<String, Borough>,
}

/// Loaded from the JSON compiled into the program, the first time it is used.
pub static STATIONS: LazyLock<Stations> = LazyLock::new(|| {
    let file: File = serde_json::from_str(include_str!("stations.json")).expect("stations.json");
    let mut by_stop = HashMap::new();
    for (station, stop_ids) in file.stations {
        for stop_id in stop_ids {
            by_stop.insert(stop_id, station);
        }
    }
    Stations {
        by_stop,
        stop_names: file.stop_names,
        stop_boroughs: file.stop_boroughs,
    }
});
