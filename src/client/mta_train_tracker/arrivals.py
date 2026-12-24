"""Turns the MTA's feeds, which are organised by train, into arrivals by station."""

import time
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime
from heapq import merge
from operator import attrgetter
from typing import NamedTuple
from zoneinfo import ZoneInfo

from mta_train_tracker.lines import Borough, Direction, Line
from mta_train_tracker.stations import STOP_BOROUGHS, STOP_NAMES, Station
from mta_train_tracker.trips import Trip

_NEW_YORK = ZoneInfo("America/New_York")
_STATION_BY_STOP = {stop_id: station for station in Station for stop_id in station.stop_ids}


@dataclass(frozen=True)
class Arrival:
    train: str
    destination: str  # the train's last stop
    eta: datetime
    toward: Borough | None = None  # the next borough it enters, or this one if it never leaves


class Entry(NamedTuple):
    eta: int  # Unix seconds, so searching by time is a plain number comparison
    train: str
    destination: str
    toward: Borough | None


Index = dict[tuple[Station, Direction], list[Entry]]
_eta = attrgetter("eta")
# A dict lookup is several times faster than calling Direction("N").
_DIRECTIONS = {d.value: d for d in Direction}


def _towards(stop_ids: list[str]) -> list[Borough | None]:
    """For each stop, the next borough after it that differs from its own, or else its own."""
    towards: list[Borough | None] = []
    toward = after = None
    for stop_id in reversed(stop_ids):
        here = STOP_BOROUGHS.get(stop_id[:-1], after)
        if here != after:
            toward = after or here
        towards.append(toward)
        after = here
    return towards[::-1]


def build_index(trips: Iterable[Trip]) -> Index:
    """Regroup trains, each with its stops, into stations, each with its trains by ETA."""
    index: defaultdict[tuple[Station, Direction], list[Entry]] = defaultdict(list)
    for train, stops in trips:
        last_id = stops[-1].stop_id
        destination = STOP_NAMES.get(last_id[:-1], last_id)
        # Nobody can board where a train ends, so its last station never lists it.
        seen = {_STATION_BY_STOP.get(last_id[:-1])}
        for stop, toward in zip(stops, _towards([s.stop_id for s in stops])):
            station = _STATION_BY_STOP.get(stop.stop_id[:-1])
            eta = stop.eta
            direction = _DIRECTIONS.get(stop.stop_id[-1:])
            if station is None or station in seen or not eta or direction is None:
                continue
            seen.add(station)
            key = station, direction
            index[key].append(Entry(eta, train, destination, toward))
    for entries in index.values():
        entries.sort(key=_eta)
    return dict(index)


def search(
    index: Index,
    station: Station,
    direction: Direction | None = None,
    *,
    toward: Borough | None = None,
    lines: Collection[Line] | None = None,
    within_minutes: float | None = None,
) -> list[Arrival]:
    """Trains still to come at `station`, soonest first. Leaving out a filter means everything."""
    now = time.time()
    found: list[list[Entry]] = []
    for d in Direction if direction is None else (direction,):
        entries = index.get((station, d), [])
        first = bisect_left(entries, now, key=_eta)
        end = (
            len(entries)
            if within_minutes is None
            else bisect_right(entries, now + within_minutes * 60, key=_eta)
        )
        found.append(entries[first:end])
    routes = None if lines is None else {r for line in lines for r in line.route_ids}
    return [
        Arrival(e.train, e.destination, datetime.fromtimestamp(e.eta, _NEW_YORK), e.toward)
        for e in merge(*found, key=_eta)
        if (routes is None or e.train in routes) and (toward is None or e.toward == toward)
    ]
