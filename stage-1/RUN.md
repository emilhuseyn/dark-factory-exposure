# Exposure — stage 1

An HTTP service (Python 3.12, standard library only) that tracks what each deployment runs,
which advisories it is exposed to, and which upgrades to make each day.

## Build and start

From this folder:

```sh
docker build -t exposure-stage-1 . && docker run --rm -e PORT=8080 -p 8080:8080 exposure-stage-1
```

The service listens on `$PORT` (default 8080) and answers `GET /health` with `200` once it
is ready. Nothing is downloaded at run time.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8080` | Port to listen on. |
| `DATA_DIR` | `/data` | Where the journal lives. State survives a container restart (also `kill -9`). |
| `PLANNER` | `best` | `best`: the default planner. `start`: the starting policy of spec §14, for measuring a quarter's starting loss. |

## How it works

- `service/api.py` — routing, callers, validation and the order of checks; retries
  (`Idempotency-Key`); `/_test/reset`, `/_test/export`, `/_test/import`.
- `service/state.py` — the state and the events that change it (`State.apply`).
- `service/journal.py` — every accepted request is appended to `DATA_DIR/journal.log` as a
  checksummed line and fsynced before the response is sent; on start the journal is replayed.
  A reset or an import rewrites the journal atomically.
- `service/planner.py` — the daily plan (`best` and `start`).
- `service/rules.py` — versions, ranges, names, fix-by days and weights.

Requests are served one at a time under a single lock, so concurrent requests act in some
serial order.

## Measuring the planner without Docker

`devtools/inproc_quarter.py` plays the stage's sample quarters (`world_1.py` from the
challenge's `test/` folder) in-process against both planners and prints each quarter's score:

```sh
python devtools/inproc_quarter.py --sim <kickoff>/challenges/exposure/test --seeds 1 2 3
```
