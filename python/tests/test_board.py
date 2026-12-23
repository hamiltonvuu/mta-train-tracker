from datetime import datetime, timedelta

import pytest
from PIL import Image

from mta_train_tracker.arrivals import Arrival
from mta_train_tracker.board import (
    EMOJIS, HEIGHT, ICONS, MARGIN, MONTH_EMOJIS, NARROW, RING, WHITE, SOON, WIDE, Layout, render,
)
from mta_train_tracker.lines import Borough, Line
from mta_train_tracker.stations import STOP_NAMES
from mta_train_tracker.weather import Weather, icon_for

NOW = datetime(2026, 12, 21, 12, 34).astimezone()
BLACK = (0, 0, 0)
ROUTES = {r for line in Line for r in line.route_ids}
both_layouts = pytest.mark.parametrize("layout", [NARROW, WIDE])


def train(route: str, minutes: float, destination: str = "Astoria-Ditmars Blvd") -> Arrival:
    return Arrival(route, destination, NOW + timedelta(minutes=minutes))


def white_box(image: Image.Image) -> tuple[int, int, int, int]:
    """Bounding box of the pure white pixels: the letter inside a ring."""
    lit = [
        (x, y) for x in range(image.width) for y in range(image.height) if image.getpixel((x, y)) == WHITE
    ]
    xs, ys = [x for x, _ in lit], [y for _, y in lit]
    return min(xs), min(ys), max(xs) + 1, max(ys) + 1


@both_layouts
def test_every_route_and_name_fits_its_columns(layout: Layout) -> None:
    for route in ROUTES | {"??", ""}:
        assert render([[train(route, 5)]], 0, NOW, layout=layout).size == (layout.width, HEIGHT)
    minutes_x = layout.minutes_end - 15
    for name in STOP_NAMES.values():
        image = render([[train("A", 18, name)]], 0, NOW, layout=layout, scroll=9)
        assert all(image.getpixel((minutes_x - 1, y)) == BLACK for y in range(16)), name
        if layout.side_x is not None:  # and one separates the minutes from the divider
            assert all(image.getpixel((layout.side_x - 3, y)) == BLACK for y in range(16)), name
    right = render([[train("A", 18)]], 0, NOW).crop((NARROW.minutes_end, 0, NARROW.width, HEIGHT))
    assert right.getbbox() is None


@both_layouts
def test_only_names_that_do_not_fit_scroll(layout: Layout) -> None:
    def name_area(name: str, scroll: int) -> bytes:
        image = render([[train("A", 18, name)]], 0, NOW, layout=layout, scroll=scroll)
        end = layout.text_x + layout.name_chars * 5 - 1
        return image.crop((layout.text_x, 0, end, 16)).tobytes()

    assert name_area("South Ferry", 0) == name_area("South Ferry", 50)
    long = "Astoria-Ditmars Blvd"
    # It starts on the first characters and ends on the last ones.
    assert name_area(long, 0) == name_area(long[: layout.name_chars], 0)
    assert name_area(long, 999) == name_area(long[-layout.name_chars :], 0)
    assert name_area(long, 10) == name_area(long[2:], 0)  # two characters along


def test_shows_the_borough_when_known() -> None:
    known = Arrival("N", "Coney Island-Stillwell Av", NOW + timedelta(minutes=5), Borough.MANHATTAN)
    assert render([[known]], 0, NOW).tobytes() == render([[train("N", 5, "Manhattan")]], 0, NOW).tobytes()


def test_letters_are_white_and_exactly_centred() -> None:
    for route in sorted(ROUTES - {"SI"}):
        ring = render([[train(route, 5)]], 0, NOW).crop(
            (MARGIN, MARGIN, MARGIN + RING, MARGIN + RING)
        )
        left, top, right, bottom = white_box(ring)
        if route == "Q":
            bottom -= 1  # the tail
        assert (left, top) == (RING - right, RING - bottom), route


@both_layouts
def test_times_of_six_minutes_or_less_are_orange(layout: Layout) -> None:
    def time_colours(minutes: float) -> set:
        image = render([[train("N", minutes)]], 0, NOW, layout=layout)
        area = image.crop((layout.minutes_end - 15, 0, layout.minutes_end, 16))
        return {area.getpixel((x, y)) for x in range(area.width) for y in range(area.height)} - {(0, 0, 0)}

    assert time_colours(0) == time_colours(6.9) == {SOON}  # 6.9 shows as "6m"
    assert time_colours(7) == {WHITE}


def test_sections_cycle_independently_and_skip_departed() -> None:
    long = [train("N", m) for m in (-1, 2, 4, 6, 8, 10)]
    short = [train("E", 3)]

    def page(n: int) -> bytes:
        return render([long, short], n, NOW).tobytes()

    assert page(0) == render([long[1:3], short], 0, NOW).tobytes()
    assert page(1) == render([long[3:5], short], 0, NOW).tobytes()
    assert page(2) == render([long[5:], short], 0, NOW).tobytes()
    assert page(3) == page(0)


@both_layouts
def test_edges_stay_blank_and_rows_are_evenly_spaced(layout: Layout) -> None:
    trains = [train("A", 5), train("6", 9)]
    weather = Weather(104, 104, 88, "sun")
    image = render([trains, trains], 0, NOW, layout=layout, weather=weather)
    left, top, right, bottom = image.getbbox() or (0, 0, 0, 0)
    assert (left, top, HEIGHT - bottom) == (MARGIN, MARGIN, MARGIN)
    assert layout.width - right >= MARGIN
    # Flipped top to bottom, the ring outlines land in the same places.
    edge = [image.getpixel((MARGIN, y)) != BLACK for y in range(HEIGHT)]
    assert edge == edge[::-1]


def test_empty_section_shows_no_bullet() -> None:
    assert render([[], []], 0, NOW).crop((0, 0, NARROW.text_x, 30)).getbbox() is None


def test_side_column_fits_every_day_and_any_weather() -> None:
    assert WIDE.side_x is not None

    def check(now: datetime, weather: Weather | None) -> Image.Image:
        image = render([[], []], 0, now, layout=WIDE, weather=weather)
        for x in (WIDE.side_x - 1, WIDE.width - 1):  # type: ignore[operator]
            assert image.crop((x, 0, x + 1, HEIGHT)).getbbox() is None, (now, weather)
        return image

    for day in range(365):
        check(datetime(2026, 1, 1, 12, 58).astimezone() + timedelta(days=day), None)
    for icon in ICONS:
        for temp, high, low in ((104, 104, 88), (-4, 9, -12), (35, 47, 31)):
            check(NOW, Weather(temp, high, low, icon))
    assert check(NOW, None).crop((WIDE.side_x, 40, WIDE.width, HEIGHT)).getbbox() is None


def test_month_emojis_are_15x15_and_only_show_in_their_month() -> None:
    assert {name for pair in MONTH_EMOJIS.values() for name in pair} <= set(EMOJIS)
    for rows in EMOJIS.values():
        assert [len(row) for row in rows] == [15] * 15
    area = (WIDE.side_x or 0, 22, WIDE.width, 39)
    december = render([[], []], 0, NOW, layout=WIDE)
    march = render([[], []], 0, NOW.replace(month=3), layout=WIDE)
    assert december.crop(area).getbbox() is not None
    assert march.crop(area).getbbox() is None


def test_every_weather_code_has_an_icon() -> None:
    assert {icon_for(code, day) for code in range(100) for day in (True, False)} == set(ICONS)
