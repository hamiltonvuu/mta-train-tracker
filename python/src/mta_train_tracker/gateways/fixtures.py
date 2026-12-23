"""Recorded feeds read from files, in place of the MTA. See fixtures/ at the repo root."""

import time
from collections.abc import Iterable
from pathlib import Path

from google.protobuf.message import DecodeError

from mta_train_tracker.gateways.gtfs import decode
from mta_train_tracker.lines import Feed
from mta_train_tracker.trips import FeedResult


class FixtureGateway:
    def __init__(self, folder: Path | str, start: int | None = None) -> None:
        """The recording is replayed as if it was taken at `start` (Unix seconds, default now)."""
        self.folder = Path(folder)
        self.start = int(time.time()) if start is None else start

    def _fetch(self, feed: Feed) -> FeedResult:
        began = time.perf_counter()
        try:
            data = (self.folder / f"{feed.value}.pb").read_bytes()
            read = time.perf_counter()
            trips = decode(data, shift=self.start)
        except (OSError, DecodeError) as e:
            return FeedResult(feed, None, 0, (time.perf_counter() - began) * 1000, 0.0, str(e))
        done = time.perf_counter()
        return FeedResult(feed, trips, len(data), (read - began) * 1000, (done - read) * 1000)

    def fetch(self, feeds: Iterable[Feed]) -> list[FeedResult]:
        return [self._fetch(feed) for feed in feeds]
