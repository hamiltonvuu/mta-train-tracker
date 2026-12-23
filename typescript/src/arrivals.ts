// Turns trips, which are organised by train, into arrivals by station. Mirrors arrivals.py.

import {
  type Borough,
  type Direction,
  DIRECTIONS,
  LINES,
  STATION_BY_STOP,
  STOP_BOROUGHS,
  STOP_NAMES,
} from "./transit.js";
import type { Stop, Trip } from "./trips.js";

export interface Arrival {
  train: string;
  destination: string; // the train's last stop
  eta: number; // Unix seconds
  toward: Borough | null;
}

/** Each station's trains in each direction, soonest first. The key is "STATION N". */
export type Index = Map<string, Arrival[]>;

/** One search. An absent filter means everything. */
export interface Query {
  station: string; // a main station name
  direction?: Direction;
  toward?: Borough;
  lines?: string[];
  withinMinutes?: number;
}

/** A platform's stop ID, such as "R09N", without its last letter is its station's. */
const parent = (stopId: string): string => stopId.slice(0, -1);

/** For each stop, the next borough after it that differs from its own, or else its own. */
function towards(stops: Stop[]): (Borough | null)[] {
  const result: (Borough | null)[] = new Array(stops.length).fill(null);
  let toward: Borough | null = null;
  let after: Borough | null = null;
  for (let i = stops.length - 1; i >= 0; i--) {
    const here: Borough | null = STOP_BOROUGHS.get(parent(stops[i]!.stopId)) ?? after;
    if (here !== after) toward = after ?? here;
    result[i] = toward;
    after = here;
  }
  return result;
}

/** Regroup trains, each with its stops, into stations, each with its trains. */
export function buildIndex(trips: Iterable<Trip>): Index {
  const index: Index = new Map();
  for (const trip of trips) {
    const last = trip.stops.at(-1);
    if (!last) continue;
    const destination = STOP_NAMES.get(parent(last.stopId)) ?? last.stopId;
    // Nobody can board where a train ends, so its last station never lists it.
    const seen = new Set([STATION_BY_STOP.get(parent(last.stopId))]);
    const toward = towards(trip.stops);
    trip.stops.forEach(({ stopId, eta }, i) => {
      const station = STATION_BY_STOP.get(parent(stopId));
      const direction = stopId.slice(-1);
      if (station === undefined || seen.has(station) || !eta) return;
      if (direction !== "N" && direction !== "S") return;
      seen.add(station);
      const key = `${station} ${direction}`;
      let entries = index.get(key);
      if (!entries) index.set(key, (entries = []));
      entries.push({ train: trip.route, destination, eta, toward: toward[i] ?? null });
    });
  }
  for (const entries of index.values()) entries.sort(byEta); // stable
  return index;
}

const byEta = (a: Arrival, b: Arrival): number => a.eta - b.eta;

/** The first position where `test` is true, by binary search of sorted entries. */
function firstWhere(entries: Arrival[], test: (eta: number) => boolean): number {
  let low = 0;
  let high = entries.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (test(entries[middle]!.eta)) high = middle;
    else low = middle + 1;
  }
  return low;
}

/** The trains still to come at a station, soonest first. `now` is Unix seconds. */
export function search(index: Index, query: Query, now: number): Arrival[] {
  const routes = query.lines && new Set(query.lines.flatMap((line) => LINES.get(line) ?? []));
  const found: Arrival[] = [];
  for (const direction of DIRECTIONS) {
    if (query.direction && query.direction !== direction) continue;
    const entries = index.get(`${query.station} ${direction}`) ?? [];
    const first = firstWhere(entries, (eta) => eta >= now);
    const minutes = query.withinMinutes;
    const end =
      minutes === undefined
        ? entries.length
        : firstWhere(entries, (eta) => eta > now + minutes * 60);
    for (const entry of entries.slice(first, Math.max(first, end))) {
      if (routes && !routes.has(entry.train)) continue;
      if (query.toward && entry.toward !== query.toward) continue;
      found.push(entry);
    }
  }
  return found.sort(byEta); // merges the two directions
}

/** How many stations and arrivals an index holds. */
export function size(index: Index): { stations: number; arrivals: number } {
  const stations = new Set([...index.keys()].map((key) => key.split(" ")[0]));
  const arrivals = [...index.values()].reduce((sum, entries) => sum + entries.length, 0);
  return { stations: stations.size, arrivals };
}
