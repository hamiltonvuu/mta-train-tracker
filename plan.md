# MTA train tracker: upcoming trains by stop

**Goal:** pass a station, and optionally where you're headed and which lines, and get its upcoming trains sorted by ETA.

```python
upcoming(Station.QUEENSBORO_PLAZA)
upcoming(Station.QUEENSBORO_PLAZA, toward=Destination.NW_ASTORIA_DITMARS_BLVD, lines={Line.N, Line.W}, within_minutes=30)
# [Arrival(train="N", destination="Astoria-Ditmars Blvd", eta=datetime(2026, 12, 21, 23, 4, 30, tzinfo=New York)), ...]
```

## Decided
- Hard-code stations, lines and feed URLs as typed Python. Nothing reads a CSV at runtime.
- Don't hard-code which lines serve a stop: reroutes change that, so it always comes from the live feed.
- No `lines` given: fetch all 8 feeds in parallel. `lines` given: fetch only the feeds those lines belong to.
- Match on stop ID, so rerouted trains show up. Filter by line only when the caller passes `lines`.
- Use destinations, not N/S. `toward` takes a typed `Destination`, named by the lines that end there plus the terminal.
- `toward` means "these lines, going that way". It includes trains that end early, since you can still board them.
- The `destination` in each result is where that train really ends, read from its live stop list.
- Return a plain list, empty if there are no trains or the feed is down.
- No caching yet: this is playground work, so every call fetches fresh data.
- Reference stations through a static `Station` enum, so a typo is flagged in the editor, not at runtime.
- Generate the station code once from `src/data/stations.csv`, plus `stops.txt` for the 3 IDs it lacks. Rerun only if stations change.
- Build directly in `src/mta_train_tracker/`, with `scripts/watch.py` as the playground.

## 1. Static data
- [x] Write `scripts/generate_static.py`, which turns the CSV into `src/mta_train_tracker/stations.py`.
- [x] Commit the generated file with every member written out, so type checkers and autocomplete can see them.
- [x] One member per connected station (445), holding its name and stop IDs.
- [x] Unique names stay plain: `Station.QUEENSBORO_PLAZA`, covering `718` + `R09`.
- [x] The 136 stations sharing a name get a stop ID suffix: `Station.S86_ST_Q04`. Routes would read better but change over time.
- [x] Names starting with a digit get an `S` prefix, since Python identifiers can't start with one.
- [x] The generator fails on duplicate member names or stop IDs, so bad data never reaches the app.
- [x] Add a `Feed` enum of the 8 URLs, and a `Line` enum where each line names its feed: `Line.N` is in `Feed.NQRW`.
- [x] Lines by feed, as each live feed declares them: `1 2 3 4 5 6 7 S`, `A C E H`, `B D F M FS`, `G`, `J Z`, `N Q R W`, `L`, `SI`.
- [x] Give the shuttles clear names: `S` 42 St, `FS` Franklin Av, `H` Rockaway Park. The schedule calls 42 St `GS` but the feed header says `S`, so accept both.
- [x] Add a `Destination` enum, generated from the MTA schedule. Each member holds its lines, terminal, and the `N`/`S` the API uses.
- [x] Shared terminals are one member: `NW_ASTORIA_DITMARS_BLVD`, `DFNQ_CONEY_ISLAND_STILLWELL_AV`, `JZ_BROAD_ST`.
- [x] Numbered lines get a `T` (train) prefix: `T7_FLUSHING_MAIN_ST`, `T1_SOUTH_FERRY`.
- [x] Include only regular terminals. Leave out rare ones, such as 215 St on the 1 (6 trips in the whole schedule).
- [x] Keep `train` in results as a string, so a value we haven't hard-coded still shows up.
- [x] Add `pyright` as a dev dependency, configured in `pyproject.toml`.

## 2. Feed fetching
- [x] Fetch the needed feeds with a thread pool and a 10s timeout.
- [x] A failed feed counts as having no trains; trains from the other feeds are still returned.

## 3. Arrivals
- [x] One frozen `Arrival` dataclass: `train`, `destination`, `eta`.
- [x] `eta` is a timezone-aware `datetime` in New York time, to the second (`2026-12-21T23:04:30-05:00`). Clients do their own rounding.
- [x] Optional filters: `toward`, `lines`, `within_minutes`. Leaving one out means no filter.
- [x] A line filter includes its express variant: `Line.SIX` also matches `6X`, and the result says `train="6X"`.
- [x] Take `destination` from the train's last stop, so short turns and branches show where it really ends.
- [x] Use departure time when arrival is missing (trains starting at this station).
- [x] Drop past times, and trains ending at this station.
- [ ] Replace the `Trip` and `StopTime` classes and the old `STOPS` / `NYCTFeed` cells.

## 4. Check, then move to `src/`
- [x] Confirm `pyright` rejects a misspelled station, and that the enum covers all 496 stop IDs exactly once.
- [x] Test live: Queensboro Plaza (two stop IDs), one 86 St, a terminal.
- [x] Test that every line a live feed declares is in our `Line` enum under that feed, to catch MTA changes.
- [x] Test one feed failing, and all feeds failing (returns `[]`).
- [ ] Test `toward` with a shared terminal, a train that ends early (the 6 to Parkchester), and a branching line (the A).
- [x] Test that each `Destination` has the same `N`/`S` for all of its lines.
- [x] Put the code in `feeds.py` and `arrivals.py`, with offline tests.
- [x] Fix the generated `gtfs_realtime_pb2` import so it works without `sys.path`.

## 5. Watch script
- [x] `scripts/watch.py`: hard-coded `QUERIES`, refetched every 15 seconds.
- [x] Log each request's end-to-end time, split into fetch and filter, plus a running average and max.

## Still to check in the daytime
- [ ] Live results for Queens Plaza, `6X`/`7X`/`FX`, the 42 St shuttle, Lefferts A trains, and 6 trains ending at Parkchester.

## Open questions
- Should `toward` separate branches? Proposed: no. Toward Far Rockaway also returns Lefferts trains, and `destination` tells them apart.
- Combine connected stations by default? Proposed: yes, one member each. Times Sq would then include Port Authority.
- Are stop ID suffixes like `S86_ST_Q04` readable enough? Each member would have a comment with its borough and routes.
- Will anyone type a station name at runtime? If so, add a search that returns matching `Station` members.
- Show scheduled trains that haven't left their first stop? Proposed: yes.
- What uses this in the end: a command, a web page or a display? And does the Go code (`main.go`) stay?
