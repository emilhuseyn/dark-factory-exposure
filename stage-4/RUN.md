# Exposure — stage 4

An HTTP service (Python 3.12, standard library only) that tracks what each deployment runs,
which advisories it is exposed to, and which upgrades to make each day. Stage 2 added package
ecosystems (`plain`, `wren`, `heron`, `crane`), upgrades that share a slot, yanked releases,
freezes, importing a stage-1 export, and an operations dashboard at `GET /dashboard`. Stage 3
added release requirements, the top-level packages behind an exposure (`via`), plans whose
upgrades keep requirements holding, reads of the past (`as_of`), and importing a stage-2
export. Stage 4 adds amendments and withdrawals of advisories, exploit flags dated `since`,
scans that arrive up to 14 days late and rewrite the days they cover, reads of what was known
at the end of an earlier day (`known`), accepted risk (`POST /acceptances`), and importing a
stage-3 export.

## Build and start

From this folder:

```sh
docker build -t exposure-stage-4 . && docker run --rm -e PORT=8080 -p 8080:8080 exposure-stage-4
```

The service listens on `$PORT` (default 8080) and answers `GET /health` with `200` once it
is ready. Nothing is downloaded at run time. The dashboard is at
`http://localhost:8080/dashboard`; paste the ops token and press Open.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8080` | Port to listen on. |
| `DATA_DIR` | `/data` | Where the journal lives. State survives a container restart (also `kill -9`). |
| `PLANNER` | `best` | `best`: the default planner. `start`: the starting policy (stage 3's, with exposures accepted on the plan's day left off), for measuring a quarter's starting loss. |

## How it works

- `service/api.py` — routing, callers, validation and the order of checks; retries
  (`Idempotency-Key`, the recorded response is kept as the exact text sent); late scans;
  `as_of` and `known`; `/_test/reset`, `/_test/export`, `/_test/import`.
- `service/state.py` — the state and the events that change it (`State.apply`). A package is
  `(ecosystem, name)`. Every accepted request gets the next sequence number; requests order by
  day, then by that number (moments). A deployment's exposures are worked out moment by
  moment from its scans and from the publications, amendments and withdrawals of advisories;
  a late scan winds the deployment back to the end of the day before it and applies its
  moments again. Every exposure is kept with the days it was open and how its `version` and
  `via` changed, so any earlier day can be read as it stood at its end; a record a late scan
  replaces is kept with the sequence numbers between which it was known, and for each day
  the sequence number of the first request of a later day is kept, so `known` reads are a
  lookup, not a replay.
- `service/versions.py` — each ecosystem's version grammar and order: a version is parsed
  once into a comparable key; equal keys are the same version, records keep the text.
- `service/journal.py` — every accepted request is appended to `DATA_DIR/journal.log` as a
  checksummed line before the response is sent, so it survives the process being killed and
  the container restarting; a background thread fsyncs it within 20 ms. On start the journal
  is replayed. A reset or an import rewrites the journal atomically and fsyncs it.
- `service/transfer.py` — the export document (version 4) and imports of version 4, of the
  stage-3 service's version 3, the stage-2 service's version 2 (releases require nothing) and
  the stage-1 service's version 1 (every package `plain`); earlier responses replay byte for
  byte. After an older import, no late scan or `known` read reaches before the import's
  highest day; after a stage-1 or stage-2 import, no `as_of` read either.
- `service/planner.py` — the daily plan (`best` and `start`): slots counted per group, rule 3
  checked on a deployment's whole set of upgrades, rule 4 filled with an exact search for
  closing sets, leaving off exposures accepted on the plan's day. The default planner's
  valuation is bounded by work (search nodes per plan), so a plan is the same on any machine
  and comes back well within a second; a wall-clock guard only stops the greedy choice on a
  very slow machine.
- `service/dashboard.py`, `service/static/dashboard.html` — the dashboard: one page, inline
  CSS and script, that reads `GET /summary` and `GET /exposures` with the token typed into it.
- `service/rules.py` — names, ranges, fix-by days, weights and windows.

Requests are served one at a time under a single lock, so concurrent requests act in some
serial order. After each response the server collects the young objects the request left and
freezes the rest (`settle_memory`), so a full garbage collection never walks the growing
history inside a request.

## Measuring the planner without Docker

`devtools/inproc_quarter.py` plays the stage's sample quarters (`world_4.py` from the
challenge's `test/` folder) in-process against both planners and prints each quarter's score:

```sh
python devtools/inproc_quarter.py --sim <kickoff>/challenges/exposure/test --profile interrupted --seeds 1 2 3
```
