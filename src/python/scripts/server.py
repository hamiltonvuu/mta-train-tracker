"""Fetch every MTA feed each 30 seconds and serve arrivals from memory to sign.py.

    uv run python scripts/server.py
    curl localhost:8900/search-arrivals -d '{"station": "QUEENS_PLAZA", "within_minutes": 10}'
"""

import argparse
import logging

import uvicorn

from mta_train_tracker.cache import REFRESH_SECONDS, TrainCache
from mta_train_tracker.gateways.fixtures import FixtureGateway
from mta_train_tracker.gateways.mta import MTA_URL, MtaGateway
from mta_train_tracker.server import PORT, make_app


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--host", default="127.0.0.1", help="0.0.0.0 lets other devices on your network connect")
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--feeds", default=MTA_URL, help="base URL to fetch feeds from")
    p.add_argument("--fixtures", help="folder of recorded feeds to use instead of any URL")
    p.add_argument("--fixture-start", type=int, help="Unix time to replay the recording from (default: now)")
    p.add_argument("--refresh", type=float, default=REFRESH_SECONDS, help="seconds between refreshes")
    args = p.parse_args()
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)

    gateway = FixtureGateway(args.fixtures, args.fixture_start) if args.fixtures else MtaGateway(args.feeds)
    cache = TrainCache(gateway, args.refresh)
    cache.start()
    logging.getLogger("server").info("serving on http://%s:%d", args.host, args.port)
    # Keep idle connections for longer than the sign's 30s between queries.
    uvicorn.run(make_app(cache), host=args.host, port=args.port, log_level="warning", timeout_keep_alive=65)


if __name__ == "__main__":
    main()
