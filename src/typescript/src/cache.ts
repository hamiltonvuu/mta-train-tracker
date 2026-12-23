// Every upcoming train, held in memory. Mirrors cache.py.

import { buildIndex, type Index, size } from "./arrivals.js";
import { newYorkIso } from "./time.js";
import type { FeedGateway, Trip } from "./trips.js";

/** How long to keep using a failing feed's last good answer. */
const MAX_FEED_AGE_MS = 300_000;

/** What the last refresh cost. Times are in milliseconds. The names match the JSON. */
export interface Stats {
  refreshed_at: string;
  download_ms: number; // wall time for all feeds together
  parse_ms: number; // decoding the feeds, summed
  index_ms: number; // regrouping trains by station and direction
  kilobytes: number;
  feeds_ok: number;
  feeds_total: number;
  stations: number;
  arrivals: number;
}

export interface Snapshot {
  index: Index;
  stats: Stats;
  nextAt: number; // performance.now() when the next refresh is due
}

/**
 * JavaScript runs one thing at a time, so no lock is needed: a refresh replaces
 * `current` in a single step and a search never sees a half-built index.
 */
export class TrainCache {
  current: Snapshot | null = null;
  private readonly lastGood = new Map<string, { at: number; trips: Trip[] }>();

  constructor(
    private readonly gateway: FeedGateway,
    readonly refreshSeconds = 30,
  ) {}

  async refresh(): Promise<void> {
    const start = performance.now();
    const results = await this.gateway.fetch();
    const downloaded = performance.now();

    for (const r of results) {
      if (r.trips) this.lastGood.set(r.feed.name, { at: downloaded, trips: r.trips });
      else console.warn(`feed ${r.feed.name} failed: ${r.error}`);
    }
    // In feed order, so trains with the same ETA always list the same way.
    const usable = results.flatMap(({ feed }) => {
      const good = this.lastGood.get(feed.name);
      return good && downloaded - good.at <= MAX_FEED_AGE_MS ? good.trips : [];
    });

    const indexing = performance.now();
    const index = buildIndex(usable);
    const indexMs = performance.now() - indexing;

    const now = Date.now();
    const stats: Stats = {
      refreshed_at: newYorkIso(Math.floor(now / 1000), `.${String(now % 1000).padStart(3, "0")}000`),
      download_ms: downloaded - start,
      parse_ms: results.reduce((sum, r) => sum + r.parseMs, 0),
      index_ms: indexMs,
      kilobytes: results.reduce((sum, r) => sum + r.bytes, 0) / 1024,
      feeds_ok: results.filter((r) => r.trips).length,
      feeds_total: results.length,
      ...size(index),
    };
    this.current = { index, stats, nextAt: start + this.refreshSeconds * 1000 };
    console.log(
      `refreshed: ${stats.arrivals} arrivals at ${stats.stations} stations from ` +
        `${stats.feeds_ok}/${stats.feeds_total} feeds (download ${stats.download_ms.toFixed(0)}ms, ` +
        `parse ${stats.parse_ms.toFixed(1)}ms, index ${indexMs.toFixed(1)}ms)`,
    );
  }

  async runForever(): Promise<never> {
    for (;;) {
      const next = performance.now() + this.refreshSeconds * 1000;
      try {
        await this.refresh();
      } catch (e) {
        console.error("refresh failed; keeping the last trains", e);
      }
      await new Promise((done) => setTimeout(done, Math.max(0, next - performance.now())));
    }
  }
}
