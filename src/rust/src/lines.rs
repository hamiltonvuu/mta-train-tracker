//! The fixed facts about lines and boroughs. Mirrors lines.py.

use serde::{Deserialize, Serialize};

/// The MTA's own label, not a compass direction.
#[derive(Clone, Copy, PartialEq, Eq, Hash, Deserialize, Debug)]
pub enum Direction {
    #[serde(rename = "N")]
    North,
    #[serde(rename = "S")]
    South,
}

#[derive(Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Debug)]
pub enum Borough {
    Manhattan,
    Brooklyn,
    Queens,
    Bronx,
    #[serde(rename = "Staten Island")]
    StatenIsland,
}

impl Borough {
    /// From the name a search uses, such as "STATEN_ISLAND".
    pub fn from_name(name: &str) -> Option<Borough> {
        match name {
            "MANHATTAN" => Some(Borough::Manhattan),
            "BROOKLYN" => Some(Borough::Brooklyn),
            "QUEENS" => Some(Borough::Queens),
            "BRONX" => Some(Borough::Bronx),
            "STATEN_ISLAND" => Some(Borough::StatenIsland),
            _ => None,
        }
    }
}

/// Each feed's name and the end of its URL.
pub const FEEDS: [(&str, &str); 8] = [
    ("NUMBERED", "gtfs"),
    ("ACE", "gtfs-ace"),
    ("BDFM", "gtfs-bdfm"),
    ("G", "gtfs-g"),
    ("JZ", "gtfs-jz"),
    ("NQRW", "gtfs-nqrw"),
    ("L", "gtfs-l"),
    ("SI", "gtfs-si"),
];

/// Every route ID the feeds use for a line, express variants included.
pub fn route_ids(line: &str) -> Option<&'static [&'static str]> {
    Some(match line {
        "ONE" => &["1"],
        "TWO" => &["2"],
        "THREE" => &["3"],
        "FOUR" => &["4"],
        "FIVE" => &["5", "5X"],
        "SIX" => &["6", "6X"],
        "SEVEN" => &["7", "7X"],
        "SHUTTLE_42_ST" => &["GS", "S"],
        "A" => &["A"],
        "C" => &["C"],
        "E" => &["E"],
        "SHUTTLE_ROCKAWAY" => &["H"],
        "B" => &["B"],
        "D" => &["D"],
        "F" => &["F", "FX"],
        "M" => &["M"],
        "SHUTTLE_FRANKLIN" => &["FS"],
        "G" => &["G"],
        "J" => &["J"],
        "Z" => &["Z"],
        "N" => &["N"],
        "Q" => &["Q"],
        "R" => &["R"],
        "W" => &["W"],
        "L" => &["L"],
        "STATEN_ISLAND" => &["SI"],
        _ => return None,
    })
}
