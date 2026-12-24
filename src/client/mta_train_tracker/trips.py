"""What the core knows about the outside feeds: plain trips, and the interface that supplies them.

Nothing here (or in the rest of the core) knows about protobuf or the MTA's servers.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple, Protocol

from mta_train_tracker.lines import Feed


class Stop(NamedTuple):
    stop_id: str
    eta: int  # Unix seconds; 0 if the feed gave no time


class Trip(NamedTuple):
    route: str
    stops: list[Stop]  # in the order the train will make them


@dataclass(frozen=True)
class FeedResult:
    feed: Feed
    trips: list[Trip] | None  # None if the feed failed
    bytes: int
    fetch_ms: float
    parse_ms: float
    error: str | None = None


class FeedGateway(Protocol):
    """Anything with this method is a gateway: the real MTA, recorded files, or a test fake."""

    def fetch(self, feeds: Iterable[Feed]) -> list[FeedResult]:
        """One result per feed, in the order given. Failures are reported, not raised."""
        ...
