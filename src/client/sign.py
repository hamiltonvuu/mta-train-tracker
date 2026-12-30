"""Four rows of trains on an LED sign: Queensboro Plaza on top, Queens Plaza below.

The 128x64 size adds a side column with the time, date and weather.

This only draws. Trains come from scripts/server.py, which must be running too
(or another language's: --server http://127.0.0.1:8901, 8902 or 8903). The debug page
times every one that is running.

Uses the real panel when the rgbmatrix library is installed (on the Pi), and
otherwise an emulator. Open http://localhost:8888 (96x64) or http://localhost:8890
(128x64) to see the emulated board with a separate debug pane below it. The two
sizes use different ports, so both can run at once.

    uv run python scripts/sign.py                     # live trains, 96x64
    uv run python scripts/sign.py --size 128x64       # with time, date and weather
    uv run python scripts/sign.py --demo              # made-up trains, no network
    uv run python scripts/sign.py --preview sign.png  # save every page as one image
    uv run python scripts/sign.py --bench             # how fast can we draw?
"""

import argparse
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw

import requests

from mta_train_tracker.arrivals import Arrival
from mta_train_tracker.board import HEIGHT, NARROW, ROWS_PER_SECTION, WIDE, Layout, render
from mta_train_tracker.gateways.open_meteo import fetch_weather
from mta_train_tracker.gateways.train_server import QueryStats, TrainClient
from mta_train_tracker.lines import Borough, Line
from mta_train_tracker.stations import Station
from mta_train_tracker.weather import Weather
from debug_page import serve as serve_debug_page

PAGE_SECONDS = 5  # how long each pair of trains stays up
SCROLL_AFTER = 1.0  # seconds a long name rests before it scrolls
SCROLL_SPEED = 26  # LEDs per second, the same for every name; all but the very longest fit in a page
REFRESH_SECONDS = 30
RETRY_SECONDS = 3  # while the server is down or still loading
AFTER_SERVER_SECONDS = 2  # ask this long after the server starts refreshing, so answers are fresh
FRAME_SECONDS = 0.05
WEATHER_SECONDS = 600
WEATHER_MAX_AGE = timedelta(hours=1)  # hide it rather than show old weather
# Size -> layout and page port. The bare emulator is on the next port up.
SIZES: dict[str, tuple[Layout, int]] = {"96x64": (NARROW, 8888), "128x64": (WIDE, 8890)}
MAX_MINUTES = 180  # the server refuses to look further ahead
# The servers, for the debug page to compare.
BACKENDS = {
    "python": "http://127.0.0.1:8900",
    "go": "http://127.0.0.1:8901",
    "rust": "http://127.0.0.1:8902",
    "typescript": "http://127.0.0.1:8903",
}
PITCH_MM, LED_MM = 4, 2  # P4 panel: LED centres 4mm apart, each lamp about 2mm wide
NEW_YORK = ZoneInfo("America/New_York")

log = logging.getLogger("sign")


@dataclass
class Section:
    """Two rows of the sign: what to ask for, and the latest answer."""

    name: str  # for logs and the debug pane
    station: Station
    toward: Borough | None = None  # None for every direction
    lines: frozenset[Line] | None = None  # None for all
    trains: list[Arrival] = field(default_factory=list)
    stats: QueryStats | None = None
    queried_at: datetime | None = None

    def refresh(self, client: TrainClient, minutes: int) -> None:
        self.trains, self.stats = client.arrivals(
            self.station, toward=self.toward, lines=self.lines, within_minutes=minutes
        )
        self.queried_at = datetime.now(NEW_YORK)


