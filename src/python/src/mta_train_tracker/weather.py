"""What the sign knows about the weather. gateways/open_meteo.py fetches it."""

from dataclasses import dataclass

@dataclass(frozen=True)
class Weather:
    temp: int
    high: int
    low: int
    icon: str  # a key of board.ICONS


def icon_for(code: int, is_day: bool) -> str:
    """WMO weather code -> icon name."""
    if code <= 1:
        return "sun" if is_day else "moon"
    if code in (45, 48):
        return "fog"
    if code >= 95:
        return "storm"
    if 71 <= code <= 77 or code in (85, 86):
        return "snow"
    if code >= 51:
        return "rain"
    return "cloud"
