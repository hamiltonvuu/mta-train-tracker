import pytest
import requests

from feeds import message
from mta_train_tracker.gateways.mta import MTA_URL, MtaGateway
from mta_train_tracker.lines import Feed


def response(status: int, content: bytes) -> requests.Response:
    r = requests.Response()
    r.status_code = status
    r._content = content
    return r


def test_fetch_feeds_reports_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    good = message().SerializeToString()

    def get(url: str, timeout: float) -> requests.Response:
        if url == MTA_URL + Feed.ACE.value:
            raise requests.ConnectionError("no network")
        if url == MTA_URL + Feed.G.value:
            return response(500, b"")
        if url == MTA_URL + Feed.L.value:
            return response(200, b"\xff\xff\xff garbage")
        return response(200, good)

    monkeypatch.setattr(requests.Session, "get", lambda self, url, timeout: get(url, timeout))
    results = {r.feed: r for r in MtaGateway().fetch([Feed.ACE, Feed.G, Feed.L, Feed.SI])}
    for feed, text in [(Feed.ACE, "no network"), (Feed.G, "500"), (Feed.L, "DecodeError")]:
        assert results[feed].trips is None
        assert text in (results[feed].error or "")
    assert results[Feed.SI].trips is not None
    assert results[Feed.SI].error is None
    assert results[Feed.SI].bytes == len(good)
