import assert from "node:assert/strict";
import { test } from "node:test";

import { newYorkIso } from "../src/time.js";

test("New York offset changes with daylight saving", () => {
  const at = (iso: string): string => newYorkIso(Date.parse(iso) / 1000);
  assert.equal(at("2026-12-23T14:59:16Z"), "2026-12-23T09:59:16-05:00");
  assert.equal(at("2026-07-04T03:30:00Z"), "2026-07-03T23:30:00-04:00");
  // Clocks went forward on 8 March 2026 at 2am.
  assert.equal(at("2026-03-08T06:59:59Z"), "2026-03-08T01:59:59-05:00");
  assert.equal(at("2026-03-08T07:00:00Z"), "2026-03-08T03:00:00-04:00");
});
