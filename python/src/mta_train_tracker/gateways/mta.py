"""The real MTA realtime feeds, over HTTP."""

import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor

import requests
from google.protobuf.message import DecodeError
from requests.adapters import HTTPAdapter

from mta_train_tracker.gateways.gtfs import decode
from mta_train_tracker.lines import Feed
from mta_train_tracker.trips import FeedResult

MTA_URL = "https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/nyct%2F"
TIMEOUT_S = 10


class MtaGateway:
    def __init__(self, base_url: str = MTA_URL) -> None:
        self.base_url = base_url
        # Reuses connections. All feeds share one host, so one per concurrent fetch.
        self._session = requests.Session()
        self._session.mount("https://", HTTPAdapter(pool_maxsize=2 * len(Feed)))

    def download(self, feed: Feed) -> bytes:
        """The feed's raw protobuf. Raises requests.RequestException."""
        response = self._session.get(self.base_url + feed.value, timeout=TIMEOUT_S)
        response.raise_for_status()
        return response.content

    def _download(self, feed: Feed) -> tuple[bytes, float, str | None]:
        start = time.perf_counter()
        try:
            data, error = self.download(feed), None
        except requests.RequestException as e:
            data, error = b"", str(e)
        return data, (time.perf_counter() - start) * 1000, error

    def fetch(self, feeds: Iterable[Feed]) -> list[FeedResult]:
        """Downloads in parallel, then decodes one at a time: Python threads can't decode
        at once, and timing them as if they could would count their waiting."""
        feeds = list(feeds)
        if not feeds:
            return []
        with ThreadPoolExecutor(max_workers=len(feeds)) as pool:
            downloads = list(pool.map(self._download, feeds))
        results = []
        for feed, (data, fetch_ms, error) in zip(feeds, downloads):
            start = time.perf_counter()
            trips = None
            if error is None:
                try:
                    trips = decode(data)
                except DecodeError as e:
                    error = f"DecodeError: {e}"
            parse_ms = (time.perf_counter() - start) * 1000
            results.append(FeedResult(feed, trips, len(data), fetch_ms, parse_ms, error))
        return results
