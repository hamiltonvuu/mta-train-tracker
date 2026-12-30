"""Draw two stations' trains as a 96x64 or 128x64 image.

The wide layout adds a side column with the time, date and weather. Nothing here
knows about the LED hardware.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import BdfFontFile, Image, ImageDraw, ImageFont

from mta_train_tracker.arrivals import Arrival
from mta_train_tracker.weather import Weather

HEIGHT = 64
ROWS_PER_SECTION = 2
MARGIN = 1  # blank LEDs around the edge
RING = 13  # odd, like the 5x7 letters, so they centre exactly
# 1 blank, ring, 3 blank, ring, 4 for the divider, ring, 3 blank, ring, 1 blank = 64
ROW_TOPS = (1, 17, 34, 50)
DIVIDER_Y = 31  # two rows tall, so it sits exactly in the middle
RING_CUT = 3  # how much of each corner the octagon loses

_FONTS = Path(__file__).resolve().parents[1] / "fonts"


def _load(name: str) -> ImageFont.ImageFont:
    with (_FONTS / f"{name}.bdf").open("rb") as f:
        return BdfFontFile.BdfFontFile(f).to_imagefont()


_FONT = _load("5x8")
_MEDIUM = _load("6x10")
_SMALL = _load("4x6")
_BOLD = _load("helvB10")  # proportional, so it is measured in LEDs, not letters


@dataclass(frozen=True)
class Layout:
    width: int
    text_x: int  # where destinations start
    minutes_end: int  # the minutes are right-aligned to this column
    font: ImageFont.ImageFont  # for destinations, minutes and the empty text
    text_dy: int  # where the text goes, from the bullet's top, to centre the capitals
    name_chars: int | None = None  # cut names to whole letters, at most this many (5x8 only)
    side_x: int | None = None  # where the time, date and weather column starts


# The last 6 columns are left empty.
NARROW = Layout(width=96, text_x=16, minutes_end=90, font=_FONT, text_dy=3, name_chars=11)
WIDE = Layout(width=128, text_x=16, minutes_end=92, font=_BOLD, text_dy=-1, side_x=94)

WHITE, GREY, DIM, AMBER = (255, 255, 255), (110, 110, 110), (60, 60, 60), (255, 170, 0)
SOON = (255, 130, 0)  # orange: brighter on LEDs than red
SOON_MINUTES = 8  # times this close are drawn in SOON
Color = tuple[int, int, int]

_COLORS: dict[str, Color] = {
    **dict.fromkeys("123", (238, 53, 46)),
    **dict.fromkeys("456", (0, 147, 60)),
    "7": (185, 51, 173),
    **dict.fromkeys(["A", "C", "E", "SI"], (60, 120, 255)),  # lighter than the MTA blue, which is hard to read on black
    **dict.fromkeys("BDFM", (255, 99, 25)),
    "G": (108, 190, 69),
    **dict.fromkeys("JZ", (153, 102, 51)),
    "L": (167, 169, 172),
    **dict.fromkeys("NQRW", (252, 204, 10)),
}
_SHUTTLES = {"GS": "S", "FS": "S", "H": "S"}


def _width(text: str, font: ImageFont.ImageFont) -> int:
    """LEDs from the start of `text` to where the next letter would go."""
    return int(font.getlength(text))


def _name(
    image: Image.Image, x: int, y: int, name: str, width: int, layout: Layout, scroll: int
) -> None:
    """Draw a name in a window `width` LEDs wide. Longer names slide left by `scroll` LEDs, up to their end."""
    height = int(layout.font.getbbox("M")[3])  # the whole letter cell, descenders included
    window = Image.new("1", (width, height))
    # A letter's last column is usually blank, but a few in the bold font (a, k, r) light it.
    lit = layout.font.getmask(name, "1").getbbox()
    end = max(_width(name, layout.font) - 1, lit[2] if lit else 0)
    overflow = max(0, end - width)
    ImageDraw.Draw(window).text((-min(scroll, overflow), 0), name, font=layout.font, fill=1)
    image.paste(WHITE, (x, y), window)


def _centered(
    image: Image.Image, cx2: int, cy2: int, text: str, font: ImageFont.ImageFont, color: Color
) -> None:
    """Centre the lit pixels of `text`. Takes doubled coordinates, so centres can fall between LEDs."""
    mask = Image.new("1", (len(text) * 10 + 10, 24))
    ImageDraw.Draw(mask).text((0, 0), text, font=font, fill=1)
    box = mask.getbbox()
    if box is None:
        return
    if text == "Q":  # its tail hangs below the line; centre the round part like the other letters
        box = (box[0], box[1], box[2], box[3] - 1)
    x, y = (cx2 - (box[2] - box[0])) // 2, (cy2 - (box[3] - box[1])) // 2
    image.paste(color, (x - box[0], y - box[1]), mask)


def _bullet(image: Image.Image, x: int, y: int, train: str) -> None:
    express = len(train) > 1 and train.endswith("X")
    line = train.removesuffix("X") if express else train
    color = _COLORS.get(line, (128, 129, 131))
    text = _SHUTTLES.get(line, line)
    end, mid, cut = RING - 1, RING // 2, RING_CUT
    if express:  # the MTA shows express trains as a diamond
        points = [(mid, 0), (end, mid), (mid, end), (0, mid)]
    else:
        points = [
            (cut, 0), (end - cut, 0), (end, cut), (end, end - cut),
            (end - cut, end), (cut, end), (0, end - cut), (0, cut),
        ]
    ImageDraw.Draw(image).polygon([(x + px, y + py) for px, py in points], outline=color)
    font = _FONT if len(text) > 1 else _MEDIUM
    _centered(image, 2 * x + RING, 2 * y + RING, text, font, WHITE)


def render(
    sections: Sequence[Sequence[Arrival]],
    page: int,
    now: datetime,
    empty: str = "No trains",
    layout: Layout = NARROW,
    weather: Weather | None = None,
    scroll: int = 0,
) -> Image.Image:
    """Two rows per section. Each section cycles through its own trains as `page` goes up.

    Arrivals must be sorted by ETA; trains that have already gone are skipped.
    `weather` only shows on the wide layout. `scroll` is how many LEDs to
    slide names that don't fit.
    """
    image = Image.new("RGB", (layout.width, HEIGHT))
    draw = ImageDraw.Draw(image)
    draw.rectangle((MARGIN, DIVIDER_Y, layout.minutes_end - 2, DIVIDER_Y + 1), fill=DIM)
    for i, arrivals in enumerate(sections):
        tops = ROW_TOPS[i * ROWS_PER_SECTION :]
        due = [a for a in arrivals if a.eta >= now]
        if not due:
            # Halfway down the two rows.
            draw.text((layout.text_x, tops[0] + layout.text_dy + 8), empty, font=layout.font, fill=GREY)
            continue
        pages = -(-len(due) // ROWS_PER_SECTION)
        first = page % pages * ROWS_PER_SECTION
        for top, arrival in zip(tops, due[first : first + ROWS_PER_SECTION]):
            _row(image, draw, top, arrival, now, layout, scroll)
    if layout.side_x is not None:
        _side(image, draw, layout.side_x, now, weather)
    return image


def _row(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    y: int,
    arrival: Arrival,
    now: datetime,
    layout: Layout,
    scroll: int,
) -> None:
    _bullet(image, MARGIN, y, arrival.train)
    minutes = int((arrival.eta - now).total_seconds() // 60)
    when = "now" if minutes == 0 else f"{minutes}m"
    when_x = layout.minutes_end - _width(when, layout.font)
    room = when_x - layout.text_x - 2  # leaves 2 blank LEDs before the minutes
    if layout.name_chars is not None:
        letter = _width("M", layout.font)
        room = min(layout.name_chars, (room + 1) // letter) * letter - 1
    text_y = y + layout.text_dy
    _name(image, layout.text_x, text_y, arrival.toward or arrival.destination, room, layout, scroll)
    draw.text((when_x, text_y), when, font=layout.font, fill=SOON if minutes <= SOON_MINUTES else WHITE)


# One letter per LED in the drawings below; "." is off.
_PALETTE: dict[str, Color] = {
    "y": (255, 200, 0), "c": (170, 175, 185), "b": (60, 130, 255), "w": WHITE,
    "r": (230, 30, 30), "d": (130, 10, 10), "s": (255, 180, 130), "k": (20, 20, 20),
}
_CLOUD_ROWS = ["....ccc....", "..ccccccc..", ".ccccccccc.", "ccccccccccc", ".ccccccccc."]
ICONS: dict[str, list[str]] = {
    "sun": [
        ".....y.....", ".y.......y.", "....yyy....", "...yyyyy...", "y..yyyyy..y",
        "...yyyyy...", "....yyy....", ".y.......y.", ".....y.....",
    ],
    "moon": [
        "....www....", "...www.....", "..www......", "..www......", "..www......",
        "..wwww...w.", "...wwwwww..", "....wwww...",
    ],
    "cloud": ["...........", *_CLOUD_ROWS, "..........."],
    "rain": [*_CLOUD_ROWS, "...........", "..b..b..b..", ".b..b..b..."],
    "snow": [*_CLOUD_ROWS, "...........", "..w...w...w", "w...w...w.."],
    "storm": [*_CLOUD_ROWS, ".....yy....", "....yy.....", "...yyyy....", ".....y....."],
    "fog": ["ccccccccc..", "...........", "..ccccccccc", "...........", "ccccccccc..", "...........", "..ccccccccc"],
}


EMOJIS: dict[str, list[str]] = {  # 15x15
    "present": [
        "...yyy...yyy...",
        "..y...y.y...y..",
        "..y...yyy...y..",
        "...yyyyyyyyy...",
        ".rrrrryyyrrrrr.",
        ".rrrrryyyrrrrr.",
        ".rrrrryyyrrrrr.",
        ".dddddyyyddddd.",
        "..rrrryyyrrrr..",
        "..rrrryyyrrrr..",
        "..rrrryyyrrrr..",
        "..rrrryyyrrrr..",
        "..rrrryyyrrrr..",
        "..rrrryyyrrrr..",
        "..rrrryyyrrrr..",
    ],
    "santa": [
        ".....rrrrr.....",
        "....rrrrrrrr...",
        "...rrrrrrrrrr..",
        "..rrrrrrrrr.ww.",
        "..rrrrrrrrr.ww.",
        ".wwwwwwwwwwwww.",
        ".wwwwwwwwwwwww.",
        "..wsssssssssw..",
        "..wsskssskssw..",
        "..wssssrssssw..",
        ".wwwswwwwwswww.",
        ".wwwwwrrrwwwww.",
        "..wwwwwwwwwww..",
        "...wwwwwwwww...",
        ".....wwwww.....",
    ],
}
# Two per month, by month number. Months left out show none.
MONTH_EMOJIS: dict[int, tuple[str, str]] = {12: ("present", "santa")}


def _small_line(draw: ImageDraw.ImageDraw, middle: int, y: int, text: str) -> None:
    """Centre a line of small text. Spaces are 2 LEDs, not 4, so "Wed 12/30" just fits."""
    words = text.split(" ")
    x = (middle - (sum(map(len, words)) * 4 + (len(words) - 1) * 2 - 1)) // 2
    for word in words:
        draw.text((x, y), word, font=_SMALL, fill=WHITE)
        x += len(word) * 4 + 2


def _drawing(image: Image.Image, x: int, y: int, rows: list[str]) -> None:
    for dy, row in enumerate(rows):
        for dx, key in enumerate(row):
            if key != ".":
                image.putpixel((x + dx, y + dy), _PALETTE[key])


def _side(
    image: Image.Image, draw: ImageDraw.ImageDraw, x: int, now: datetime, weather: Weather | None
) -> None:
    draw.line((x - 2, MARGIN, x - 2, HEIGHT - 1 - MARGIN), fill=DIM)
    middle = x + image.width - MARGIN  # doubled, as _centered expects
    _centered(image, middle, 2 * 5, f"{now.hour % 12 or 12}:{now:%M}", _MEDIUM, WHITE)
    _small_line(draw, middle, 13, f"{now:%a} {now.month}/{now.day}")

    emojis = MONTH_EMOJIS.get(now.month, ())
    for emoji, emoji_x in zip(emojis, (middle // 2 - 16, middle // 2 + 1)):
        _drawing(image, emoji_x, 23, EMOJIS[emoji])

    if weather is None:
        return
    rows, temp = ICONS[weather.icon], f"{weather.temp}°"
    font, char_w = (_MEDIUM, 6) if len(temp) <= 3 else (_FONT, 5)  # 100° needs the narrower font
    temp_w = len(temp) * char_w - 1
    left = (middle - len(rows[0]) - 2 - temp_w) // 2
    _drawing(image, left, 47 - len(rows) // 2, rows)
    _centered(image, 2 * (left + len(rows[0]) + 2) + temp_w, 2 * 47, temp, font, AMBER)
    _centered(image, middle, 2 * 60, f"{weather.high}/{weather.low}", _FONT, GREY)
