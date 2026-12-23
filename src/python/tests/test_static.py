import json
from pathlib import Path

from mta_train_tracker.lines import Borough
from mta_train_tracker.stations import STOP_BOROUGHS, STOP_NAMES, Station


def test_station_and_stop_counts() -> None:
    stop_ids = [stop_id for station in Station for stop_id in station.stop_ids]
    assert len(Station) == 445
    assert len(stop_ids) == 496
    assert len(set(stop_ids)) == 496
    assert set(stop_ids) <= STOP_NAMES.keys()


def test_queensboro_plaza() -> None:
    assert Station.QUEENSBORO_PLAZA.stop_ids == {"718", "R09"}


def test_go_and_rust_have_the_same_stations() -> None:
    repo = Path(__file__).resolve().parents[2]
    for path in ("go/internal/transit/stations.json", "rust/src/stations.json", "typescript/src/stations.json"):
        data = json.loads((repo / path).read_text(encoding="utf-8"))
        names = {**{n: n for n in data["stations"]}, **data["aliases"]}
        assert names == {n: s.name for n, s in Station.__members__.items()}, path
        assert {n: set(ids) for n, ids in data["stations"].items()} == {
            s.name: s.stop_ids for s in Station
        }
        assert data["stop_names"] == STOP_NAMES
        assert data["stop_boroughs"] == STOP_BOROUGHS


def test_boroughs() -> None:
    assert set(STOP_BOROUGHS) == {stop_id for station in Station for stop_id in station.stop_ids}
    assert set(STOP_BOROUGHS.values()) == set(Borough)
    assert STOP_BOROUGHS["R09"] == Borough.QUEENS
    assert STOP_BOROUGHS["127"] == Borough.MANHATTAN


def test_connected_stations_are_findable_by_every_name() -> None:
    assert Station.WORLD_TRADE_CENTER is Station.PARK_PLACE
    assert Station.S42_ST_PORT_AUTHORITY_BUS_TERMINAL is Station.TIMES_SQ_42_ST