def call_row(backend: str, ok: bool, stats: QueryStats, queried_at: datetime, trains: int) -> dict:
    """One API call, as a row of the debug page."""
    return {"ok": ok, "cells": [
        backend,
        stats.request,
        f"{queried_at:%H:%M:%S}",
        f"{stats.lookup_ms:.3f} ms",
        f"{stats.serialize_ms:.3f} ms",
        f"{stats.fetch_ms:.1f} ms",
        f"{stats.deserialize_ms:.2f} ms",
        f"{stats.total_ms:.1f} ms",
        f"{stats.bytes / 1024:.1f} KB",
        str(trains),
    ]}


def server_row(backend: str, ok: bool, s: dict) -> dict:
    """One server's last refresh, as a row of the debug page."""
    return {"ok": ok and s["feeds_ok"] == s["feeds_total"], "cells": [
        backend,
        f"{datetime.fromisoformat(s['refreshed_at']):%H:%M:%S}",
        f"{s['download_ms']:.0f} ms",
        f"{s['parse_ms']:.1f} ms",
        f"{s['index_ms']:.1f} ms",
        f"{s['feeds_ok']}/{s['feeds_total']}",
        f"{s['kilobytes']:.0f} KB",
        f"{s['arrivals']} at {s['stations']} stations",
    ]}


SECTIONS = [
    Section(
        "Queensboro Plaza (N W to Manhattan)",
        Station.QUEENSBORO_PLAZA, Borough.MANHATTAN, frozenset({Line.N, Line.W}),
    ),
    Section("Queens Plaza (all trains)", Station.QUEENS_PLAZA),
]


class Refresher:
    """Asks the server in the background, so a slow answer never freezes the sign."""

    def __init__(self, url: str, minutes: int) -> None:
        self.client = TrainClient(url)
        self.minutes = minutes  # how far ahead to ask for trains
        self.backend = next((name for name, u in BACKENDS.items() if u == url), "server")
        self.others = {name: TrainClient(u, log_level=logging.NOTSET) for name, u in BACKENDS.items() if u != url}
        self.compared: dict[str, tuple[dict, list[tuple[int, QueryStats]]]] = {}
        self.loaded = False
        self.ok = True
        self.next_at = time.monotonic()
        self.server: dict | None = None  # its last /status

    def refresh(self) -> None:
        for section in SECTIONS:
            section.refresh(self.client, self.minutes)
        self.server = self.client.status()
        self.loaded = True
        self.compare()

    def compare(self) -> None:
        """Make the same calls to the other servers, only to time them."""
        compared = {}
        for name, client in self.others.items():
            try:
                status = client.status()
                calls = []
                for s in SECTIONS:
                    trains, stats = client.arrivals(
                        s.station, toward=s.toward, lines=s.lines, within_minutes=self.minutes
                    )
                    calls.append((len(trains), stats))
            except requests.RequestException:
                continue  # not running
            compared[name] = status, calls
        self.compared = compared

    def run_forever(self) -> None:
        while True:
            try:
                self.refresh()
                self.ok = True
                assert self.server is not None
                wait = self.server["next_refresh_in"] + AFTER_SERVER_SECONDS
            except requests.RequestException as e:
                # Keep the last trains; they drop off as their ETAs pass.
                if self.ok:
                    log.warning("no answer from the train server: %s", e)
                self.ok = False
                wait = RETRY_SECONDS
            except Exception:
                log.exception("refresh failed; keeping the last trains")
                self.ok = False
                wait = RETRY_SECONDS
            self.next_at = time.monotonic() + wait
            time.sleep(wait)

    def empty_text(self) -> str:
        if not self.ok:
            return "Offline"
        return "No trains" if self.loaded else "Loading..."

    def server_rows(self) -> list[dict]:
        if self.server is None:
            state = "waiting" if self.ok else "not running"
            own = {"ok": self.ok, "cells": [self.backend, state] + [""] * 6}
        else:
            own = server_row(self.backend, self.ok, self.server)
        return [own] + [server_row(name, True, status) for name, (status, _) in self.compared.items()]

    def call_rows(self) -> list[dict]:
        rows = []
        for i, section in enumerate(SECTIONS):
            if section.stats is None or section.queried_at is None:
                rows.append({"ok": self.ok, "cells": [self.backend, section.name] + [""] * 8})
                continue
            at = section.queried_at
            rows.append(call_row(self.backend, self.ok, section.stats, at, len(section.trains)))
            for name, (_, calls) in self.compared.items():
                trains, stats = calls[i]
                rows.append(call_row(name, True, stats, at, trains))
        return rows


