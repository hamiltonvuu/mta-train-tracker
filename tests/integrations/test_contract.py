"""Integration tests: one suite, run over HTTP against the Python, Go, Rust and TypeScript servers.

    uv run --project src/python pytest tests/integrations
    BACKENDS=rust uv run --project src/python pytest tests/integrations    # just one

Each server is started on the hard-coded trains in feeds.json, and must give the
responses written in cases.json. Nothing here talks to the MTA.
"""

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import requests

from mta_train_tracker.gateways.gtfs_realtime_pb2 import FeedMessage
from mta_train_tracker.stations import Station

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from compare import build  # noqa: E402

FEEDS = json.loads((HERE / "feeds.json").read_text())["feeds"]
CASES = json.loads((HERE / "cases.json").read_text())
NEW_YORK = ZoneInfo("America/New_York")
LANGUAGES = os.environ.get("BACKENDS", "python,go,rust,typescript").split(",")


def encode(trips: list[dict], start: int) -> bytes:
    message = FeedMessage()
    message.header.gtfs_realtime_version = "2.0"
    for number, trip in enumerate(trips):
        entity = message.entity.add(id=str(number))
        entity.trip_update.trip.route_id = trip["route"]
        for stop_id, arrival, *departure in trip["stops"]:
            stop = entity.trip_update.stop_time_update.add(stop_id=stop_id)
            if arrival is not None:
                stop.arrival.time = start + arrival
            if departure:
                stop.departure.time = start + departure[0]
    return message.SerializeToString()


