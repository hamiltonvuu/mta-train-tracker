// The HTTP API: POST /search-arrivals, plus GET /status for the sign's debug page.
// Mirrors server.py.

import express, { type ErrorRequestHandler, type Response } from "express";
import { z } from "zod";

import { type Query, search } from "./arrivals.js";
import type { Stats, TrainCache } from "./cache.js";
import { newYorkIso } from "./time.js";
import { type Borough, BOROUGH_NAMES, LINES, STATION_NAMES } from "./transit.js";

const MAX_BODY = 10_000; // bytes; a real search is under 200
const NOT_READY = "still loading the first set of feeds";

/** A name that must be a key of `names`; parsing gives back what it stands for. */
const nameIn = <T>(names: Map<string, T>, what: string) =>
  z.string().transform((name, context): T => {
    const value = names.get(name);
    if (value !== undefined) return value;
    context.addIssue({ code: "custom", message: `unknown ${what}: ${name}` });
    return z.NEVER;
  });

// The body of POST /search-arrivals. "nullish" means it may be left out or be null.
// Strict, because a misspelled filter would otherwise be ignored and return too many trains.
// Parsing it produces a Query, so the compiler checks the two still match.
const SearchBody = z
  .strictObject({
    station: nameIn<string>(STATION_NAMES, "station"),
    direction: z.enum(["N", "S"]).nullish(),
    toward: nameIn<Borough>(BOROUGH_NAMES, "borough").nullish(),
    lines: z.array(z.string().refine((line) => LINES.has(line), "unknown line")).nullish(),
    within_minutes: z.number().nullish(), // Zod rejects infinity
  })
  .transform((body): Query => ({
    station: body.station,
    direction: body.direction ?? undefined,
    toward: body.toward ?? undefined,
    lines: body.lines ?? undefined,
    withinMinutes: body.within_minutes ?? undefined,
  }));

// The replies, as they appear in JSON.
interface ArrivalsReply {
  arrivals: { train: string; toward: Borough | null; destination: string; eta: string }[];
}
type StatusReply = Stats & { next_refresh_in: number; refresh_seconds: number };
type Reply = ArrivalsReply | StatusReply | { error: string };

// Written with end(), because Express's json() would add "; charset=utf-8" to the type.
const reply = (res: Response, status: number, body: Reply): void => {
  res.status(status).setHeader("Content-Type", "application/json");
  res.end(JSON.stringify(body));
};

const fail = (res: Response, status: number, error: string): void => reply(res, status, { error });

export function makeApp(cache: TrainCache): express.Express {
  const app = express();
  app.enable("case sensitive routing");
  app.enable("strict routing");

  // Take the body as text, so that parsing it is part of the timed lookup.
  const textBody = express.text({ type: () => true, limit: MAX_BODY });

  app.post("/search-arrivals", textBody, (req, res) => {
    const snapshot = cache.current;
    if (!snapshot) return fail(res, 503, NOT_READY);

    const start = performance.now();
    let json: unknown;
    try {
      json = JSON.parse(typeof req.body === "string" ? req.body : "");
    } catch {
      return fail(res, 400, "the body must be JSON");
    }
    const query = SearchBody.safeParse(json);
    if (!query.success) return fail(res, 400, z.prettifyError(query.error));
    const found = search(snapshot.index, query.data, Date.now() / 1000);
    const lookedUp = performance.now();

    const data = JSON.stringify({
      arrivals: found.map((a) => ({
        train: a.train,
        toward: a.toward,
        destination: a.destination,
        eta: newYorkIso(a.eta),
      })),
    } satisfies ArrivalsReply);
    res.setHeader("Content-Type", "application/json");
    res.setHeader(
      "Server-Timing",
      `lookup;dur=${(lookedUp - start).toFixed(4)}, ` +
        `serialize;dur=${(performance.now() - lookedUp).toFixed(4)}`,
    );
    res.end(data);
  });

  app.get("/status", (_req, res) => {
    const snapshot = cache.current;
    if (!snapshot) return fail(res, 503, NOT_READY);
    reply(res, 200, {
      ...snapshot.stats,
      next_refresh_in: Math.max(0, snapshot.nextAt - performance.now()) / 1000,
      refresh_seconds: cache.refreshSeconds,
    });
  });

  app.all("/search-arrivals", (_req, res) => fail(res, 405, "use POST with a JSON body"));
  app.use((_req, res) => fail(res, 404, "try POST /search-arrivals or GET /status"));

  // Reached when reading a body fails, for instance because it is too big.
  const onError: ErrorRequestHandler = (error, _req, res, _next) => {
    if (!error.status) console.error(error);
    fail(res, error.status ? 400 : 500, `could not read the body: ${error.message}`);
  };
  app.use(onError);

  return app;
}
