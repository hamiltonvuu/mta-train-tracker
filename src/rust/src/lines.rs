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

/// A line, parsed from names such as "SEVEN" or "SHUTTLE_42_ST".
#[derive(Clone, Copy, Deserialize, Debug)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Line {
    One,
    Two,
    Three,
    Four,
    Five,
    Six,
    Seven,
    #[serde(rename = "SHUTTLE_42_ST")]
    Shuttle42St,
    A,
    C,
    E,
    ShuttleRockaway,
    B,
    D,
    F,
    M,
    ShuttleFranklin,
    G,
    J,
    Z,
    N,
    Q,
    R,
    W,
    L,
    StatenIsland,
}

impl Line {
    /// Every route ID the feeds use for this line, express variants included.
    pub fn route_ids(self) -> &'static [&'static str] {
        match self {
            Line::One => &["1"],
            Line::Two => &["2"],
            Line::Three => &["3"],
            Line::Four => &["4"],
            Line::Five => &["5", "5X"],
            Line::Six => &["6", "6X"],
            Line::Seven => &["7", "7X"],
            Line::Shuttle42St => &["GS", "S"],
            Line::A => &["A"],
            Line::C => &["C"],
            Line::E => &["E"],
            Line::ShuttleRockaway => &["H"],
            Line::B => &["B"],
            Line::D => &["D"],
            Line::F => &["F", "FX"],
            Line::M => &["M"],
            Line::ShuttleFranklin => &["FS"],
            Line::G => &["G"],
            Line::J => &["J"],
            Line::Z => &["Z"],
            Line::N => &["N"],
            Line::Q => &["Q"],
            Line::R => &["R"],
            Line::W => &["W"],
            Line::L => &["L"],
            Line::StatenIsland => &["SI"],
        }
    }
}
