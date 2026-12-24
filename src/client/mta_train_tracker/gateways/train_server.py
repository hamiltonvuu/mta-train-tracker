"""The train server (scripts/server.py, or the Go or Rust one), as the sign sees it."""

import json
import logging
import os
import re
import time
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

import requests

from mta_train_tracker.arrivals import Arrival
from mta_train_tracker.lines import Borough, Direction, Line
from mta_train_tracker.stations import Station


log = logging.getLogger(__name__)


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

    def __init__(self, url: str = "http://127.0.0.1:8900", *, log_level: int = logging.INFO) -> None:
        self._url = url
        self._log_level = log_level  # failures are logged one step higher
        self._session = requests.Session()
        if token := os.environ.get("API_TOKEN"):
            self._session.headers["Authorization"] = f"Bearer {token}"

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
        response = self._call("POST", "/search-arrivals", json=search)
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
        return self._call("GET", "/status").json()

    def _call(self, method: str, path: str, **kwargs) -> requests.Response:
        """One logged request. The token is in the headers, which are never logged."""
        url = self._url + path
        start = time.perf_counter()
        try:
            response = self._session.request(method, url, timeout=5, **kwargs)
            response.raise_for_status()
        except requests.RequestException as e:
            ms = (time.perf_counter() - start) * 1000
            log.log(self._log_level + 10, "%s %s failed after %.0fms: %s", method, url, ms, e)
            raise
        ms = (time.perf_counter() - start) * 1000
        log.log(
            self._log_level, "%s %s -> %d, %d bytes in %.0fms",
            method, url, response.status_code, len(response.content), ms,
        )
        return response
