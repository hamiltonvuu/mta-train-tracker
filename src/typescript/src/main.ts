// Fetch every MTA feed each 30 seconds and serve arrivals from memory.
//
//   npm start
//   curl localhost:8903/search-arrivals -d '{"station": "QUEENS_PLAZA", "within_minutes": 10}'

import { parseArgs } from "node:util";

import { TrainCache } from "./cache.js";
import { FixtureGateway } from "./gateways/fixtures.js";
import { MtaGateway, MTA_URL } from "./gateways/mta.js";
import { makeServer } from "./server.js";

const { values } = parseArgs({
  options: {
    host: { type: "string", default: "127.0.0.1" },
    port: { type: "string", default: "8903" },
    feeds: { type: "string", default: MTA_URL },
    fixtures: { type: "string" }, // folder of recorded feeds to use instead of any URL
    "fixture-start": { type: "string" },
    refresh: { type: "string", default: "30" },
  },
});

const start = values["fixture-start"];
const gateway = values.fixtures
  ? new FixtureGateway(values.fixtures, start ? Number(start) : undefined)
  : new MtaGateway(values.feeds);
const cache = new TrainCache(gateway, Number(values.refresh));

makeServer(cache).listen(Number(values.port), values.host, () => {
  console.log(`serving on http://${values.host}:${values.port}`);
  void cache.runForever();
});
