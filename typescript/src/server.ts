// The HTTP API over the train cache. Mirrors server.py.

import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";

import { type Arrival, type Query, search } from "./arrivals.js";
import type { TrainCache } from "./cache.js";
import { newYorkIso } from "./time.js";
import { BOROUGH_NAMES, LINES, STATION_NAMES } from "./transit.js";

const MAX_BODY = 10_000; // bytes; a real search is under 200
const FIELDS = new Set(["station", "direction", "toward", "lines", "within_minutes"]);
const NOT_READY = "still loading the first set of feeds";

/** Reads and checks a request body. Throws with a message saying what is wrong. */
function parseSearch(body: string): Query {
  const value: unknown = JSON.parse(body);
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    throw new Error("the body must be a JSON object");
  }
  // A misspelled filter would otherwise be ignored and return too many trains.
  const unknown = Object.keys(value).filter((key) => !FIELDS.has(key));
  if (unknown.length > 0) throw new Error(`unknown fields: ${unknown.join(", ")}`);
  const { station, direction, toward, lines, within_minutes } = value as Record<string, unknown>;

  const name = typeof station === "string" ? STATION_NAMES.get(station) : undefined;
  if (name === undefined) throw new Error("missing or unknown station");
  const query: Query = { station: name };

  // null means the same as leaving the filter out.
  if (direction != null) {
    if (direction !== "N" && direction !== "S") throw new Error("unknown direction");
    query.direction = direction;
  }
  if (toward != null) {
    const borough = typeof toward === "string" ? BOROUGH_NAMES.get(toward) : undefined;
    if (!borough) throw new Error("unknown borough");
    query.toward = borough;
  }
  if (lines != null) {
    if (!Array.isArray(lines) || !lines.every((l) => typeof l === "string" && LINES.has(l))) {
      throw new Error("lines must be a list of known lines");
    }
    query.lines = lines as string[];
  }
  if (within_minutes != null) {
    // JSON.parse turns 1e999 into Infinity.
    if (typeof within_minutes !== "number" || !Number.isFinite(within_minutes)) {
      throw new Error("within_minutes must be a number");
    }
    query.withinMinutes = within_minutes;
  }
  return query;
}

const serialize = (found: Arrival[]): string =>
  JSON.stringify({
    arrivals: found.map((a) => ({
      train: a.train,
      toward: a.toward,
      destination: a.destination,
      eta: newYorkIso(a.eta),
    })),
  });

function send(res: ServerResponse, status: number, data: string, timing?: string): void {
  res.writeHead(status, {
    "Content-Type": "application/json",
    "Content-Length": Buffer.byteLength(data),
    ...(timing && { "Server-Timing": timing }),
  });
  res.end(data);
}

const fail = (res: ServerResponse, status: number, message: string): void =>
  send(res, status, JSON.stringify({ error: message }));

/** The whole body, or null if it is too big. The rest is still read, so the reply arrives. */
async function readBody(req: IncomingMessage): Promise<string | null> {
  const chunks: Buffer[] = [];
  let length = 0;
  for await (const chunk of req as AsyncIterable<Buffer>) {
    length += chunk.length;
    if (length <= MAX_BODY) chunks.push(chunk);
  }
  return length > MAX_BODY ? null : Buffer.concat(chunks).toString("utf8");
}

async function handle(cache: TrainCache, req: IncomingMessage, res: ServerResponse): Promise<void> {
  const path = (req.url ?? "").split("?")[0];
  const body = await readBody(req);
  if (body === null) return fail(res, 400, `send a JSON body of at most ${MAX_BODY} bytes`);

  if (path === "/search-arrivals" && req.method !== "POST") {
    return fail(res, 405, "use POST with a JSON body");
  }
  const searching = path === "/search-arrivals";
  if (!searching && !(path === "/status" && req.method === "GET")) {
    return fail(res, 404, "try POST /search-arrivals or GET /status");
  }
  const snapshot = cache.current;
  if (!snapshot) return fail(res, 503, NOT_READY);

  if (!searching) {
    const status = {
      ...snapshot.stats,
      next_refresh_in: Math.max(0, snapshot.nextAt - performance.now()) / 1000,
      refresh_seconds: cache.refreshSeconds,
    };
    return send(res, 200, JSON.stringify(status));
  }

  const start = performance.now();
  let query: Query;
  try {
    query = parseSearch(body);
  } catch (e) {
    return fail(res, 400, (e as Error).message);
  }
  const found = search(snapshot.index, query, Date.now() / 1000);
  const lookedUp = performance.now();
  const data = serialize(found);
  const timing =
    `lookup;dur=${(lookedUp - start).toFixed(4)}, ` +
    `serialize;dur=${(performance.now() - lookedUp).toFixed(4)}`;
  send(res, 200, data, timing);
}

export function makeServer(cache: TrainCache): Server {
  const server = createServer((req, res) => {
    handle(cache, req, res).catch((e) => {
      console.error(e);
      res.destroy();
    });
  });
  // Node drops idle connections after 5s; the sign asks every 30s.
  server.keepAliveTimeout = 65_000;
  return server;
}
