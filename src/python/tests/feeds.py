"""Build GTFS-realtime messages by hand."""

import time

from mta_train_tracker.gateways.gtfs import decode
from mta_train_tracker.gateways.gtfs_realtime_pb2 import FeedMessage

Stop = tuple[str, int | None] | tuple[str, int | None, int | None]


def trip(route: str, *stops: Stop) -> tuple[str, tuple[Stop, ...]]:
    """Stops are (stop_id, arrival offset[, departure offset]), in seconds from now."""
    return route, stops


def message(*trips: tuple[str, tuple[Stop, ...]]) -> FeedMessage:
    now = int(time.time())
    msg = FeedMessage()
    msg.header.gtfs_realtime_version = "2.0"
    for i, (route, stops) in enumerate(trips):
        update = msg.entity.add(id=str(i)).trip_update
        update.trip.route_id = route
        for stop_id, arrival, *departure in stops:
            stu = update.stop_time_update.add(stop_id=stop_id)
            if arrival is not None:
                stu.arrival.time = now + arrival
            if departure and departure[0] is not None:
                stu.departure.time = now + departure[0]
    return msg


def trips(message: FeedMessage | None) -> list:
    return [] if message is None else decode(message.SerializeToString())