class WeatherReport:
    """Refetches in the background, and keeps the last answer if the service is down."""

    def __init__(self) -> None:
        self.latest: Weather | None = None
        self.fetched_at: datetime | None = None
        self.ms = 0.0
        self.ok = True

    def refresh(self) -> None:
        start = time.perf_counter()
        try:
            self.latest = fetch_weather()
            self.fetched_at = datetime.now(NEW_YORK)
            self.ok = True
        except Exception as e:
            self.ok = False
            log.warning("weather failed: %s", e)
        self.ms = (time.perf_counter() - start) * 1000
        log.info("weather: %s in %.0fms", self.latest, self.ms)

    def run_forever(self) -> None:
        while True:
            self.refresh()
            time.sleep(WEATHER_SECONDS if self.ok else 60)

    def current(self) -> Weather | None:
        if self.fetched_at is None or datetime.now(NEW_YORK) - self.fetched_at > WEATHER_MAX_AGE:
            return None
        return self.latest

    def debug(self) -> dict:
        queried = f"{self.fetched_at:%H:%M:%S}" if self.fetched_at else "waiting"
        return {"ok": self.ok, "cells": [queried, f"{self.ms:.0f} ms"]}


def load_demo(report: WeatherReport) -> None:
    now = datetime.now(NEW_YORK)
    report.latest, report.fetched_at = Weather(35, 47, 31, "rain"), now

    def at(train: str, toward: Borough, minutes: float) -> Arrival:
        return Arrival(train, toward, now + timedelta(minutes=minutes, seconds=30), toward)

    m, q = Borough.MANHATTAN, Borough.QUEENS
    manhattan = [at("N", m, 0), at("W", m, 4), at("N", m, 11), at("W", m, 42)]
    plaza = [
        at("E", m, 1), at("F", q, 2), at("R", q, 5), at("E", q, 8),
        at("FX", m, 13), at("R", m, 16), at("F", m, 19),
    ]
    for section, trains in zip(SECTIONS, (manhattan, plaza)):
        section.trains = trains


def _draw_leds(adapter, mask: Image.Image) -> None:
    """Emulator only: draw each LED with the dark gaps a real panel has."""
    pitch = adapter.options.pixel_size
    size = max(1, round(pitch * LED_MM / PITCH_MM))
    start = (pitch - size) // 2
    draw = ImageDraw.Draw(mask)
    for y in range(start, mask.height, pitch):
        for x in range(start, mask.width, pitch):
            draw.ellipse((x, y, x + size - 1, y + size - 1), fill=255)


def make_matrix(args: argparse.Namespace, layout: Layout, port: int):
    """The panel, and whether it is the emulator."""
    try:
        from rgbmatrix import RGBMatrix, RGBMatrixOptions  # pyright: ignore[reportMissingImports]
        emulated = False
        log.info("using the real LED panel")
    except ImportError:
        from RGBMatrixEmulator import RGBMatrix, RGBMatrixOptions
        from RGBMatrixEmulator.adapters.base import BaseAdapter
        # The emulator's own spacing setting does nothing in the browser.
        setattr(BaseAdapter, "_draw_circle_mask", _draw_leds)
        emulated = True
        log.info("rgbmatrix not installed; using the emulator")

    options = RGBMatrixOptions()
    options.rows = args.rows
    options.cols = args.cols or layout.width
    options.chain_length = args.chain
    options.pixel_mapper_config = args.mapper
    options.hardware_mapping = args.mapping
    options.gpio_slowdown = args.slowdown
    options.brightness = 100 if emulated else args.brightness
    if emulated:
        setattr(options.browser, "port", port)
    # Dropping root would stop us reading certificates from a private home folder.
    options.drop_privileges = False  # pyright: ignore[reportAttributeAccessIssue]
    matrix = RGBMatrix(options=options)
    if (matrix.width, matrix.height) != (layout.width, HEIGHT):
        raise SystemExit(
            f"These panel settings make {matrix.width}x{matrix.height}, but the sign is {layout.width}x{HEIGHT}. "
            "Check --size, --rows, --cols, --chain and --mapper."
        )
    return matrix, emulated


