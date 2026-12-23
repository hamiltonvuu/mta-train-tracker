"""A small local HTTP API over the train cache.

POST /search-arrivals
    {"station": "QUEENSBORO_PLAZA", "toward": "MANHATTAN", "lines": ["N", "W"], "within_minutes": 45}
GET /status

`station`, `toward` and `lines` are names from the Station, Borough and Line enums.
Only `station` is required. `direction`, the MTA's own N or S, also works; use it
where both directions stay in one borough, like the 1 train.

/search-arrivals reports its own cost, in milliseconds, in a standard Server-Timing header.
"""

import json
import logging
import sys
import time
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from mta_train_tracker.arrivals import Arrival
from mta_train_tracker.cache import TrainCache
from mta_train_tracker.lines import Borough, Direction, Line
from mta_train_tracker.stations import Station

logger = logging.getLogger(__name__)

PORT = 8900
MAX_BODY = 10_000  # bytes; a real search is under 200
_FIELDS = {"station", "direction", "toward", "lines", "within_minutes"}


def _find(cache: TrainCache, body: bytes) -> list[Arrival]:
    """Raises ValueError, saying what is wrong, if the search isn't valid."""
    search = json.loads(body)
    if not isinstance(search, dict):
        raise ValueError("the body must be a JSON object")
    # A misspelled filter would otherwise be ignored and return too many trains.
    if unknown := search.keys() - _FIELDS:
        raise ValueError(f"unknown fields: {', '.join(sorted(unknown))}")
    direction, toward, lines, within = (
        search.get(k) for k in ("direction", "toward", "lines", "within_minutes")
    )
    if lines is not None and not isinstance(lines, list):
        raise ValueError("lines must be a list")
    # The comparison also rejects NaN and infinity, which Python's JSON reader allows.
    if within is not None and not (type(within) in (int, float) and abs(within) <= sys.float_info.max):
        raise ValueError("within_minutes must be a number")
    try:
        return cache.lookup(
            Station[search["station"]],
            None if direction is None else Direction(direction),
            toward=None if toward is None else Borough[toward],
            lines=None if lines is None else [Line[name] for name in lines],
            within_minutes=within,
        )
    except (KeyError, TypeError) as e:
        raise ValueError(f"missing or unknown: {e}") from e


def _serialize(found: list[Arrival]) -> bytes:
    arrivals = [
        {
            "train": a.train,
            "toward": a.toward,
            "destination": a.destination,
            "eta": a.eta.isoformat(),
        }
        for a in found
    ]
    return json.dumps({"arrivals": arrivals}).encode()


def _status(cache: TrainCache) -> dict:
    assert cache.stats is not None
    stats = asdict(cache.stats)
    stats["refreshed_at"] = cache.stats.refreshed_at.isoformat()
    return {**stats, "next_refresh_in": cache.next_refresh_in, "refresh_seconds": cache.refresh_seconds}


def make_server(cache: TrainCache, host: str = "127.0.0.1", port: int = PORT) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"  # lets clients reuse their connection
        disable_nagle_algorithm = True  # otherwise small replies can wait ~40ms

        def do_GET(self) -> None:
            path = self.path.split("?")[0]
            if path == "/search-arrivals":
                self._reply(405, {"error": "use POST with a JSON body"})
            elif path != "/status":
                self._reply(404, {"error": "try POST /search-arrivals or GET /status"})
            elif cache.stats is None:
                self._reply(503, {"error": "still loading the first set of feeds"})
            else:
                self._reply(200, _status(cache))

        def do_POST(self) -> None:
            length = self.headers.get("Content-Length", "")
            if not length.isdecimal() or int(length) > MAX_BODY:
                self.close_connection = True  # the unread body would garble the next request
                self._reply(400, {"error": f"send a JSON body of at most {MAX_BODY} bytes"})
                return
            body = self.rfile.read(int(length))
            if self.path != "/search-arrivals":
                self._reply(404, {"error": "try POST /search-arrivals or GET /status"})
            elif cache.stats is None:
                self._reply(503, {"error": "still loading the first set of feeds"})
            else:
                self._search(body)

        def _search(self, body: bytes) -> None:
            start = time.perf_counter()
            try:
                found = _find(cache, body)
            except ValueError as e:
                self._reply(400, {"error": str(e)})
                return
            looked_up = time.perf_counter()
            data = _serialize(found)
            lookup_ms = (looked_up - start) * 1000
            serialize_ms = (time.perf_counter() - looked_up) * 1000
            self._send(200, data, f"lookup;dur={lookup_ms:.4f}, serialize;dur={serialize_ms:.4f}")

        def _reply(self, status: int, body: dict) -> None:
            self._send(status, json.dumps(body).encode())

        def _send(self, status: int, data: bytes, timing: str | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            if timing is not None:
                self.send_header("Server-Timing", timing)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: object) -> None:
            logger.debug(format, *args)

    return ThreadingHTTPServer((host, port), Handler)
