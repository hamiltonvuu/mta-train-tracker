"""Run the app on a real port, for tests that go over HTTP."""

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

import uvicorn

from mta_train_tracker.cache import TrainCache
from mta_train_tracker.server import make_app


@contextmanager
def serving(cache: TrainCache) -> Iterator[str]:
    """Yields the server's URL."""
    server = uvicorn.Server(uvicorn.Config(make_app(cache), port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join()