class FakeMTA:
    """Serves the encoded feeds. Tests can make a feed fail, or make all of them slow."""

    def __init__(self) -> None:
        self.start = int(time.time())
        self.feeds = {name: encode(trips, self.start) for name, trips in FEEDS.items()}
        self.failing: set[str] = set()
        self.delay = 0.0
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                time.sleep(fake.delay)
                name = self.path.lstrip("/")
                ok = name in fake.feeds and name not in fake.failing
                data = fake.feeds[name] if ok else b""
                self.send_response(200 if ok else 500)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Backend:
    def __init__(self, command: list[str], mta: FakeMTA, *source: str) -> None:
        """`source` says where the server gets its feeds; by default, the fake MTA."""
        port = free_port()
        self.url = f"http://127.0.0.1:{port}"
        self.mta = mta
        self.process = subprocess.Popen(
            [*command, "--port", str(port), "--refresh", "0.2", *(source or ("--feeds", mta.url))],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

    def wait(self, until: int = 200) -> None:
        """Until /status answers with this code."""
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            assert self.process.poll() is None, "the server exited"
            try:
                if requests.get(self.url + "/status", timeout=2).status_code == until:
                    return
            except requests.ConnectionError:
                pass
            time.sleep(0.05)
        raise AssertionError(f"/status never answered {until}")

    def search(self, body: str | dict) -> requests.Response:
        data = body if isinstance(body, str) else json.dumps(body)
        return requests.post(self.url + "/search-arrivals", data=data, timeout=5)

    def status(self) -> dict:
        return requests.get(self.url + "/status", timeout=5).json()

    def stop(self) -> None:
        self.process.terminate()
        self.process.wait(timeout=10)


@pytest.fixture(scope="session")
def commands(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[str]]:
    return build(tmp_path_factory.mktemp("build"), LANGUAGES)


@pytest.fixture(scope="module", params=LANGUAGES)
def backend(request: pytest.FixtureRequest, commands: dict) -> Iterator[Backend]:
    mta = FakeMTA()
    backend = Backend(commands[request.param], mta)
    try:
        backend.wait()
        yield backend
    finally:
        backend.stop()
        mta.server.shutdown()


def expected(backend: Backend, trains: list) -> dict:
    return {"arrivals": [
        {
            "train": train,
            "toward": toward,
            "destination": destination,
            "eta": datetime.fromtimestamp(backend.mta.start + seconds, NEW_YORK).isoformat(),
        }
        for train, toward, destination, seconds in trains
    ]}


@pytest.mark.parametrize("case", CASES["searches"], ids=lambda c: c["name"])
def test_search(backend: Backend, case: dict) -> None:
    response = backend.search(case["search"])
    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/json"
    assert re.fullmatch(r"lookup;dur=[\d.]+, serialize;dur=[\d.]+", response.headers["Server-Timing"])
    assert response.json() == expected(backend, case["expect"])


# The wording of an error is free to differ between languages; the status and shape are not.
def assert_error(response: requests.Response, status: int) -> None:
    assert response.status_code == status, response.text
    body = response.json()
    assert list(body) == ["error"] and body["error"]


@pytest.mark.parametrize("case", CASES["refused"], ids=lambda c: c["name"])
def test_refused(backend: Backend, case: dict) -> None:
    assert_error(backend.search(case["body"]), 400)


def test_a_repeated_field_takes_the_last_value(backend: Backend) -> None:
    body = '{"station": "NOPE", "station": "WAKEFIELD_241_ST"}'
    assert backend.search(body).json() == {"arrivals": []}


def test_oversized_body(backend: Backend) -> None:
    assert_error(backend.search(" " * 20_000), 400)


@pytest.mark.parametrize("method, path, status", [
    ("GET", "/search-arrivals", 405),
    ("GET", "/nope", 404),
    ("POST", "/nope", 404),
    ("POST", "/status", 404),
])
def test_wrong_method_or_path(backend: Backend, method: str, path: str, status: int) -> None:
    assert_error(requests.request(method, backend.url + path, data="{}", timeout=5), status)


def test_query_string_is_ignored(backend: Backend) -> None:
    assert requests.get(backend.url + "/status?x=1", timeout=5).status_code == 200


def test_status(backend: Backend) -> None:
    status = backend.status()
    timings = {"download_ms", "parse_ms", "index_ms", "next_refresh_in"}
    assert all(status.pop(key) >= 0 for key in timings)
    assert datetime.fromisoformat(status.pop("refreshed_at")).utcoffset() is not None
    size = sum(len(feed) for feed in backend.mta.feeds.values()) / 1024
    assert status.pop("kilobytes") == pytest.approx(size)
    assert status == {
        "feeds_ok": 8, "feeds_total": 8, "stations": 4, "arrivals": 15, "refresh_seconds": 0.2,
    }


def test_a_failing_feed_keeps_its_last_trains(backend: Backend) -> None:
    search = {"station": "QUEENSBORO_PLAZA"}
    before = backend.search(search).json()
    backend.mta.failing = {"gtfs-nqrw"}
    try:
        time.sleep(0.6)  # a few refreshes
        assert backend.status()["feeds_ok"] == 7
        assert backend.search(search).json() == before
    finally:
        backend.mta.failing = set()


@pytest.mark.parametrize("language", LANGUAGES)
def test_not_ready_until_the_first_refresh(commands: dict, language: str) -> None:
    mta = FakeMTA()
    mta.delay = 2.0
    backend = Backend(commands[language], mta)
    try:
        backend.wait(until=503)
        assert_error(backend.search({"station": "QUEENS_PLAZA"}), 503)
        backend.wait()
    finally:
        backend.stop()
        mta.server.shutdown()


@pytest.fixture(scope="module")
def replaying(commands: dict) -> Iterator[tuple[int, dict[str, Backend]]]:
    """All of them at once, each using its fixture gateway on the recorded snapshot."""
    start = int(time.time()) + 3600  # ahead of now, so no recorded train leaves mid-test
    source = ("--fixtures", str(ROOT / "tests" / "fixtures"), "--fixture-start", str(start))
    mta = FakeMTA()
    backends = {name: Backend(command, mta, *source) for name, command in commands.items()}
    try:
        for backend in backends.values():
            backend.wait()
        yield start, backends
    finally:
        for backend in backends.values():
            backend.stop()
        mta.server.shutdown()


@pytest.mark.parametrize("language", LANGUAGES)
def test_recorded_snapshot_answers(replaying: tuple, language: str) -> None:
    start, backends = replaying
    for case in json.loads((ROOT / "tests" / "fixtures" / "expected.json").read_text()):
        found = backends[language].search(case["search"]).json()["arrivals"]
        assert [
            [a["train"], a["toward"], a["destination"], int(datetime.fromisoformat(a["eta"]).timestamp()) - start]
            for a in found
        ] == case["expect"], case["search"]


def test_recorded_snapshot_is_the_same_everywhere(replaying: tuple) -> None:
    _, backends = replaying
    for name in Station.__members__:
        answers = {b: backends[b].search({"station": name}).json() for b in LANGUAGES}
        assert all(answer == answers[LANGUAGES[0]] for answer in answers.values()), name
    assert len({backend.status()["arrivals"] for backend in backends.values()}) == 1
