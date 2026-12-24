"""Current New York City weather from Open-Meteo (free, no key)."""

import logging
import time

import requests

from mta_train_tracker.weather import Weather, icon_for

# ZIP 11101, Long Island City
_URL = "https://api.open-meteo.com/v1/forecast"
_PARAMS = {
    "latitude": "40.7446",
    "longitude": "-73.9345",
    "current": "temperature_2m,weather_code,is_day",
    "daily": "temperature_2m_max,temperature_2m_min",
    "temperature_unit": "fahrenheit",
    "timezone": "America/New_York",
    "forecast_days": "1",
}


log = logging.getLogger(__name__)


def fetch_weather() -> Weather:
    """Raises requests.RequestException if the service can't be reached."""
    start = time.perf_counter()
    try:
        response = requests.get(_URL, params=_PARAMS, timeout=10)
        response.raise_for_status()
    except requests.RequestException as e:
        log.warning("GET %s failed after %.0fms: %s", _URL, (time.perf_counter() - start) * 1000, e)
        raise
    log.info(
        "GET %s -> %d, %d bytes in %.0fms",
        _URL, response.status_code, len(response.content), (time.perf_counter() - start) * 1000,
    )
    data = response.json()
    now, today = data["current"], data["daily"]
    return Weather(
        temp=round(now["temperature_2m"]),
        high=round(today["temperature_2m_max"][0]),
        low=round(today["temperature_2m_min"][0]),
        icon=icon_for(now["weather_code"], bool(now["is_day"])),
    )