def bench(matrix, layout: Layout, report: WeatherReport, seconds: float = 5) -> None:
    canvas = matrix.CreateFrameCanvas()
    draw_s = push_s = 0.0
    frames = 0
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        t0 = time.perf_counter()
        image = render(
            [s.trains for s in SECTIONS], frames, datetime.now(NEW_YORK),
            layout=layout, weather=report.current(), scroll=frames % 100,
        )
        t1 = time.perf_counter()
        canvas.SetImage(image)
        canvas = matrix.SwapOnVSync(canvas)
        draw_s, push_s, frames = draw_s + t1 - t0, push_s + time.perf_counter() - t1, frames + 1
    print(
        f"{frames} frames in {seconds:.0f}s = {frames / seconds:.0f} fps "
        f"(draw {draw_s / frames * 1000:.2f}ms, send to panel {push_s / frames * 1000:.2f}ms per frame)"
    )


@dataclass
class Speed:
    checks: float = 0.0  # times per second the sign looks for something new to draw
    draw_ms: float = 0.0


def debug_info(
    refresher: Refresher, speed: Speed, layout: Layout, report: WeatherReport, demo: bool
) -> dict:
    wait = "never (demo)" if demo else f"{max(0.0, refresher.next_at - time.monotonic()):.0f}s"
    tables = [
        {
            "title": f"Servers: MTA feeds into the cache, every {REFRESH_SECONDS}s",
            "columns": [
                "backend", "last refresh", "download", "parse", "index", "feeds ok", "size",
                "cached trains",
            ],
            "rows": refresher.server_rows(),
        },
        {
            "title": "API calls (fetch includes the server's lookup and serialize)",
            "columns": [
                "backend", "request", "last queried", "server lookup", "server serialize",
                "client fetch", "client deserialize", "total", "size", "trains",
            ],
            "rows": refresher.call_rows(),
        },
    ]
    if layout is WIDE:
        tables.append({
            "title": f"Weather, every {WEATHER_SECONDS // 60} min",
            "columns": ["last queried", "total"],
            "rows": [report.debug()],
        })
    summary = (
        f"next query {wait}  |  board {layout.width} x {HEIGHT}  |  cycle {PAGE_SECONDS}s  |  "
        f"checks {speed.checks:.0f} per second  |  draw {speed.draw_ms:.2f} ms"
    )
    return {"summary": summary, "tables": tables}


def scroll_at(seconds: float) -> int:
    """How many LEDs long names have moved, this long after their page appeared."""
    return max(0, int((seconds - SCROLL_AFTER) * SCROLL_SPEED))


def run(
    matrix, refresher: Refresher, speed: Speed, layout: Layout, report: WeatherReport
) -> None:
    canvas = matrix.CreateFrameCanvas()
    shown = b""
    start = time.monotonic()
    last = time.perf_counter() - FRAME_SECONDS
    speed.checks = 1 / FRAME_SECONDS
    while True:
        t0 = time.perf_counter()
        speed.checks = 0.9 * speed.checks + 0.1 / (t0 - last)  # smoothed
        last = t0
        page, seconds = divmod(time.monotonic() - start, PAGE_SECONDS)
        image = render(
            [s.trains for s in SECTIONS],
            int(page),
            datetime.now(NEW_YORK),
            refresher.empty_text(),
            layout,
            report.current(),
            scroll_at(seconds),
        )
        speed.draw_ms = 0.9 * speed.draw_ms + 0.1 * (time.perf_counter() - t0) * 1000
        if image.tobytes() != shown:
            shown = image.tobytes()
            canvas.SetImage(image)
            canvas = matrix.SwapOnVSync(canvas)
        time.sleep(FRAME_SECONDS)


