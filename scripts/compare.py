"""Run the Python, Go, Rust and TypeScript servers on the same saved feeds, check that they
give identical answers, and time them.

    uv run --project src/python python scripts/compare.py

Feeds are downloaded once and served locally, so every backend processes the same
bytes. Download times here are meaningless; see the sign's debug page for live ones.

--recorded uses the snapshot in tests/fixtures/ through each server's fixture gateway
instead, so results can be compared between runs, such as before and after a change.
"""

import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Collection
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests

from mta_train_tracker.gateways.mta import MtaGateway
from mta_train_tracker.lines import Borough, Feed
from mta_train_tracker.stations import Station

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
PYTHON = SRC / "python"
PORTS = {"python": 18900, "go": 18901, "rust": 18902, "typescript": 18903}  # not the ports you run them on
SAMPLES = 10  # refreshes to take the median of, one a second
SEARCHES = 300

TIMED = {
    "Queensboro Plaza, N W to Manhattan": {
        "station": "QUEENSBORO_PLAZA", "toward": "MANHATTAN",
        "lines": ["N", "W"], "within_minutes": 45,
    },
    "Queens Plaza, all trains": {"station": "QUEENS_PLAZA", "within_minutes": 45},
}


def build(folder: Path, languages: Collection[str] = tuple(PORTS)) -> dict[str, list[str]]:
    """Compile what needs it, and return the command that starts each server."""
    cargo = shutil.which("cargo") or str(Path.home() / ".cargo/bin/cargo")
    go_binary = folder / "go-server"
    node_project = SRC / "typescript"
    if "typescript" in languages and not (node_project / "node_modules").is_dir():
        subprocess.run(["npm", "ci"], cwd=node_project, check=True)
    steps = {
        "typescript": (["npm", "run", "--silent", "build"], node_project),
        "go": (["go", "build", "-o", str(go_binary), "./cmd/server"], SRC / "go"),
        "rust": ([cargo, "build", "--release", "--quiet"], SRC / "rust"),
    }
    builds = [subprocess.Popen(c, cwd=cwd) for name, (c, cwd) in steps.items() if name in languages]
    if any([b.wait() for b in builds]):
        raise SystemExit("build failed")
    commands = {
        "python": [sys.executable, str(PYTHON / "scripts/server.py")],
        "go": [str(go_binary)],
        "rust": [str(SRC / "rust/target/release/mta-server")],
        "typescript": ["node", str(SRC / "typescript/dist/src/main.js")],
    }
    return {name: command for name, command in commands.items() if name in languages}


def save_feeds(folder: Path) -> float:
    total, mta = 0, MtaGateway()
    for feed in Feed:
        data = mta.download(feed)
        (folder / feed.value).write_bytes(data)
        total += len(data)
    return total / 1024


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def url(backend: str, path: str) -> str:
    return f"http://127.0.0.1:{PORTS[backend]}{path}"


def wait_for(session: requests.Session, backend: str, process: subprocess.Popen) -> dict:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise SystemExit(f"the {backend} server exited; is port {PORTS[backend]} taken?")
        try:
            response = session.get(url(backend, "/status"), timeout=2)
            if response.ok:
                return response.json()
        except requests.ConnectionError:
            pass
        time.sleep(0.2)
    raise SystemExit(f"the {backend} server never became ready")


def searches() -> list[dict]:
    """Every station name with a few filters, then some searches that should be refused."""
    good: list[dict] = []
    for name in Station.__members__:
        good.append({"station": name})
        good.append({"station": name, "direction": "N", "within_minutes": 20})
        good.extend({"station": name, "toward": b.name} for b in Borough)
    for lines in (["SIX"], ["SEVEN", "N"], ["F", "E"], ["SHUTTLE_42_ST"], []):
        good.append({"station": "QUEENSBORO_PLAZA", "lines": lines})
        good.append({"station": "TIMES_SQ_42_ST", "lines": lines})
    bad = [
        {}, {"station": "NOPE"}, {"station": "QUEENS_PLAZA", "direction": "E"},
        {"station": "QUEENS_PLAZA", "toward": "NOWHERE"},
        {"station": "QUEENS_PLAZA", "lines": "N"},
        {"station": "QUEENS_PLAZA", "lines": ["NOPE"]},
        {"station": "QUEENS_PLAZA", "within_minutes": "45"},
        {"station": "QUEENS_PLAZA", "towards": "MANHATTAN"},
    ]
    return good + bad


