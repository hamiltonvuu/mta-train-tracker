// The real MTA realtime feeds, over HTTP.

import { FEEDS, type Feed } from "../transit.js";
import type { FeedGateway, FeedResult } from "../trips.js";
import { decode } from "./decode.js";

export const MTA_URL = "https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/nyct%2F";
const TIMEOUT_MS = 10_000;

export class MtaGateway implements FeedGateway {
  constructor(private readonly baseUrl: string = MTA_URL) {}

  /** In parallel. */
  fetch(): Promise<FeedResult[]> {
    return Promise.all(FEEDS.map((feed) => this.fetchOne(feed)));
  }

  private async fetchOne(feed: Feed): Promise<FeedResult> {
    const start = performance.now();
    let data = new Uint8Array();
    let error: string | undefined;
    try {
      // Node's fetch reuses connections and undoes gzip by itself.
      const response = await fetch(this.baseUrl + feed.path, {
        signal: AbortSignal.timeout(TIMEOUT_MS),
      });
      if (!response.ok) throw new Error(`status ${response.status}`);
      data = new Uint8Array(await response.arrayBuffer());
    } catch (e) {
      error = String(e);
    }
    const fetched = performance.now();
    let trips = null;
    if (error === undefined) {
      try {
        trips = decode(data);
      } catch (e) {
        error = `decode: ${e}`;
      }
    }
    const parseMs = performance.now() - fetched;
    return { feed, trips, bytes: data.length, fetchMs: fetched - start, parseMs, error };
  }
}