def preview(path: str, layout: Layout, report: WeatherReport) -> None:
    now = datetime.now(NEW_YORK)
    pages = max(1, *(-(-len(s.trains) // ROWS_PER_SECTION) for s in SECTIONS))
    images = [
        render([s.trains for s in SECTIONS], i, now, layout=layout, weather=report.current())
        for i in range(pages)
    ]
    step = images[0].height + 4
    sheet = Image.new("RGB", (layout.width, step * pages - 4), (60, 60, 60))
    for i, image in enumerate(images):
        sheet.paste(image, (0, i * step))
    sheet.resize((sheet.width * 6, sheet.height * 6), Image.Resampling.NEAREST).save(path)
    print("saved", path)


def minutes_ahead(text: str) -> int:
    minutes = int(text)
    if not 1 <= minutes <= MAX_MINUTES:
        raise argparse.ArgumentTypeError(f"must be from 1 to {MAX_MINUTES}")
    return minutes


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--size", choices=SIZES, default="96x64")
    p.add_argument("--server", default="http://127.0.0.1:8900", help="where scripts/server.py is")
    p.add_argument("--minutes", type=minutes_ahead, default=30, help="show trains due this soon (default: 30)")
    p.add_argument("--demo", action="store_true", help="made-up trains, no network")
    p.add_argument("--preview", metavar="PNG", help="save all pages, enlarged, and exit")
    p.add_argument("--bench", action="store_true", help="draw as fast as possible for 5s and exit")
    p.add_argument("--no-debug", action="store_true", help="don't serve the debug page")
    panel = p.add_argument_group("panel wiring (must add up to --size)")
    panel.add_argument("--rows", type=int, default=64)
    panel.add_argument("--cols", type=int, help="default: the full width")
    panel.add_argument("--chain", type=int, default=1)
    panel.add_argument("--mapper", default="", help='e.g. "Rotate:90"')
    panel.add_argument("--mapping", default="adafruit-hat", help="adafruit-hat-pwm with the solder mod")
    panel.add_argument("--slowdown", type=int, default=2, help="raise if the picture flickers")
    panel.add_argument("--brightness", type=int, default=60)
    args = p.parse_args()
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)

    layout, port = SIZES[args.size]
    refresher = Refresher(args.server.rstrip('/'), args.minutes)
    report = WeatherReport()
    if args.demo or args.bench:
        load_demo(report)
        refresher.loaded = True
    if args.preview:
        if not refresher.loaded:
            refresher.refresh()
            if layout is WIDE:
                report.refresh()
        preview(args.preview, layout, report)
        return

    matrix, emulated = make_matrix(args, layout, port if args.no_debug else port + 1)
    if args.bench:
        bench(matrix, layout, report)
        return
    if not refresher.loaded:
        threading.Thread(target=refresher.run_forever, daemon=True).start()
        if layout is WIDE:
            threading.Thread(target=report.run_forever, daemon=True).start()
    speed = Speed()
    if emulated and not args.no_debug:
        serve_debug_page(
            lambda: debug_info(refresher, speed, layout, report, args.demo),
            port, f"http://localhost:{port + 1}", args.size, matrix.width * matrix.options.pixel_size,
        )
        log.info("board and debug pane: http://localhost:%d", port)
    try:
        run(matrix, refresher, speed, layout, report)
    except KeyboardInterrupt:
        matrix.Clear()


if __name__ == "__main__":
    main()
