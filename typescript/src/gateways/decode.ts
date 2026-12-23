// Translates the GTFS-realtime protobuf format into the core's trips.

import { fromBinary } from "@bufbuild/protobuf";

import type { Trip } from "../trips.js";
import { FeedMessageSchema } from "./gtfsrt/gtfs-realtime_pb.js";

/** Throws on bad data. `rebase` shifts the times so the feed's own timestamp becomes `rebase`. */
export function decode(data: Uint8Array, rebase?: number): Trip[] {
  const message = fromBinary(FeedMessageSchema, data);
  // Protobuf's 64-bit integers arrive as bigint; Unix seconds fit easily in a number.
  const offset = rebase === undefined ? 0 : rebase - Number(message.header?.timestamp ?? 0n);
  const trips: Trip[] = [];
  for (const entity of message.entity) {
    const update = entity.tripUpdate;
    if (!update || update.stopTimeUpdate.length === 0) continue;
    const stops = update.stopTimeUpdate.map((s) => {
      const eta = Number(s.arrival?.time || s.departure?.time || 0n);
      return { stopId: s.stopId, eta: eta === 0 ? 0 : eta + offset };
    });
    trips.push({ route: update.trip?.routeId ?? "", stops });
  }
  return trips;
}
