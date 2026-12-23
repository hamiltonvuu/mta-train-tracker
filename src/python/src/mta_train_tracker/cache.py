"""Every upcoming train in the system, held in memory and indexed by (station, direction)."""

import logging
import threading
import time
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from mta_train_tracker.arrivals import Arrival, Index, build_index, search
from mta_train_tracker.lines import Borough, Direction, Feed, Line
from mta_train_tracker.stations import Station
from mta_train_tracker.trips import FeedGateway, Trip

logger = logging.getLogger(__name__)

REFRESH_SECONDS = 30
MAX_FEED_AGE = 300  # how long to keep using a failing feed's last good answer
_NEW_YORK = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class RefreshStats:
    """What the last refresh cost. Times in milliseconds."""

    refreshed_at: datetime
    download_ms: float  # wall time for all feeds together
    parse_ms: float  # decoding the feeds, summed
    index_ms: float  # regrouping trains by station and direction
    kilobytes: float
    feeds_ok: int
    feeds_total: int
    stations: int
    arrivals: int


class TrainCache:
    """Refreshes on one thread and is read from others.

    Each refresh builds a new index and swaps it in whole, so readers never wait
    and never see a half-built one.
    """

    def __init__(self, gateway: FeedGateway, refresh_seconds: float = REFRESH_SECONDS) -> None:
        self.gateway = gateway
        self.refresh_seconds = refresh_seconds
        self._index: Index = {}
        self._last_good: dict[Feed, tuple[float, list[Trip]]] = {}
        self._next_at = time.monotonic()
        self.stats: RefreshStats | None = None

    def refresh(self) -> None:
        start = time.perf_counter()
        results = self.gateway.fetch(Feed)
        downloaded = time.perf_counter()
        now = time.monotonic()
        for r in results:
            if r.trips is not None:
                self._last_good[r.feed] = (now, r.trips)
            else:
                logger.warning("feed %s failed: %s", r.feed.name, r.error)
        usable = [t for at, trips in self._last_good.values() if now - at <= MAX_FEED_AGE for t in trips]
        indexing = time.perf_counter()
        index = build_index(usable)
        done = time.perf_counter()
        self._index = index
        self.stats = s = RefreshStats(
            refreshed_at=datetime.now(_NEW_YORK),
            download_ms=(downloaded - start) * 1000,
            parse_ms=sum(r.parse_ms for r in results),
            index_ms=(done - indexing) * 1000,
            kilobytes=sum(r.bytes for r in results) / 1024,
            feeds_ok=sum(r.trips is not None for r in results),
            feeds_total=len(results),
            stations=len({station for station, _ in index}),
            arrivals=sum(map(len, index.values())),
        )
        logger.info(
            "refreshed: %d arrivals at %d stations from %d/%d feeds, %.0f KB "
            "(download %.0fms, parse %.1fms, index %.1fms)",
            s.arrivals, s.stations, s.feeds_ok, s.feeds_total, s.kilobytes,
            s.download_ms, s.parse_ms, s.index_ms,
        )

    def run_forever(self) -> None:
        while True:
            self._next_at = time.monotonic() + self.refresh_seconds
            try:
                self.refresh()
            except Exception:
                logger.exception("refresh failed; keeping the last trains")
            time.sleep(max(0.0, self._next_at - time.monotonic()))

    def start(self) -> None:
        threading.Thread(target=self.run_forever, daemon=True).start()

    @property
    def next_refresh_in(self) -> float:
        return max(0.0, self._next_at - time.monotonic())

    def lookup(
        self,
        station: Station,
        direction: Direction | None = None,
        *,
        toward: Borough | None = None,
        lines: Collection[Line] | None = None,
        within_minutes: float | None = None,
    ) -> list[Arrival]:
        """Trains still to come, soonest first."""
        return search(
            self._index, station, direction, toward=toward, lines=lines, within_minutes=within_minutes
        )
