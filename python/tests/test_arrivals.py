import logging
import time
from collections.abc import Iterable
from datetime import timedelta

import pytest
import requests

from mta_train_tracker import arrivals
from mta_train_tracker.arrivals import upcoming
from mta_train_tracker.gateways.gtfs import decode
from mta_train_tracker.gateways.gtfs_realtime_pb2 import FeedMessage
from mta_train_tracker.gateways.mta import MTA_URL, MtaGateway
from mta_train_tracker.lines import Borough, Feed, Line
from mta_train_tracker.stations import STOP_NAMES, Station
from mta_train_tracker.trips import FeedResult

QBP = Station.QUEENSBORO_PLAZA

Stop = tuple[str, int | None] | tuple[str, int | None, int | None]


def trip(route: str, *stops: Stop) -> tuple[str, tuple[Stop, ...]]:
    """Stops are (stop_id, arrival offset[, departure offset]), in seconds from now."""
    return route, stops


def message(*trips: tuple[str, tuple[Stop, ...]]) -> FeedMessage:
    now = int(time.time())
    msg = FeedMessage()
    msg.header.gtfs_realtime_version = "2.0"
    for i, (route, stops) in enumerate(trips):
        update = msg.entity.add(id=str(i)).trip_update
        update.trip.route_id = route
        for stop_id, arrival, *departure in stops:
            stu = update.stop_time_update.add(stop_id=stop_id)
            if arrival is not None:
                stu.arrival.time = now + arrival
            if departure and departure[0] is not None:
                stu.departure.time = now + departure[0]
    return msg


def trips(message: FeedMessage | None) -> list:
    return [] if message is None else decode(message.SerializeToString())


class Fake:
    """A FeedGateway whose feeds are whatever the test puts in `messages`."""

    def __init__(self) -> None:
        self.messages: dict[Feed, FeedMessage] = {}
        self.failing: set[Feed] = set()
        self.requested: list[set[Feed]] = []

    def fetch(self, feeds: Iterable[Feed]) -> list[FeedResult]:
        wanted = set(feeds)
        self.requested.append(wanted)
        return [
            FeedResult(f, None, 0, 1.0, 0.0, "boom")
            if f in self.failing
            else FeedResult(f, trips(self.messages.get(f)), 100, 1.0, 1.0)
            for f in wanted
        ]


@pytest.fixture
def fake() -> Fake:
    return Fake()


def test_both_stop_ids_of_complex(fake: Fake) -> None:
    fake.messages[Feed.NUMBERED] = message(trip("7", ("718N", 60), ("701N", 900)))
    fake.messages[Feed.NQRW] = message(trip("N", ("R09N", 120), ("R01N", 900)))
    assert [a.train for a in upcoming(QBP, gateway=fake)] == ["7", "N"]


def test_toward_is_the_next_borough_not_the_last_stop(fake: Fake) -> None:
    fake.messages[Feed.NQRW] = message(
        trip("N", ("R09S", 60), ("R16S", 600), ("R31S", 1500), ("D43S", 3000)),  # ends in Brooklyn
        trip("W", ("R09S", 120), ("R27S", 900)),
        trip("N", ("R09N", 90), ("R04N", 600)),  # stays in Queens, ends early
    )
    assert [(a.train, a.toward) for a in upcoming(QBP, gateway=fake)] == [
        ("N", Borough.MANHATTAN), ("N", Borough.QUEENS), ("W", Borough.MANHATTAN),
    ]
    assert [a.train for a in upcoming(QBP, gateway=fake, toward=Borough.MANHATTAN)] == ["N", "W"]
    assert upcoming(QBP, gateway=fake, toward=Borough.BROOKLYN) == []
    # The same train is headed to Brooklyn once it reaches Manhattan.
    assert [a.toward for a in upcoming(Station.TIMES_SQ_42_ST, gateway=fake)] == [Borough.BROOKLYN]


