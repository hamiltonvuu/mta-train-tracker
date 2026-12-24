"""The /board-configs API of the Rust server, against a real Postgres. One happy path, in order.

    docker run -d --rm --name board-test-db -p 127.0.0.1:55432:5432 -e POSTGRES_PASSWORD=dev postgres:18
    TEST_DATABASE_URL=postgres://postgres:dev@127.0.0.1:55432/postgres \
        uv run --project src/python pytest tests/board_configs

Skipped unless TEST_DATABASE_URL is set. It refuses any database that isn't on this machine.
"""

import os
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlparse

import pytest
import requests

ROOT = Path(__file__).resolve().parents[2]
DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
TOKEN = "test-token"

pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not set")

SEARCH = {"slots": [
    {"station": "QUEENSBORO_PLAZA", "toward": "MANHATTAN", "lines": ["N", "W"]},
    {"station": "QUEENS_PLAZA", "within_minutes": 45},
]}


@pytest.fixture(scope="module")
def url() -> Iterator[str]:
    assert urlparse(DATABASE_URL).hostname in ("localhost", "127.0.0.1"), "use a local test database"
    cargo = shutil.which("cargo") or str(Path.home() / ".cargo/bin/cargo")
    subprocess.run([cargo, "build", "--release", "--quiet"], cwd=ROOT / "src/rust", check=True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen(
        [str(ROOT / "src/rust/target/release/mta-server"), "--port", str(port),
         "--fixtures", str(ROOT / "tests/fixtures")],
        env={**os.environ, "DATABASE_URL": DATABASE_URL, "API_TOKEN": TOKEN},
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 20
        while True:
            assert server.poll() is None and time.monotonic() < deadline, "the server didn't start"
            try:
                requests.get(base + "/status", timeout=1)
                break
            except requests.ConnectionError:
                time.sleep(0.1)
        yield base + "/board-configs"
    finally:
        server.terminate()
        server.wait(timeout=10)


def test_create_read_update_delete(url: str) -> None:
    api = requests.Session()
    api.headers["Authorization"] = f"Bearer {TOKEN}"

    response = api.post(url, json={"name": "Home", "search_query": SEARCH})
    assert response.status_code == 201, response.text
    board = response.json()
    assert board["version"] == 1
    one = f"{url}/{board['key']}"

    assert api.get(one).json() == board
    assert board in api.get(url).json()["board_configs"]

    response = api.put(one, json={"name": "Desk", "search_query": SEARCH, "version": 1})
    assert (response.status_code, response.json()["version"]) == (200, 2), response.text

    response = api.patch(one, json={"name": "Office", "version": 2})
    assert (response.status_code, response.json()["version"]) == (200, 3), response.text
    assert api.get(one).json()["name"] == "Office"

    assert api.delete(one).status_code == 204
    assert api.get(one).status_code == 404
