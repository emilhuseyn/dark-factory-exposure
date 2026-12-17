# Stage 4 requirements ledger

Source: `challenges/exposure/spec/stage-4.md`. Every line and decision of the stage-1, stage-2
and stage-3 ledgers continues to apply, as restated below (exposures by moment, rule 5,
stale_time for scans). Seats: B builder, T tester, R reviewer. Evidence: `T:` tester check in
`stage-4/tests/`, `H` harness (suites 1–4), `Q` world_4 quarters for each profile
(standard, shared, staggered, interrupted), `R` review / code reading.

## Ledger

| # | Requirement | Section | Seat | Evidence | Status |
|---|---|---|---|---|---|
| S4 | Stages 1–3 behaviour still holds (suites 1–3, dashboard, via, as_of, imports) except where restated below | intro | B | H, T carried forward | open |
| M1 | `POST /advisories/{id}/amendments` (feed, Idempotency-Key): `day` + at least one of `ranges` (1–10, validated in the advisory's ecosystem as §7/§3) and `severity` (0–100); anything else → 422; unknown advisory → 404 (path); 200 `{"advisory": {...}}` | Amendments | B | T:amendments | open |
| M2 | From the amendment on, the advisory has the new values: exposures open/close at that moment, and the record shows current `ranges` and `severity` | Amendments, Exposures over time | B | T:amend-effects, Q audit | open |
| M3 | `POST /advisories/{id}/withdrawal` (feed, Idempotency-Key): body `{day}` only; 200 `{"advisory": {...}}`; from then on the advisory exposes nothing (its exposures close at that moment) | Amendments | B | T:withdrawal | open |
| M4 | Amending, withdrawing or flagging a withdrawn advisory → `409 withdrawn` | Amendments | B | T:withdrawn | open |
| M5 | Advisory record always carries `amended_day` (last amendment's day or null) and `withdrawn_day` (or null), in addition to stage-1 fields | Amendments | B | T:advisory-record, Q audit | open |
| L1 | Exploited flag may carry `since`: integer 0..flag `day`, else 422; `since` < `published_day` → `409 before_publication`; `exploited_day` = `since`, else the flag's `day` | Exploits found late | B | T:late-flag | open |
| L2 | `exploited` and weights use `exploited_day` (so a late flag makes earlier days exploited when read with `as_of`) | Exploits found late, §11 | B | T:late-flag-as-of, Q audit | open |
| O1 | Requests are ordered by `day`, then by acceptance order within a day (moments) | Exposures over time | B | T:moments | open |
| O2 | A deployment runs, at a moment, what its last scan up to that moment reported | Exposures over time | B | T:late-scan | open |
| O3 | An advisory has, at a moment, the ranges and severity of its last amendment up to that moment (or as published); nothing before publication or after withdrawal | Exposures over time | B | T:amend-effects | open |
| O4 | An exposure runs from the moment rule 2 starts to hold until it stops; `opened_day` = day of its first moment; one that stops and later holds again is a new exposure | Exposures over time | B | T:moments, Q audit | open |
| O5 | Rule 5 restated: `fix_by` = `opened_day` + band of the advisory's severity on the day read (highest accepted day, or `as_of`) | Exposures over time | B | T:fixby-amended | open |
| O6 | Open exposures = those that hold now; "Reading the past" shows each day as known now, including what late scans say | Exposures over time | B | T:late-scan-as-of, Q audit | open |
| LS1 | A scan's `day` may be up to 14 below the highest accepted day; lower → `409 stale_time`; every other request keeps §3's rule; a late scan never raises the highest day | Late scans | B | T:late-scan-stale | open |
| LS2 | A scan with a lower day than another scan of the same deployment changes what runs only until the later scan; `last_scan_day` = highest scan day; current packages = scan latest by moment | Late scans | B | T:late-scan | open |
| LS3 | A late scan rewrites history: exposures, versions, via and opened_day of the days it covers (as_of reads change accordingly) | Late scans, Exposures over time | B | T:late-scan-as-of, Q audit | open |
| K1 | `GET /exposures` and `GET /summary` accept `known` with `as_of`: an integer from `as_of` to the highest accepted day; else, or `known` without `as_of`, → 422, checked after `as_of` | Reading what was known | B | T:known-validation | open |
| K2 | With `known`, day `as_of` is shown as the service knew it at the end of day `known`: only requests accepted before the first accepted request with a `day` greater than `known` (late scans accepted after that point are excluded even when their day is ≤ known) | Reading what was known | B | T:known, Q audit (known days 3 mod 7) | open |
| AC1 | `POST /acceptances` (own team or ops, Idempotency-Key): `{deployment_id, advisory_id, until, day}`; `until` ≥ `day` else 422; unknown or foreign deployment → 404; no open exposure of that deployment to that advisory (including unknown or withdrawn advisory) → `409 not_exposed`; 201 `{"acceptance": {deployment_id, advisory_id, from: day, until}}` | Accepted risk | B | T:acceptances | open |
| AC2 | Accepted on day d ⟺ some acceptance of that pair has from ≤ d ≤ until; every exposure record carries `accepted_until` = highest covering `until` on the day read, else null | Accepted risk | B | T:accepted-until, Q audit | open |
| AC3 | On an accepted day: not `overdue`, weight 0 (summary risk), excluded from rule 4; still listed as open and counted in `open_exposures` | Accepted risk | B | T:accepted-effects | open |
| F1 | Teams may fail to carry out planned upgrades; the service learns only from scans (no state change on a plan) | Upgrades that fail | B | Q (interrupted profile) | open |
| X7 | Import accepts a stage-3 export (stage-3/ at ad2d5fc): no amendments, withdrawals or acceptances; the quarter continues; earlier responses replay byte for byte; afterwards a scan dated before the document's highest day → `409 stale_time`, and `known` (and `as_of`) below that day → 422. Stage-1 and stage-2 exports stay accepted with the same floors | Upgrades | B | T:stage3-import | open |
| X8 | The stage-4 export carries everything new (amendments, withdrawals, late flags, late scans with their acceptance order, acceptances, known cut points), so its own import keeps every read including `known` | §13 | B | T:export-import | open |
| PL7 | Planner beats the stage-4 starting policy on every profile (standard, shared, staggered, interrupted), audits clean (past reads and known reads), < 1 s per request at full volume; PLANNER=start = stage-3 policy with exposures accepted on the plan's day left off | Starting policy | B | Q | open |
| PL8 | Rule 4 does not count exposures accepted on the plan's day; rules 3/4 otherwise as stage 3 | Accepted risk | B | T:plan-accepted, Q | open |
| G4 | Folder `stage-4/` self-contained, no `.git`, LF, built from stage-3 code | job | B | H isolated, R | open |

## Decisions

- F-D1 Check order for flag/amend/withdraw on a withdrawn advisory: `409 withdrawn` comes before `409 already_exploited`. Both are state checks after stale_time.
- F-D2 `since` is validated in the body step (422 when not an integer in 0..day). `before_publication` is a state check after stale_time.
- F-D3 An acceptance's `advisory_id` is a body field: an unknown advisory is `409 not_exposed` (as the spec says), not 404. An unknown deployment is 404 (a state check after stale_time, as for freezes, E-D1).
- F-D4 "Open exposure" for `not_exposed` means it holds now (at the latest moment). An exposure that is already accepted can be accepted again; `accepted_until` is the highest covering `until`.
- F-D5 Acceptances are keyed to (deployment, advisory), not to one exposure. An acceptance covers days from `from` to `until` for any exposure of that pair, including one reopened later.
- F-D6 A late scan accepted with the same `day` as an earlier scan of the same deployment orders after it (acceptance order).
- F-D7 `known` equal to the highest accepted day gives the same as `as_of` alone. The spec names `known` for GET /exposures and GET /summary only; on GET /deployments it is an unknown query parameter and is ignored (stage-1 decision D4).
- F-D8 After a stage-1, stage-2 or stage-3 import, the floor of the document's highest day applies to `as_of`, `known` and late scans alike.
