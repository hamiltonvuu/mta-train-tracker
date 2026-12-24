from collections.abc import Iterable, Iterator

import pytest
import requests

from mta_train_tracker import cache
from mta_train_tracker.cache import TrainCache
from mta_train_tracker.gateways.train_server import TrainClient
from mta_train_tracker.lines import Borough, Direction, Feed, Line
from mta_train_tracker.stations import Station
from mta_train_tracker.trips import FeedResult
from feeds import message, trip, trips
from serving import serving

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
    with serving(loaded) as url:
        yield TrainClient(url)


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
