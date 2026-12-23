"""The train server (scripts/server.py, or the Go or Rust one), as the sign sees it."""

import json
import re
import time
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

import requests

from mta_train_tracker.arrivals import Arrival
from mta_train_tracker.lines import Borough, Direction, Line
from mta_train_tracker.stations import Station


@dataclass(frozen=True)
class QueryStats:
    """One API call. Times in milliseconds."""

    request: str  # e.g. 'POST /search-arrivals {"station": "QUEENS_PLAZA"}'
    lookup_ms: float  # server: reading the request and searching the cache
    serialize_ms: float  # server: trains to JSON
    fetch_ms: float  # client: sending the request until the whole reply is in, server time included
    deserialize_ms: float  # client: JSON back to trains
    bytes: int

    @property
    def total_ms(self) -> float:
        return self.fetch_ms + self.deserialize_ms


class TrainClient:
    """Methods raise requests.RequestException if the server is down or still loading."""

    def __init__(self, url: str = "http://127.0.0.1:8900") -> None:
        self._url = url
        self._session = requests.Session()

    def arrivals(
        self,
        station: Station,
        direction: Direction | None = None,
        *,
        toward: Borough | None = None,
        lines: Collection[Line] | None = None,
        within_minutes: float | None = None,
    ) -> tuple[list[Arrival], QueryStats]:
        search: dict[str, str | float | list[str]] = {"station": station.name}
        if direction is not None:
            search["direction"] = direction.value
        if toward is not None:
            search["toward"] = toward.name
        if lines is not None:
            search["lines"] = sorted(line.name for line in lines)
        if within_minutes is not None:
            search["within_minutes"] = within_minutes
        start = time.perf_counter()
        response = self._session.post(self._url + "/search-arrivals", json=search, timeout=5)
        response.raise_for_status()
        fetched = time.perf_counter()
        found = [
            Arrival(
                a["train"],
                a["destination"],
                datetime.fromisoformat(a["eta"]),
                Borough(a["toward"]) if a["toward"] else None,
            )
            for a in json.loads(response.content)["arrivals"]
        ]
        done = time.perf_counter()
        server_ms = dict(re.findall(r"(\w+);dur=([\d.]+)", response.headers["Server-Timing"]))
        return found, QueryStats(
            request=f"POST /search-arrivals {json.dumps(search)}",
            lookup_ms=float(server_ms["lookup"]),
            serialize_ms=float(server_ms["serialize"]),
            fetch_ms=(fetched - start) * 1000,
            deserialize_ms=(done - fetched) * 1000,
            bytes=len(response.content),
        )

    def status(self) -> dict:
        response = self._session.get(self._url + "/status", timeout=5)
        response.raise_for_status()
        return response.json()