def check_parity(session: requests.Session) -> tuple[int, list[str]]:
    wanted, problems = searches(), []
    answers: dict = {}
    for search in wanted:
        # A train can leave between two requests, so a difference gets one more try.
        for _ in range(2):
            answers = {}
            for backend in PORTS:
                r = session.post(url(backend, "/search-arrivals"), json=search, timeout=5)
                # Error wording differs between languages; only the status has to match.
                answers[backend] = (r.status_code, r.json().get("arrivals"))
            if all(answer == answers["python"] for answer in answers.values()):
                break
        else:
            different = [b for b in PORTS if answers[b] != answers["python"]]
            problems.append(f"{search}: {', '.join(different)} differ from python")
    return len(wanted), problems


def time_searches(session: requests.Session, backend: str, search: dict) -> dict[str, float]:
    lookups, serializes, totals, size = [], [], [], 0
    for _ in range(SEARCHES):
        start = time.perf_counter()
        response = session.post(url(backend, "/search-arrivals"), json=search, timeout=5)
        totals.append((time.perf_counter() - start) * 1000)
        timing = dict(
            part.strip().split(";dur=") for part in response.headers["Server-Timing"].split(",")
        )
        lookups.append(float(timing["lookup"]))
        serializes.append(float(timing["serialize"]))
        size = len(response.content)
    return {
        "lookup": statistics.median(lookups),
        "serialize": statistics.median(serializes),
        "round trip": statistics.median(totals),
        "bytes": size,
    }


def table(title: str, rows: dict[str, list[str]]) -> None:
    print(f"\n{title}")
    print(f"  {'':<28}" + "".join(f"{backend:>12}" for backend in PORTS))
    for label, cells in rows.items():
        print(f"  {label:<28}" + "".join(f"{cell:>12}" for cell in cells))


def main() -> None:
    recorded = "--recorded" in sys.argv
    processes: dict[str, subprocess.Popen] = {}
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        feeds = folder / "feeds"
        feeds.mkdir()
        print("building Go, Rust and TypeScript...")
        commands = build(folder)
        if not recorded:
            print(f"saved the 8 feeds, {save_feeds(feeds):.0f} KB")
        files = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(feeds)))
        threading.Thread(target=files.serve_forever, daemon=True).start()
        source = ["--feeds", f"http://127.0.0.1:{files.server_port}/"]
        if recorded:
            source = ["--fixtures", str(ROOT / "tests" / "fixtures"), "--fixture-start", str(int(time.time()))]
        session = requests.Session()
        try:
            for backend, command in commands.items():
                processes[backend] = subprocess.Popen(
                    [*command, "--port", str(PORTS[backend]), "--refresh", "1", *source],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=os.environ,
                )
            for backend, process in processes.items():
                wait_for(session, backend, process)

            samples: dict[str, list[dict]] = {backend: [] for backend in PORTS}
            for _ in range(SAMPLES):
                time.sleep(1)
                for backend in PORTS:
                    samples[backend].append(session.get(url(backend, "/status"), timeout=5).json())

            def median(backend: str, key: str) -> float:
                return statistics.median(s[key] for s in samples[backend])

            table(f"Refresh, median of {SAMPLES} (same bytes for all)", {
                "parse (protobuf decode)": [f"{median(b, 'parse_ms'):.1f} ms" for b in PORTS],
                "index (by station)": [f"{median(b, 'index_ms'):.1f} ms" for b in PORTS],
                "cached arrivals": [str(samples[b][-1]["arrivals"]) for b in PORTS],
                "stations": [str(samples[b][-1]["stations"]) for b in PORTS],
            })
            for title, search in TIMED.items():
                timed = {b: time_searches(session, b, search) for b in PORTS}
                table(f"{title}, median of {SEARCHES}", {
                    "server lookup": [f"{timed[b]['lookup']:.3f} ms" for b in PORTS],
                    "server serialize": [f"{timed[b]['serialize']:.3f} ms" for b in PORTS],
                    "round trip (Python client)": [f"{timed[b]['round trip']:.2f} ms" for b in PORTS],
                    "reply size": [f"{timed[b]['bytes']:.0f} B" for b in PORTS],
                })

            count, problems = check_parity(session)
            if problems:
                print(f"\n{len(problems)} of {count} searches DIFFER:")
                print("\n".join(problems[:10]))
                raise SystemExit(1)
            print(f"\nparity: all {count} searches gave the same answer from all of them")
        finally:
            for process in processes.values():
                process.terminate()
            for process in processes.values():
                process.wait(timeout=10)
            files.shutdown()


if __name__ == "__main__":
    main()