def test_line_filter_includes_express(fake: Fake) -> None:
    fake.messages[Feed.NUMBERED] = message(
        trip("6X", ("718N", 60), ("601N", 900)),
        trip("7", ("718N", 60), ("701N", 900)),
    )
    assert [a.train for a in upcoming(QBP, gateway=fake, lines=[Line.SIX])] == ["6X"]


def test_no_lines_keeps_unknown_routes(fake: Fake) -> None:
    fake.messages[Feed.ACE] = message(trip("??", ("R09N", 60), ("ZZZN", 900)))
    [found] = upcoming(QBP, gateway=fake)
    assert found.train == "??"
    assert found.destination == "ZZZN"


def test_terminating_and_past_dropped(fake: Fake) -> None:
    fake.messages[Feed.NQRW] = message(
        trip("N", ("R01S", -60), ("R09N", 60)),
        trip("N", ("R09N", -30), ("R01N", 900)),
        trip("N", ("R09N", None), ("R01N", 900)),
    )
    assert upcoming(QBP, gateway=fake) == []


def test_departure_fallback_window_sorting_and_timezone(fake: Fake) -> None:
    fake.messages[Feed.NQRW] = message(
        trip("W", ("R09N", 1200), ("R01N", 1900)),
        trip("N", ("R09N", None, 300), ("R01N", 900)),
        trip("R", ("R09N", 60), ("R01N", 900)),
    )
    found = upcoming(QBP, gateway=fake)
    assert [a.train for a in found] == ["R", "N", "W"]
    assert all(a.eta.utcoffset() in (timedelta(hours=-5), timedelta(hours=-4)) for a in found)
    assert all(a.eta.microsecond == 0 for a in found)
    assert [a.train for a in upcoming(QBP, gateway=fake, within_minutes=10)] == ["R", "N"]


def test_requested_feeds(fake: Fake) -> None:
    upcoming(QBP, gateway=fake)
    upcoming(QBP, gateway=fake, lines=[Line.SEVEN, Line.N])
    assert fake.requested == [set(Feed), {Feed.NUMBERED, Feed.NQRW}]


def test_nothing_wanted_does_not_fetch(fake: Fake) -> None:
    assert upcoming(QBP, gateway=fake, lines=[]) == []
    assert fake.requested == []


def test_failed_feeds(fake: Fake, caplog: pytest.LogCaptureFixture) -> None:
    fake.messages[Feed.NQRW] = message(trip("N", ("R09N", 60), ("R01N", 900)))
    fake.failing = {Feed.NUMBERED}
    with caplog.at_level(logging.INFO, logger=arrivals.__name__):
        assert [a.train for a in upcoming(QBP, gateway=fake)] == ["N"]
    assert "feed NUMBERED failed: boom" in caplog.text
    assert "from 7/8 feeds" in caplog.text

    fake.failing = set(Feed)
    assert upcoming(QBP, gateway=fake) == []


def response(status: int, content: bytes) -> requests.Response:
    r = requests.Response()
    r.status_code = status
    r._content = content
    return r


def test_fetch_feeds_reports_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    good = message().SerializeToString()

    def get(url: str, timeout: float) -> requests.Response:
        if url == MTA_URL + Feed.ACE.value:
            raise requests.ConnectionError("no network")
        if url == MTA_URL + Feed.G.value:
            return response(500, b"")
        if url == MTA_URL + Feed.L.value:
            return response(200, b"\xff\xff\xff garbage")
        return response(200, good)

    monkeypatch.setattr(requests.Session, "get", lambda self, url, timeout: get(url, timeout))
    results = {r.feed: r for r in MtaGateway().fetch([Feed.ACE, Feed.G, Feed.L, Feed.SI])}
    for feed, text in [(Feed.ACE, "no network"), (Feed.G, "500"), (Feed.L, "DecodeError")]:
        assert results[feed].trips is None
        assert text in (results[feed].error or "")
    assert results[Feed.SI].trips is not None
    assert results[Feed.SI].error is None
    assert results[Feed.SI].bytes == len(good)
