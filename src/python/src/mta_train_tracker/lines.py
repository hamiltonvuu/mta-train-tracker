"""Hard-coded subway lines and the MTA realtime feed each one is published in."""

from enum import Enum, StrEnum


class Direction(StrEnum):
    """The MTA's own labels, not compass directions."""

    NORTH = "N"
    SOUTH = "S"


class Borough(StrEnum):
    MANHATTAN = "Manhattan"
    BROOKLYN = "Brooklyn"
    QUEENS = "Queens"
    BRONX = "Bronx"
    STATEN_ISLAND = "Staten Island"


class Feed(Enum):
    NUMBERED = "gtfs"
    ACE = "gtfs-ace"
    BDFM = "gtfs-bdfm"
    G = "gtfs-g"
    JZ = "gtfs-jz"
    NQRW = "gtfs-nqrw"
    L = "gtfs-l"
    SI = "gtfs-si"


class Line(Enum):
    """A line, its feed, and every route ID the feed may use for it (express variants included)."""

    feed: Feed
    route_ids: frozenset[str]

    ONE = (Feed.NUMBERED, "1")
    TWO = (Feed.NUMBERED, "2")
    THREE = (Feed.NUMBERED, "3")
    FOUR = (Feed.NUMBERED, "4")
    FIVE = (Feed.NUMBERED, "5", "5X")
    SIX = (Feed.NUMBERED, "6", "6X")
    SEVEN = (Feed.NUMBERED, "7", "7X")
    SHUTTLE_42_ST = (Feed.NUMBERED, "GS", "S")
    A = (Feed.ACE, "A")
    C = (Feed.ACE, "C")
    E = (Feed.ACE, "E")
    SHUTTLE_ROCKAWAY = (Feed.ACE, "H")
    B = (Feed.BDFM, "B")
    D = (Feed.BDFM, "D")
    F = (Feed.BDFM, "F", "FX")
    M = (Feed.BDFM, "M")
    SHUTTLE_FRANKLIN = (Feed.BDFM, "FS")
    G = (Feed.G, "G")
    J = (Feed.JZ, "J")
    Z = (Feed.JZ, "Z")
    N = (Feed.NQRW, "N")
    Q = (Feed.NQRW, "Q")
    R = (Feed.NQRW, "R")
    W = (Feed.NQRW, "W")
    L = (Feed.L, "L")
    STATEN_ISLAND = (Feed.SI, "SI")

    def __init__(self, feed: Feed, *route_ids: str) -> None:
        self.feed = feed
        self.route_ids = frozenset(route_ids)
