# mta-train-tracker
Tracking MTA train times


## Layout

The train server is written four times with the same API, to compare them.

| Folder | What | Port |
|---|---|---|
| `src/python/` | server and the LED sign ([how to run](src/python/README.md)) | 8900 |
| `src/go/` | the server in Go | 8901 |
| `src/rust/` | the server in Rust | 8902 |
| `src/typescript/` | the server in TypeScript (Node) | 8903 |
| `src/proto/` | the GTFS-realtime models all of them are generated from | |
| `tests/fixtures/` | a recorded snapshot of the MTA feeds, to run without the MTA | |
| `tests/integrations/` | integration tests of the API every server must pass | |
| `scripts/` | tools that work across the implementations | |
| `src/data/` | station tables and fonts | |

```sh
cd src/go && go run ./cmd/server
cd src/rust && cargo run --release      # without --release, the timings are far slower
cd src/typescript && npm ci && npm start
cd src/python && uv run python scripts/sign.py --size 128x64   # times whichever servers are running
```

### Gateways

Each project keeps outside services in `gateways/`. The core only sees plain trips
and a one-method interface (a `Protocol` in Python, an `interface` in Go, a `trait`
in Rust), so a test can pass in a fake. There are two real implementations: the MTA
over HTTP, and recorded files:

```sh
cd src/python && uv run python scripts/server.py --fixtures ../../tests/fixtures
cd src/go && go run ./cmd/server -fixtures ../fixtures
cd src/rust && cargo run --release -- --fixtures ../../tests/fixtures
cd src/typescript && npm start -- --fixtures ../../tests/fixtures
uv run --project src/python python scripts/record_fixtures.py   # take a new recording
```

### Checking that they agree

```sh
uv run --project src/python pytest tests/integrations
uv run --project src/python python scripts/compare.py     # check and time them
```

Each server gets the hard-coded trains in `tests/integrations/feeds.json` and must give the
responses written in `tests/integrations/cases.json`. To add a case, edit those two files.
Error messages may be worded differently; their status code and shape may not.

### Reading the ports side by side

| Python (`src/python/src/mta_train_tracker/`) | Go (`src/go/`) | Rust (`src/rust/src/`) |
|---|---|---|
| `lines.py`, `stations.py` | `internal/transit/transit.go` | `lines.rs`, `stations.rs` |
| `trips.py` (core types, gateway interface) | `internal/transit/trips.go`, `FeedGateway` in `cache.go` | `trips.rs` |
| `gateways/mta.py` | `gateways/mta.go` | `gateways/mta.rs` |
| `gateways/fixtures.py` | `gateways/fixtures.go` | `gateways/fixtures.rs` |
| `gateways/gtfs.py` | `gateways/decode.go` | `gateways/decode.rs` |
| `arrivals.py` | `internal/arrivals/arrivals.go` | `arrivals.rs` |
| `cache.py` | `internal/arrivals/cache.go` | `cache.rs` |
| `server.py` | `internal/api/api.go` | `server.rs` |
| `scripts/server.py` | `cmd/server/main.go` | `main.rs` |

### Regenerating

```sh
# station tables for all three, after data/stations.csv changes
uv run --project src/python python scripts/generate_static.py
cd src/typescript && npm run generate
# protobuf models, after proto/ changes (Rust does this itself when it builds)
cd src/python && protoc -I ../proto --python_out=src/mta_train_tracker/gateways --pyi_out=src/mta_train_tracker/gateways gtfs-realtime.proto
cd src/go && protoc -I ../proto --go_out=. --go_opt=module=mta-train-tracker/go \
  "--go_opt=Mgtfs-realtime.proto=mta-train-tracker/go/gateways/gtfsrt;gtfsrt" gtfs-realtime.proto
```

In TypeScript (`src/typescript/src/`) the files have the same names as Python's: `transit.ts`
(lines and stations), `trips.ts`, `gateways/`, `arrivals.ts`, `cache.ts`, `server.ts` and
`main.ts`. `time.ts` formats New York time. Its tests are in `src/typescript/test/` (`npm test`).
