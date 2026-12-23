"""Poll several MTA station queries every INTERVAL_SECONDS and print upcoming trains."""

from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from mta_train_tracker.arrivals import Arrival, upcoming
from mta_train_tracker.gateways.mta import MtaGateway
from mta_train_tracker.lines import Borough, Line
from mta_train_tracker.stations import Station

GATEWAY = MtaGateway()
INTERVAL_SECONDS = 15
MAX_TRAINS_SHOWN = 8


@dataclass(frozen=True)
class Query:
    station: Station
    toward: Borough | None = None
    lines: frozenset[Line] | None = None
    within_minutes: float | None = None


QUERIES = [
    Query(Station.QUEENSBORO_PLAZA, within_minutes=30),
    Query(Station.QUEENS_PLAZA, within_minutes=30),
    Query(Station.HIGH_ST, within_minutes=30),
    Query(Station.S59_ST_COLUMBUS_CIRCLE, within_minutes=30),
]

log = logging.getLogger("watch")


class Stats:
    def __init__(self) -> None:
        self.query_count = 0
        self.total_ms = 0.0
        self.max_ms = 0.0

    def record(self, ms: float) -> None:
        self.query_count += 1
        self.total_ms += ms
        self.max_ms = max(self.max_ms, ms)

    @property
    def avg_ms(self) -> float:
        return self.total_ms / self.query_count if self.query_count else 0.0


def print_query(query: Query, arrivals: list[Arrival]) -> None:
    label = query.toward or "any direction"
    print(f"== {query.station.name} (toward {label}) ==")
    if not arrivals:
        print("  no trains")
        return
    now = datetime.now(timezone.utc)
    for arrival in arrivals[:MAX_TRAINS_SHOWN]:
        minutes = max(0, int((arrival.eta - now).total_seconds() // 60))
        clock = arrival.eta.strftime("%H:%M:%S")  # New York time
        print(f"  {arrival.train:<4} {arrival.destination:<30} {minutes:>3} min  {clock}")


def run_tick(tick: int, stats: Stats) -> None:
    tick_start = time.perf_counter()
    for query in QUERIES:
        start = time.perf_counter()
        arrivals = upcoming(
            query.station, gateway=GATEWAY,
            toward=query.toward,
            lines=query.lines,
            within_minutes=query.within_minutes,
        )
        stats.record((time.perf_counter() - start) * 1000)
        print_query(query, arrivals)
    tick_ms = (time.perf_counter() - tick_start) * 1000
    log.info(
        "tick %d: %d queries, total %.0f ms, avg %.0f ms/query, max %.0f ms/query",
        tick,
        len(QUERIES),
        tick_ms,
        stats.avg_ms,
        stats.max_ms,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-v", "--verbose", action="store_true", help="enable DEBUG logging")
    parser.add_argument("--once", action="store_true", help="run a single tick and exit")
    args = parser.parse_args()

    logging.basicConfig(
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        level=logging.DEBUG if args.verbose else logging.INFO,
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    stats = Stats()
    tick = 0
    next_slot = time.monotonic()
    try:
        while True:
            tick += 1
            run_tick(tick, stats)
            if args.once:
                return 0
            next_slot += INTERVAL_SECONDS
            now = time.monotonic()
            if now >= next_slot:
                # Overran the slot: skip missed slots rather than running back to back.
                missed = int((now - next_slot) // INTERVAL_SECONDS) + 1
                next_slot += missed * INTERVAL_SECONDS
                log.warning("tick overran its slot; skipped %d slot(s)", missed)
            time.sleep(next_slot - time.monotonic())
    except KeyboardInterrupt:
        print()
        return 0


if __name__ == "__main__":
    sys.exit(main())
