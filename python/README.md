# Python: train server and LED sign

Run everything from this folder.

```sh
uv sync
uv run python scripts/server.py                 # train data, port 8900
uv run python scripts/sign.py --size 128x64     # the sign, debug page on http://localhost:8890
uv run python scripts/compare.py                # check and time Python, Go and Rust
uv run pytest                                   # Python only
uv run pytest ../contract                       # the same API tests against all three servers
```
