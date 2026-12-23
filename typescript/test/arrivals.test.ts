import assert from "node:assert/strict";
import { test } from "node:test";

import { buildIndex, type Query, search } from "../src/arrivals.js";
import type { Trip } from "../src/trips.js";

const NOW = 2_000_000_000;

/** Each stop is [stop ID, seconds from now]. */
const trip = (route: string, ...stops: [string, number][]): Trip => ({
  route,
  stops: stops.map(([stopId, after]) => ({ stopId, eta: NOW + after })),
});

test("search filters", () => {
  const index = buildIndex([
    trip("N", ["R09S", 600], ["R16S", 1200], ["D43S", 3000]),
    trip("W", ["R09S", 300], ["R27S", 1500]),
    trip("N", ["R09N", 60], ["R01N", 900]),
    trip("W", ["R09S", -30], ["R27S", 1000]), // already gone
    trip("N", ["R16N", 60], ["R09N", 500]), // ends here
    trip("7X", ["718S", 400], ["726S", 1300]),
  ]);
  const trains = (query: Omit<Query, "station">): string[] =>
    search(index, { station: "QUEENSBORO_PLAZA", ...query }, NOW).map((a) => a.train);

  assert.deepEqual(trains({}), ["N", "W", "7X", "N"]);
  assert.deepEqual(trains({ direction: "N" }), ["N"]);
  assert.deepEqual(trains({ toward: "Manhattan" }), ["W", "7X", "N"]);
  assert.deepEqual(trains({ lines: ["SEVEN"] }), ["7X"]);
  assert.deepEqual(trains({ lines: [] }), []);
  assert.deepEqual(trains({ withinMinutes: 6 }), ["N", "W"]);
});
