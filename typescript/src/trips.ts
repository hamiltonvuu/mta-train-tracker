// What the core knows about the outside feeds: plain trips, and the interface that supplies
// them. Nothing here (or in the rest of the core) knows about protobuf or the MTA's servers.

import type { Feed } from "./transit.js";

export interface Stop {
  stopId: string;
  eta: number; // Unix seconds; 0 if the feed gave no time
}

export interface Trip {
  route: string;
  stops: Stop[]; // in the order the train will make them
}

export interface FeedResult {
  feed: Feed;
  trips: Trip[] | null; // null if the feed failed
  bytes: number;
  fetchMs: number;
  parseMs: number;
  error?: string;
}

/**
 * Anything with this method is a gateway: the real MTA, recorded files, or a test fake.
 * TypeScript matches interfaces by shape, so a mock can be a plain object.
 */
export interface FeedGateway {
  /** One result per feed, in the order of FEEDS. Failures are reported, not thrown. */
  fetch(): Promise<FeedResult[]>;
}
