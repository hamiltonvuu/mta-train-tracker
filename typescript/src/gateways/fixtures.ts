// Recorded feeds read from files, in place of the MTA. See fixtures/ at the repo root.

import { readFile } from "node:fs/promises";
import { join } from "node:path";

import { FEEDS } from "../transit.js";
import type { FeedGateway, FeedResult } from "../trips.js";
import { decode } from "./decode.js";

export class FixtureGateway implements FeedGateway {
  /** The recording is replayed as if it was taken at `start` (Unix seconds, default now). */
  constructor(
    private readonly folder: string,
    private readonly start: number = Math.floor(Date.now() / 1000),
  ) {}

  fetch(): Promise<FeedResult[]> {
    return Promise.all(
      FEEDS.map(async (feed): Promise<FeedResult> => {
        const began = performance.now();
        try {
          const data = await readFile(join(this.folder, `${feed.path}.pb`));
          const read = performance.now();
          const trips = decode(data, this.start);
          const parseMs = performance.now() - read;
          return { feed, trips, bytes: data.length, fetchMs: read - began, parseMs };
        } catch (e) {
          const fetchMs = performance.now() - began;
          return { feed, trips: null, bytes: 0, fetchMs, parseMs: 0, error: String(e) };
        }
      }),
    );
  }
}
