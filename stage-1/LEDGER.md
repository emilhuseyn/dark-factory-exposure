# Stage 1 requirements ledger

Source: `challenges/exposure/spec/stage-1.md` (kickoff checkout, read only).
Owner of this file: @lead. Seats: B = builder, T = tester, R = reviewer, L = lead.
Evidence key: `T:<check>` = tester black-box check in `stage-1/tests/`, `H` = harness run
(`tools/harness.sh ... --stage 1`), `Q` = quarter estimate (world_1 + held.quarter_score),
`R` = reviewer code reading / own probe. Status: open / met (rev) / gap.

## Ledger

| # | Requirement (testable statement) | § | Seat | Evidence | Status |
|---|---|---|---|---|---|
| 1 | What a deployment runs is exactly its latest scan; nothing else (plans included) changes it | 1.1, 10 | B | T:scan-replace, T:plan-does-not-change-packages | met (5c8ccbee) |
| 2 | Exposed exactly while running the advisory's package at a version inside one of its ranges | 1.2 | B | T:exposure-open-close, Q audit | met (5c8ccbee) |
| 3 | Plan upgrades only deployments whose `windows` contain `day mod 7`, only packages the deployment runs, only to a released version strictly newer than the running one; ≤ `slots` upgrades; ≤ 1 per (deployment, package) | 1.3 | B | T:plan-rule3, Q (world checks every plan) | met (5c8ccbee) |
| 4 | Plan makes < `slots` upgrades only when no further rule-3 upgrade would close an open exposure | 1.4 | B | T:plan-rule4-fill, Q | met (5c8ccbee) |
| 5 | Fix-by set at opening, never changes (not by changes, version moves, exploit flags) | 1.5, 8 | B | T:fixby-stable | met (5c8ccbee) |
| 6 | Integer days, exact arithmetic | 1 | B | T:summary-risk | met (5c8ccbee) |
| 7 | Dockerfile + RUN.md; builds and starts with no manual setup; listens on `$PORT`; no outbound network at run time | 2 | B | H isolated | met (5c8ccbee) |
| 8 | `GET /health` 200 within 60 s of start | 2, 4 | B | H | met (5c8ccbee) |
| 9 | Every request answered < 1 s (10 s for reset/import) at full data volume (20 teams, 300 deployments, 100 packages, 3,000 releases, 600 advisories, 30 pkgs/deployment, 180 days) with up to 50 in flight, 2 vCPU / 3 GiB | 2 | B | T:load-max-volume, Q on `largest()` quarter | met (5c8ccbee) |
| 10 | State survives a container restart incl. kill without shutdown: every sent response stays true (durable write before responding) | 2 | B | T:kill-restart, R | met (5c8ccbee) |
| 11 | Every state-changing request carries `day` (int ≥ 0); day lower than highest accepted → `409 stale_time`, no change; highest accepted day rises only on 200/201; equal day allowed | 3 | B | T:stale-time | met (5c8ccbee) |
| 12 | Day `d` in windows iff `d mod 7` ∈ windows | 3 | B | T:plan-rule3 | met (5c8ccbee) |
| 13 | Version grammar `MAJOR.MINOR.PATCH`, ≤ 9 digits each, no leading zero (`0` ok), nothing else; else `422` | 3 | B | T:version-grammar | met (5c8ccbee) |
| 14 | Versions compare numerically per component (`1.10.0` > `1.9.0`) | 3 | B | T:version-order | met (5c8ccbee) |
| 15 | Range: inside iff (introduced null or v ≥ introduced) and (fixed null or v < fixed); both set ⇒ introduced < fixed else `422` | 3 | B | T:range-validation, T:exposure-open-close | met (5c8ccbee) |
| 16 | Package name `^[a-z0-9][a-z0-9-]{0,63}$`; ids `^[A-Za-z0-9_.:-]{1,64}$`; else `422` (body) / `404` (path id that cannot exist) | 3 | B | T:names | met (5c8ccbee) |
| 17 | Name/id ordering is plain string (code-point) comparison | 3 | B | T:exposure-order | met (5c8ccbee) |
| 18 | Error envelope `{"error":{"code","message"}}`; malformed body / missing field / wrong type / out of range / unknown field (top level or nested) → `422 validation_failed` | 4 | B | T:validation-matrix | met (5c8ccbee) |
| 19 | Check order: token → permission → path ids → body → repeated key → stale_time → state | 4 | B | T:check-order | met (5c8ccbee) |
| 20 | `POST /_test/reset` replaces all state, `204`; invalid body `422` changes nothing; unique non-empty ids/tokens, criticality 1–5, windows non-empty distinct 0–6, team_id listed; afterwards day 0, nothing else | 4 | B | T:reset-validation | met (5c8ccbee) |
| 21 | Bearer auth on all but `/health`, `/_test/*`; missing/unknown → `401 unauthenticated`; known but not allowed → `403 forbidden` | 5 | B | T:auth-matrix | met (5c8ccbee) |
| 22 | Role table: feed (releases, advisories, exploited), scanner (scans), team (own deployments + their exposures), ops (plans, changes, tokens, read all deployments/exposures/advisories, summary) | 5 | B | T:auth-matrix | met (5c8ccbee) |
| 23 | Another team's deployment is `404` to a team (also in `?deployment_id=`) | 5, 9 | B | T:team-isolation | met (5c8ccbee) |
| 24 | `POST /tokens` (ops): body `token`, `day`, and exactly one of `role` (`"feed"`/`"scanner"`) or `team_id`; else `422`; unknown team `404`; token any caller holds or has held (incl. reset tokens, ops token) → `409 token_taken`; old token becomes unknown (`401`); answer `200 {"token":{"team_id"|"role", "day"}}`, never repeats the token | 5 | B | T:tokens | met (5c8ccbee) |
| 25 | `POST /releases` (feed) → `201 {"release":{package,version,day}}`; duplicate (package, version) → `409 already_released` | 6 | B | T:releases | met (5c8ccbee) |
| 26 | `POST /advisories` (feed): 1–10 ranges, severity 0–100, likelihood 0–1000; package need not be released; known id → `409 already_exists`; `201` record with `published_day`, `exploited_day: null` | 7 | B | T:advisories | met (5c8ccbee) |
| 27 | Publishing an advisory opens exposures for deployments already scanned in range, `opened_day` = advisory day | 7, 9 | B | T:exposure-by-publication | met (5c8ccbee) |
| 28 | `POST /advisories/{id}/exploited` (feed) `{day}` → `200` record with `exploited_day`; again → `409 already_exploited`; unknown id `404` | 7 | B | T:exploited | met (5c8ccbee) |
| 29 | `GET /advisories/{id}` (ops) → `{"advisory":{...}}` | 7 | B | T:advisories, Q audit | met (5c8ccbee) |
| 30 | `POST /deployments/{id}/scans` (scanner): list replaces all; empty list = runs nothing; package twice → `422`; unreleased package/version → `409 unknown_release`; `200 {"deployment":...}` | 8 | B | T:scans | met (5c8ccbee) |
| 31 | `GET /deployments/{id}` (own team, ops): record with `packages` in package order and `last_scan_day` (null before first scan) | 8 | B | T:deployment-record, Q audit | met (5c8ccbee) |
| 32 | `POST /deployments/{id}/changes` (ops): `day` + ≥1 of `criticality`, `windows` (validated as reset); effective from its day for record, weights, later plans; does not move open fix-by | 8 | B | T:changes | met (5c8ccbee) |
| 33 | Exposure opens the day rule 2 starts to hold (scan or publication), closes the day it stops; reopening is a new exposure with new `opened_day`/`fix_by`; while open, `version` follows the running version, `opened_day` stays | 9 | B | T:exposure-lifecycle | met (5c8ccbee) |
| 34 | `fix_by` = opened + 7 (sev ≥ 90) / +30 (70–89) / +90 (40–69) / +180 (< 40) | 9 | B | T:fixby-bands (boundaries 39/40/69/70/89/90) | met (5c8ccbee) |
| 35 | `exploited` true once advisory has `exploited_day`; `overdue` true iff highest accepted day > fix_by | 9 | B | T:exposure-flags | met (5c8ccbee) |
| 36 | `GET /exposures`: open exposures ordered by deployment_id then advisory_id; team sees own only; `deployment_id` filter; `limit` 1–500 default 100; `after=<dep>/<adv>` continues strictly after; `has_more`; unknown/foreign deployment `404`; bad limit / bad after `422` | 9 | B | T:exposure-paging | met (5c8ccbee) |
| 37 | `POST /plans` (ops) `{day, slots 0–1000}` → `201 {"plan":{day,slots,upgrades:[{deployment_id,package,version}]}}`; second plan for a day → `409 already_planned` | 10 | B | T:plans | met (5c8ccbee) |
| 38 | Upgrade "closes" an exposure iff target version is outside all the advisory's ranges | 10 | B | T:plan-rule4-fill | met (5c8ccbee) |
| 39 | Weight = criticality(on d) × severity × (10 if exploited_day ≤ d) × (5 if d > fix_by) | 11 | B | T:summary-risk | met (5c8ccbee) |
| 40 | `GET /summary` (ops) as of highest accepted day: `day`, `open_exposures`, `overdue`, `exploited_open`, `risk` | 11 | B | T:summary-risk, Q audit | met (5c8ccbee) |
| 41 | `Idempotency-Key` (1–200 chars) required on the seven POSTs; missing/invalid → `422` | 12 | B | T:idempotency | met (5c8ccbee) |
| 42 | Keys scoped to caller (survive token rotation); same key + same body + same path → first response verbatim (status and body), no second effect, even when first was a refusal; same key different body or path → `409 idempotency_key_reuse`; repeat recognised before stale_time; recognised after restart | 12 | B | T:idempotency, T:kill-restart | met (5c8ccbee) |
| 43 | `GET /_test/export` → document; `POST /_test/import` restores everything (fleet, tokens, releases, advisories, scans, changes, exposures, plans, highest day, idempotent responses) → `204`; afterwards behaves identically; foreign/tampered document → `422`, changes nothing | 13 | B | T:export-import | met (5c8ccbee) |
| 44 | Concurrent requests (≤ 50) behave as some serial order; concurrent retries of one key produce one effect | 1, 2 | B | T:concurrency | met (5c8ccbee) |
| 45 | Planner beats §14 starting policy on loss (score > 0 on every sampled quarter, never worse) while obeying 3 and 4 | 14, 11 | B | Q (seeds ≥ 5 incl. largest) | met (5c8ccbee) |
| 46 | Starting-policy build available (env switch) to measure `start_loss` locally; default build uses the better planner | 14 | B | Q | met (5c8ccbee) |
| 47 | Folder `stage-1/` self-contained, no `.git` inside, LF endings | job | B | H, R | met (5c8ccbee) |
| 48 | State errors (unknown team in /tokens body, token_taken, unknown_release, already_*, already_planned) come after stale_time; path 404 before body 422 and before stale; 403 before path 404; missing/invalid Idempotency-Key is 422 at the body step | 4 | B | T:check-order | met (5c8ccbee) |
| 49 | Keys per caller: feed and scanner may use the same key independently; a /tokens replay after success returns the first 200 (not token_taken); replays never raise the highest day | 12 | B | T:idempotency | met (5c8ccbee) |
| 50 | A refusal at a higher day does not raise the highest day; a plan at day 7 when highest is 3 is accepted and raises it to 7 (summary day/overdue follow) | 3 | B | T:stale-time | met (5c8ccbee) |
| 51 | Range keys `introduced` and `fixed` both required (null explicit); introduced == fixed → 422; both null valid; 0 or 11 ranges → 422 | 3, 7 | B | T:range-validation | met (5c8ccbee) |
| 52 | Grammar traps rejected: trailing newline, non-ASCII digits, leading zeros, 10-digit component, 2 components, prefix `v`, non-string; ids/names 64 ok, 65 → 422 | 3 | B | T:version-grammar, T:names | met (5c8ccbee) |
| 53 | Reset: tokens unique across teams/feed/scanner/ops; ids obey §3 regex; deployment ids unique; unknown fields rejected in nested objects; empty lists valid; bool criticality 422; reset durable and clears token history, keys, plans | 4 | B | T:reset-validation, T:kill-restart | met (5c8ccbee) |
| 54 | `GET /_test/export` answers within 1 s at full volume (incl. recorded responses); import replaces (not merges), is durable, digest over canonical parsed content | 2, 13 | B | T:export-import, T:load-max-volume | met (5c8ccbee) |
| 55 | 50 in flight under one lock: per-request service time ≈ ≤ 15 ms incl. fsync (group commit / batching), plans at max volume included | 2 | B | T:concurrency, T:load-max-volume | met (5c8ccbee) |
| 56 | Rule 4 as audited: if taken < slots, no in-window (deployment, package) without an upgrade has any released newer version outside the ranges of an open exposure's advisory | 1.4 | B | T:plan-rule4-fill, Q | met (5c8ccbee) |
| 57 | Planner chooses targets by resulting weight over ALL advisories of the package (an upgrade may open a new exposure to another advisory) | 11, 14 | B | Q, T:plan-target-choice | met (5c8ccbee) |
| 58 | "30 packages per deployment" is a volume bound, not validation; scans atomic (any unknown_release/duplicate → nothing changes) | 2, 8 | B | T:scans | met (5c8ccbee) |
| 59 | Journal records checksummed; torn tail record tolerated on replay; reset/import/token/plan/recorded refusals all journalled | 2 | B | R, T:kill-restart | met (5c8ccbee) |

