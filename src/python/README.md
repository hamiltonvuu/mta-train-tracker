# Python: train server and LED sign

Run everything from this folder.

```sh
uv sync
uv run python scripts/server.py                 # train data, port 8900 (API docs at /docs)
uv run python scripts/sign.py --size 128x64     # the sign, debug page on http://localhost:8890
uv run pytest                                   # Python only
```

Cross-language tests and scripts are run from the repo root; see the [README](../../README.md).
