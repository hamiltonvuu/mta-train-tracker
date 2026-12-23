import assert from "node:assert/strict";
import { test } from "node:test";

import { TrainCache } from "../src/cache.js";
import { FEEDS } from "../src/transit.js";
import type { FeedGateway, FeedResult } from "../src/trips.js";

test("a failing feed keeps its last trains", async () => {
  const good: FeedResult = {
    feed: FEEDS[0]!,
    trips: [{ route: "7", stops: [
      { stopId: "718N", eta: 2_000_000_000 },
      { stopId: "701N", eta: 2_000_000_900 },
    ] }],
    bytes: 0,
    fetchMs: 0,
    parseMs: 0,
  };
  let result = good;
  // A mock is just an object with the right shape.
  const gateway: FeedGateway = { fetch: async () => [result] };
  const cache = new TrainCache(gateway);

  await cache.refresh();
  result = { ...good, trips: null, error: "boom" };
  await cache.refresh();

  assert.equal(cache.current!.stats.feeds_ok, 0);
  assert.equal(cache.current!.stats.arrivals, 1);
});