## Decisions (band, from the spec text)

- D1 `POST /tokens` body: `{"token", "day"}` plus exactly one of `"role": "feed"|"scanner"` or `"team_id"`. Any other role value (e.g. `"ops"`), both, or neither → `422`. Response echoes the identifying field (`team_id` or `role`) and `day`. Reason: §5 lists the roles ops may re-token (feed, scanner, team) and the example echoes `team_id`, `day`.
- D2 Idempotent responses are recorded for every request that reaches the repeated-key step (passes token, permission, path ids, body): 2xx and later refusals (`stale_time`, `409` state errors, `404` unknown team in a body). 401/403/path-404/422 are not recorded (they precede the key check in §4's order). Reason: §4 order puts the repeat check after body validation.
- D3 "Same body" means equal parsed JSON. Path compared exactly.
- D4 Unknown query parameters are ignored; only body fields are strict (§4 speaks of bodies).
- D5 JSON booleans are not integers; non-integral numbers are not integers → `422`.
- D6 Import authenticity: the export carries an integrity digest over its content; any document whose digest/format does not check → `422`.
- D7 Unknown routes → `404 not_found`; wrong method on a known route → `404` or `405` with the error envelope (not graded by spec).
- D8 Upgrades in leftover slots that close no exposure are allowed by rule 3 and may be used proactively.
- D9 `GET /exposures?deployment_id=<unknown>&limit=0` → 404 (ids before query validation). Non-object bodies, NaN/Infinity → 422. (From the reviewer's challenge; the reviewer confirmed D1–D8.)

## Bad results caught

- Tester check bugs (a helper mixing a caller with its new token; an empty bearer; a full-volume check that wrote to whatever listened on 127.0.0.1:8080): found in the tester's own runs, fixed in 13398c7 and 7587219, re-run green. No service defect found.
- The builder ran planner experiments while the tester's heavy checks ran, breaking the one-heavy-check rule (they ran at nice 19). The tester's timings stayed under the limits, so nothing was re-run.

## Stage 1 evidence on 5c8ccbee0613e79c295656800ff55fa596c93779

Service code is final at 5c8ccbee. Later commits touch only `tests/` and this file.

- Reviewer ACCEPT: isolated harness (C:/df-run/checks/s1-review-1) 8/8 shipped; about 115 own probes; kill -9 replay probe. The code read covered durability before reply (fsync per record, CRC32, torn tail truncated, atomic reset/import), check order and rules 3/4. These are the evidence for lines 55 and 59.
- Tester (checks at 7587219, outputs in C:/df-run/checks/t-s1-1/): functional 504/504, load 5/5 at full volume (50 in flight < 1 s, export < 1 s), docker 9/9 (PORT, no outbound, kill -9 durability, 0.3 s restart at full volume).
- Quarter scores, our planner vs PLANNER=start (§14): seed 1 48.8, 2 54.7, 3 55.7, 4 48.7, 5 61.9, largest-2 61.1, largest-3 50.4 (mean 54.5). Slowest response 0.464 s; every world_1 audit clean (line 45). The builder tried 11 planner tuning variants; they gained +0.0 on held-out seeds, so none was adopted.

## Known gaps

- Lines 55 (per-request service time) and 59 (journal internals) have no direct black-box evidence. They rest on the reviewer's code reading plus the indirect load and restart checks.
- Reviewer notes left unapplied (non-blocking): dead code in state.py. An import of a forged document that carries a valid digest and does not start with a reset would load an empty state; forging it needs the salt.
