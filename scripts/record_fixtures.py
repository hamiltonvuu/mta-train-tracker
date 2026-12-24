"""Record a full snapshot of the MTA feeds into tests/fixtures/, and the answers expected from it.

    uv run --project src/python python scripts/record_fixtures.py

All three projects can run on it, and tests/integrations checks they give these answers.
The expected answers come from the Python code, so read the diff before committing
a new recording.
"""

import json
import time
from pathlib import Path

from mta_train_tracker.arrivals import build_index, search
from mta_train_tracker.gateways.fixtures import FixtureGateway
from mta_train_tracker.gateways.mta import MtaGateway
from mta_train_tracker.lines import Borough, Feed, Line
from mta_train_tracker.stations import Station

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
SEARCHES: list[dict] = [
    {"station": "QUEENSBORO_PLAZA", "toward": "MANHATTAN", "lines": ["N", "W"]},
    {"station": "QUEENS_PLAZA"},
    {"station": "TIMES_SQ_42_ST", "direction": "N"},
    {"station": "ATLANTIC_AV_BARCLAYS_CTR", "toward": "BROOKLYN"},
    {"station": "COURT_SQ", "lines": ["SEVEN", "G"]},
]


def expected() -> list[dict]:
    """Each search with its trains, as [route, toward, destination, seconds from the start]."""
    start = int(time.time()) + 3600  # ahead of now, so no recorded train counts as gone
    results = FixtureGateway(FIXTURES, start).fetch(Feed)
    index = build_index(t for r in results for t in r.trips or [])
    cases = []
    for body in SEARCHES:
        found = search(
            index,
            Station[body["station"]],
            body.get("direction"),
            toward=Borough[body["toward"]] if "toward" in body else None,
            lines=[Line[n] for n in body["lines"]] if "lines" in body else None,
        )
        trains = [[a.train, a.toward, a.destination, int(a.eta.timestamp()) - start] for a in found]
        cases.append({"search": body, "expect": trains})
    return cases


def main() -> None:
    FIXTURES.mkdir(exist_ok=True)
    mta = MtaGateway()
    for feed in Feed:
        (FIXTURES / f"{feed.value}.pb").write_bytes(mta.download(feed))
    lines = ",\n".join(f"  {json.dumps(case)}" for case in expected())
    (FIXTURES / "expected.json").write_text(f"[\n{lines}\n]\n")
    print("recorded", FIXTURES)


if __name__ == "__main__":
    main()
