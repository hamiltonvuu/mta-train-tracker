import threading
from collections.abc import Iterable, Iterator

import pytest
import requests

from mta_train_tracker import cache
from mta_train_tracker.arrivals import upcoming
from mta_train_tracker.cache import TrainCache
from mta_train_tracker.gateways.train_server import TrainClient
from mta_train_tracker.lines import Borough, Direction, Feed, Line
from mta_train_tracker.server import make_server
from mta_train_tracker.stations import Station
from mta_train_tracker.trips import FeedResult
from test_arrivals import message, trip, trips

QBP = Station.QUEENSBORO_PLAZA


class Feeds:
    def __init__(self) -> None:
        self.failing: set[Feed] = set()
        self.messages = {
            Feed.NQRW: message(
                trip("N", ("R09S", 600), ("R16S", 1200), ("D43S", 3000)),
                trip("W", ("R09S", 300), ("R27S", 1500)),
                trip("N", ("R09N", 60), ("R01N", 900)),
                trip("W", ("R09S", -30), ("R27S", 1000)),  # already gone
                trip("N", ("R16N", 60), ("R09N", 500)),  # ends here
            ),
            Feed.NUMBERED: message(
                trip("7X", ("718S", 400), ("726S", 1300)),
                trip("7", ("718N", None, 200), ("701N", 1400)),
            ),
        }

    def fetch(self, feeds: Iterable[Feed]) -> list[FeedResult]:
        return [
            FeedResult(f, None, 0, 1.0, 0.0, "boom")
            if f in self.failing
            else FeedResult(f, trips(self.messages.get(f)), 1024, 1.0, 1.0)
            for f in feeds
        ]


@pytest.fixture
def feeds() -> Feeds:
    return Feeds()


@pytest.fixture
def loaded(feeds: Feeds) -> TrainCache:
    loaded = TrainCache(feeds)
    loaded.refresh()
    return loaded


@pytest.fixture
def client(loaded: TrainCache) -> Iterator[TrainClient]:
    server = make_server(loaded, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield TrainClient(f"http://127.0.0.1:{server.server_port}")
    server.shutdown()
    server.server_close()


def test_lookup_by_station_direction_line_and_time(loaded: TrainCache) -> None:
    def trains(**kwargs) -> list[str]:
        return [a.train for a in loaded.lookup(QBP, **kwargs)]

    assert trains() == ["N", "7", "W", "7X", "N"]
    assert trains(direction=Direction.SOUTH) == ["W", "7X", "N"]
    assert trains(direction=Direction.NORTH) == ["N", "7"]
    assert trains(direction=Direction.SOUTH, lines={Line.N, Line.W}) == ["W", "N"]
    assert trains(toward=Borough.MANHATTAN) == ["W", "7X", "N"]
    assert trains(toward=Borough.QUEENS) == ["N", "7"]
    assert trains(lines={Line.SEVEN}) == ["7", "7X"]
    assert trains(within_minutes=6) == ["N", "7", "W"]
    assert loaded.lookup(Station.WAKEFIELD_241_ST) == []


def test_agrees_with_asking_the_gateway_directly(loaded: TrainCache, feeds: Feeds) -> None:
    for station in Station:
        assert loaded.lookup(station) == upcoming(station, gateway=feeds)

def test_a_failing_feed_keeps_its_last_answer_for_a_while(
    loaded: TrainCache, feeds: Feeds, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = loaded.lookup(QBP)
    feeds.failing = set(Feed)
    loaded.refresh()
    assert loaded.lookup(QBP) == before
    assert loaded.stats is not None and loaded.stats.feeds_ok == 0
    monkeypatch.setattr(cache, "MAX_FEED_AGE", -1)
    loaded.refresh()
    assert loaded.lookup(QBP) == []


def test_client_gets_the_same_answer_over_http(loaded: TrainCache, client: TrainClient) -> None:
    found, stats = client.arrivals(
        QBP, toward=Borough.MANHATTAN, lines={Line.N, Line.W}, within_minutes=45
    )
    assert [a.train for a in found] == ["W", "N"]
    assert found == loaded.lookup(QBP, Direction.SOUTH, lines={Line.N, Line.W}, within_minutes=45)
    assert stats.request == (
        'POST /search-arrivals {"station": "QUEENSBORO_PLAZA", "toward": "MANHATTAN", '
        '"lines": ["N", "W"], "within_minutes": 45}'
    )
    assert 0 < stats.lookup_ms + stats.serialize_ms < stats.fetch_ms < stats.total_ms
    assert stats.bytes > 0
    assert client.status()["feeds_ok"] == 8


@pytest.mark.parametrize("body", [
    "", "not json", "[]", "{}",
    '{"station": "NOPE"}',
    '{"station": ["QUEENS_PLAZA"]}',
    '{"station": "QUEENS_PLAZA", "direction": "E"}',
    '{"station": "QUEENS_PLAZA", "toward": "NOWHERE"}',
    '{"station": "QUEENS_PLAZA", "lines": "N"}',
    '{"station": "QUEENS_PLAZA", "within_minutes": "45"}',
    '{"station": "QUEENS_PLAZA", "towards": "MANHATTAN"}',
])
def test_bad_searches_are_rejected(client: TrainClient, body: str) -> None:
    response = requests.post(client._url + "/search-arrivals", data=body, timeout=5)
    assert response.status_code == 400
    assert response.json()["error"]


def test_a_rejected_request_does_not_break_the_connection(client: TrainClient) -> None:
    with requests.Session() as session:
        assert session.post(client._url + "/nope", json={"a": 1}, timeout=5).status_code == 404
        assert session.post(client._url + "/search-arrivals", data="x" * 20_000, timeout=5).status_code == 400
        assert session.get(client._url + "/search-arrivals", timeout=5).status_code == 405
        good = session.post(client._url + "/search-arrivals", json={"station": QBP.name}, timeout=5)
        assert len(good.json()["arrivals"]) == 5


def test_server_says_when_it_is_not_ready() -> None:
    server = make_server(TrainCache(Feeds()), port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with pytest.raises(requests.HTTPError, match="503"):
        TrainClient(f"http://127.0.0.1:{server.server_port}").status()
    server.shutdown()
    server.server_close()
