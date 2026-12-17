# Exposure — stage 2

An HTTP service (Python 3.12, standard library only) that tracks what each deployment runs,
which advisories it is exposed to, and which upgrades to make each day. Stage 2 adds package
ecosystems (`plain`, `wren`, `heron`, `crane`), upgrades that share a slot, yanked releases,
freezes, importing a stage-1 export, and an operations dashboard at `GET /dashboard`.

## Build and start

From this folder:

```sh
docker build -t exposure-stage-2 . && docker run --rm -e PORT=8080 -p 8080:8080 exposure-stage-2
```

The service listens on `$PORT` (default 8080) and answers `GET /health` with `200` once it
is ready. Nothing is downloaded at run time. The dashboard is at
`http://localhost:8080/dashboard`; paste the ops token and press Open.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8080` | Port to listen on. |
| `DATA_DIR` | `/data` | Where the journal lives. State survives a container restart (also `kill -9`). |
| `PLANNER` | `best` | `best`: the default planner. `start`: the stage-2 starting policy, for measuring a quarter's starting loss. |

## How it works

- `service/api.py` — routing, callers, validation and the order of checks; retries
  (`Idempotency-Key`, the recorded response is kept as the exact text sent);
  `/_test/reset`, `/_test/export`, `/_test/import`.
- `service/state.py` — the state and the events that change it (`State.apply`). A package is
  `(ecosystem, name)`.
- `service/versions.py` — each ecosystem's version grammar and order: a version is parsed
  once into a comparable key; equal keys are the same version, records keep the text.
- `service/journal.py` — every accepted request is appended to `DATA_DIR/journal.log` as a
  checksummed line before the response is sent, so it survives the process being killed and
  the container restarting; a background thread fsyncs it within 20 ms. On start the journal
  is replayed. A reset or an import rewrites the journal atomically and fsyncs it.
- `service/transfer.py` — the export document (version 2) and imports of version 2 and of the
  stage-1 service's version 1 (every package `plain`, earlier responses replayed byte for byte).
- `service/planner.py` — the daily plan (`best` and `start`), with slots counted per group.
- `service/dashboard.py`, `service/static/dashboard.html` — the dashboard: one page, inline
  CSS and script, that reads `GET /summary` and `GET /exposures` with the token typed into it.
- `service/rules.py` — names, ranges, fix-by days, weights and windows.

Requests are served one at a time under a single lock, so concurrent requests act in some
serial order.

## Measuring the planner without Docker

`devtools/inproc_quarter.py` plays the stage's sample quarters (`world_2.py` from the
challenge's `test/` folder) in-process against both planners and prints each quarter's score:

```sh
python devtools/inproc_quarter.py --sim <kickoff>/challenges/exposure/test --seeds 1 2 3
```
