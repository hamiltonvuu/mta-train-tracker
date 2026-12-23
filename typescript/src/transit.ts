// The fixed facts about the subway: lines, boroughs and stations. Mirrors lines.py and stations.py.

import { readFileSync } from "node:fs";

/** The MTA's own label, not a compass direction. */
export type Direction = "N" | "S";
export const DIRECTIONS: readonly Direction[] = ["N", "S"];

export type Borough = "Manhattan" | "Brooklyn" | "Queens" | "Bronx" | "Staten Island";

// Maps, not plain objects, so a search for "constructor" or "toString" finds nothing.

/** The names a search uses. */
export const BOROUGH_NAMES = new Map<string, Borough>([
  ["MANHATTAN", "Manhattan"],
  ["BROOKLYN", "Brooklyn"],
  ["QUEENS", "Queens"],
  ["BRONX", "Bronx"],
  ["STATEN_ISLAND", "Staten Island"],
]);

export interface Feed {
  name: string;
  path: string; // appended to the base URL
}

export const FEEDS: readonly Feed[] = [
  { name: "NUMBERED", path: "gtfs" },
  { name: "ACE", path: "gtfs-ace" },
  { name: "BDFM", path: "gtfs-bdfm" },
  { name: "G", path: "gtfs-g" },
  { name: "JZ", path: "gtfs-jz" },
  { name: "NQRW", path: "gtfs-nqrw" },
  { name: "L", path: "gtfs-l" },
  { name: "SI", path: "gtfs-si" },
];

/** Every route ID the feeds use for each line, express variants included. */
export const LINES = new Map<string, readonly string[]>([
  ["ONE", ["1"]], ["TWO", ["2"]], ["THREE", ["3"]], ["FOUR", ["4"]],
  ["FIVE", ["5", "5X"]], ["SIX", ["6", "6X"]], ["SEVEN", ["7", "7X"]],
  ["SHUTTLE_42_ST", ["GS", "S"]],
  ["A", ["A"]], ["C", ["C"]], ["E", ["E"]],
  ["SHUTTLE_ROCKAWAY", ["H"]],
  ["B", ["B"]], ["D", ["D"]], ["F", ["F", "FX"]], ["M", ["M"]],
  ["SHUTTLE_FRANKLIN", ["FS"]],
  ["G", ["G"]], ["J", ["J"]], ["Z", ["Z"]],
  ["N", ["N"]], ["Q", ["Q"]], ["R", ["R"]], ["W", ["W"]],
  ["L", ["L"]],
  ["STATEN_ISLAND", ["SI"]],
]);

// Written by python/scripts/generate_static.py. The path is relative to dist/src/.
const file = JSON.parse(
  readFileSync(new URL("../../src/stations.json", import.meta.url), "utf8"),
) as {
  stations: Record<string, string[]>;
  aliases: Record<string, string>;
  stop_names: Record<string, string>;
  stop_boroughs: Record<string, Borough>;
};

/** Every accepted name -> the station's main name. */
export const STATION_NAMES = new Map<string, string>(Object.entries(file.aliases));
/** Parent stop ID -> the station's main name. */
export const STATION_BY_STOP = new Map<string, string>();
for (const [name, stopIds] of Object.entries(file.stations)) {
  STATION_NAMES.set(name, name);
  for (const id of stopIds) STATION_BY_STOP.set(id, name);
}
export const STOP_NAMES = new Map(Object.entries(file.stop_names));
export const STOP_BOROUGHS = new Map(Object.entries(file.stop_boroughs));
