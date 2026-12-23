"""Translate the GTFS-realtime protobuf format into the core's trips."""

from mta_train_tracker.gateways.gtfs_realtime_pb2 import FeedMessage
from mta_train_tracker.trips import Stop, Trip


def decode(data: bytes, shift: int | None = None) -> list[Trip]:
    """Raises DecodeError. `shift` rebases the times so the feed's own timestamp becomes `shift`."""
    message = FeedMessage.FromString(data)
    offset = 0 if shift is None else shift - message.header.timestamp
    trips = []
    for entity in message.entity:
        if not entity.HasField("trip_update"):
            continue
        update = entity.trip_update
        stops = []
        for s in update.stop_time_update:
            eta = s.arrival.time or s.departure.time
            stops.append(Stop(s.stop_id, eta + offset if eta else 0))
        if stops:
            trips.append(Trip(update.trip.route_id, stops))
    return trips
