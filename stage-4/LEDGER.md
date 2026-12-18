# Stage 4 requirements ledger

Source: `challenges/exposure/spec/stage-4.md`. Every line and decision of the stage-1, stage-2
and stage-3 ledgers continues to apply, as restated below (exposures by moment, rule 5,
stale_time for scans). Seats: B builder, T tester, R reviewer. Evidence: `T:` tester check in
`stage-4/tests/`, `H` harness (suites 1–4), `Q` world_4 quarters for each profile
(standard, shared, staggered, interrupted), `R` review / code reading.

## Ledger

| # | Requirement | Section | Seat | Evidence | Status |
|---|---|---|---|---|---|
| S4 | Stages 1–3 behaviour still holds (suites 1–3, dashboard, via, as_of, imports) except where restated below | intro | B | H, T carried forward | met (4bb616c) |
| M1 | `POST /advisories/{id}/amendments` (feed, Idempotency-Key): `day` + at least one of `ranges` (1–10, validated in the advisory's ecosystem as §7/§3) and `severity` (0–100); anything else → 422; unknown advisory → 404 (path); 200 `{"advisory": {...}}` | Amendments | B | T:amendments | met (4bb616c) |
| M2 | From the amendment on, the advisory has the new values: exposures open/close at that moment, and the record shows current `ranges` and `severity` | Amendments, Exposures over time | B | T:amend-effects, Q audit | met (4bb616c) |
| M3 | `POST /advisories/{id}/withdrawal` (feed, Idempotency-Key): body `{day}` only; 200 `{"advisory": {...}}`; from then on the advisory exposes nothing (its exposures close at that moment) | Amendments | B | T:withdrawal | met (4bb616c) |
| M4 | Amending, withdrawing or flagging a withdrawn advisory → `409 withdrawn` | Amendments | B | T:withdrawn | met (4bb616c) |
| M5 | Advisory record always carries `amended_day` (last amendment's day or null) and `withdrawn_day` (or null), in addition to stage-1 fields | Amendments | B | T:advisory-record, Q audit | met (4bb616c) |
| L1 | Exploited flag may carry `since`: integer 0..flag `day`, else 422; `since` < `published_day` → `409 before_publication`; `exploited_day` = `since`, else the flag's `day` | Exploits found late | B | T:late-flag | met (4bb616c) |
| L2 | `exploited` and weights use `exploited_day` (so a late flag makes earlier days exploited when read with `as_of`) | Exploits found late, §11 | B | T:late-flag-as-of, Q audit | met (4bb616c) |
| O1 | Requests are ordered by `day`, then by acceptance order within a day (moments) | Exposures over time | B | T:moments | met (4bb616c) |
| O2 | A deployment runs, at a moment, what its last scan up to that moment reported | Exposures over time | B | T:late-scan | met (4bb616c) |
| O3 | An advisory has, at a moment, the ranges and severity of its last amendment up to that moment (or as published); nothing before publication or after withdrawal | Exposures over time | B | T:amend-effects | met (4bb616c) |
| O4 | An exposure runs from the moment rule 2 starts to hold until it stops; `opened_day` = day of its first moment; one that stops and later holds again is a new exposure | Exposures over time | B | T:moments, Q audit | met (4bb616c) |
| O5 | Rule 5 restated: `fix_by` = `opened_day` + band of the advisory's severity on the day read (highest accepted day, or `as_of`) | Exposures over time | B | T:fixby-amended | met (4bb616c) |
| O6 | Open exposures = those that hold now; "Reading the past" shows each day as known now, including what late scans say | Exposures over time | B | T:late-scan-as-of, Q audit | met (4bb616c) |
| LS1 | A scan's `day` may be up to 14 below the highest accepted day; lower → `409 stale_time`; every other request keeps §3's rule; a late scan never raises the highest day | Late scans | B | T:late-scan-stale | met (4bb616c) |
| LS2 | A scan with a lower day than another scan of the same deployment changes what runs only until the later scan; `last_scan_day` = highest scan day; current packages = scan latest by moment | Late scans | B | T:late-scan | met (4bb616c) |
| LS3 | A late scan rewrites history: exposures, versions, via and opened_day of the days it covers (as_of reads change accordingly) | Late scans, Exposures over time | B | T:late-scan-as-of, Q audit | met (4bb616c) |
| K1 | `GET /exposures` and `GET /summary` accept `known` with `as_of`: an integer from `as_of` to the highest accepted day; else, or `known` without `as_of`, → 422, checked after `as_of` | Reading what was known | B | T:known-validation | met (4bb616c) |
| K2 | With `known`, day `as_of` is shown as the service knew it at the end of day `known`: only requests accepted before the first accepted request with a `day` greater than `known` (late scans accepted after that point are excluded even when their day is ≤ known) | Reading what was known | B | T:known, Q audit (known days 3 mod 7) | met (4bb616c) |
| AC1 | `POST /acceptances` (own team or ops, Idempotency-Key): `{deployment_id, advisory_id, until, day}`; `until` ≥ `day` else 422; unknown or foreign deployment → 404; no open exposure of that deployment to that advisory (including unknown or withdrawn advisory) → `409 not_exposed`; 201 `{"acceptance": {deployment_id, advisory_id, from: day, until}}` | Accepted risk | B | T:acceptances | met (4bb616c) |
| AC2 | Accepted on day d ⟺ some acceptance of that pair has from ≤ d ≤ until; every exposure record carries `accepted_until` = highest covering `until` on the day read, else null | Accepted risk | B | T:accepted-until, Q audit | met (4bb616c) |
| AC3 | On an accepted day: not `overdue`, weight 0 (summary risk), excluded from rule 4; still listed as open and counted in `open_exposures` | Accepted risk | B | T:accepted-effects | met (4bb616c) |
| F1 | Teams may fail to carry out planned upgrades; the service learns only from scans (no state change on a plan) | Upgrades that fail | B | Q (interrupted profile) | met (4bb616c) |
| X7 | Import accepts a stage-3 export (stage-3/ at ad2d5fc): no amendments, withdrawals or acceptances; the quarter continues; earlier responses replay byte for byte; afterwards a scan dated before the document's highest day → `409 stale_time`, and `known` (and `as_of`) below that day → 422. Stage-1 and stage-2 exports stay accepted with the same floors | Upgrades | B | T:stage3-import | met (4bb616c) |
| X8 | The stage-4 export carries everything new (amendments, withdrawals, late flags, late scans with their acceptance order, acceptances, known cut points), so its own import keeps every read including `known` | §13 | B | T:export-import | met (4bb616c) |
| PL7 | Planner beats the stage-4 starting policy on every profile (standard, shared, staggered, interrupted), audits clean (past reads and known reads), < 1 s per request at full volume; PLANNER=start = stage-3 policy with exposures accepted on the plan's day left off | Starting policy | B | Q | met (4bb616c) |
| PL8 | Rule 4 does not count exposures accepted on the plan's day; rules 3/4 otherwise as stage 3 | Accepted risk | B | T:plan-accepted, Q | met (4bb616c) |
| G4 | Folder `stage-4/` self-contained, no `.git`, LF, built from stage-3 code | job | B | H isolated, R | met (4bb616c) |

## Decisions

- F-D1 Check order for flag/amend/withdraw on a withdrawn advisory: `409 withdrawn` comes before `409 already_exploited`. Both are state checks after stale_time.
- F-D2 `since` is validated in the body step (422 when not an integer in 0..day). `before_publication` is a state check after stale_time.
- F-D3 An acceptance's `advisory_id` is a body field: an unknown advisory is `409 not_exposed` (as the spec says), not 404. An unknown deployment is 404 (a state check after stale_time, as for freezes, E-D1).
- F-D4 "Open exposure" for `not_exposed` means it holds now (at the latest moment). An exposure that is already accepted can be accepted again; `accepted_until` is the highest covering `until`.
- F-D5 Acceptances are keyed to (deployment, advisory), not to one exposure. An acceptance covers days from `from` to `until` for any exposure of that pair, including one reopened later.
- F-D6 A late scan accepted with the same `day` as an earlier scan of the same deployment orders after it (acceptance order).
- F-D7 `known` equal to the highest accepted day gives the same as `as_of` alone. The spec names `known` for GET /exposures and GET /summary only; on GET /deployments it is an unknown query parameter and is ignored (stage-1 decision D4).
- F-D8 (corrected after the reviewer's challenge) After a stage-3 import, the floor of the document's highest day applies to late scans (409 stale_time) and `known` (422) only, NOT to `as_of`: the stage-3 document carries full history, so as_of reads before the floor answer from it. After a stage-1 or stage-2 import, the floor applies to `as_of` (stage-3 rule) as well as to late scans and `known`.
- F-D9 Order of the flag's state checks: `409 withdrawn`, then `409 already_exploited`, then `409 before_publication`. A second flag (with or without `since`) is `already_exploited`; it never re-dates the advisory.
- F-D10 Planner valuation budget: primarily WORK-based (fixed node/set caps per deployment and per plan), so plans are deterministic for a given state. A wall-clock guard (~650 ms for the greedy phase) is only a last-resort safety net. Rule-4 fill stays exact and unbudgeted; every greedy add still passes rule 3 and the slot check. Reason: reproducible scores and audits, and no silent degradation on a loaded grader.

## Reviewer sharpenings (binding, added after the ledger challenge)

- S4-1 (LS3) A late scan can change exposure intervals from its moment up to the PRESENT. For example, a late scan dated 8 between scans dated 5 and 12 closes an exposure at 8 and makes a new one open at 12, with a new opened_day, fix_by, overdue and weight today. Re-derive that deployment's timeline to its end, incrementally per deployment. Advisory revisions (publication, amendments, withdrawal) are applied by moment: before an amendment's moment use the old ranges, after it the new ones. This corrects the lead's "at most 14 days" hint in handoff 6/6.
- S4-2 Caches of past days (for example per-day summaries) are invalidated from a late scan's day and from a late flag's `since`. Known reads are final once their cut exists.
- S4-3 (K2) The cut for day k is the acceptance sequence of the first ACCEPTED (200/201) request of any kind whose day is > k. Plans, tokens, yanks, freezes, acceptances and withdrawals all count. Refusals, idempotent repeats and an import's floor marker do not. With no such request, the read equals the plain as_of read. Everything accepted before the cut counts, and exploited, severity, fix_by, criticality and accepted_until are all as known then. Cuts are rebuilt from the journal on restart and import, and survive the stage-4 export.
- S4-4 (O5) A severity amendment changes fix_by, overdue, weight and summary for reads of days at or after its moment, and not for earlier days. A withdrawal closes the advisory's exposures at its moment; earlier reads still show them.
- S4-5 (LS1/LS2) A scan dated highest−14 is accepted; highest−15 → 409 stale_time. Every other POST with day < highest → stale_time. A scan dated below the deployment's own last scan but within 14 days is accepted. The late scan's answer shows the deployment NOW (packages of the latest scan by moment, last_scan_day = the max). It never raises the highest day, and its repeat by key returns the first answer.
- S4-6 (L1/M1) `since` must be an integer (not a bool or null), 0 ≤ since ≤ day; since == published_day is allowed. An amendment body is `day` plus ≥ 1 of `ranges` (replaced wholesale, 1–10, ecosystem order) and `severity`; any other field → 422. An unknown advisory in the path → 404 before the body. `amended_day` updates on every accepted amendment.
- S4-7 (AC) Order: permission (feed, scanner → 403) → body (until ≥ day → 422) → key → stale_time → deployment 404 (unknown or foreign, never 403) → 409 not_exposed. `accepted_until` appears on every exposure record (null when none), also in as_of and known reads. An accepted exposure is still listed and counted in open_exposures and exploited_open, but contributes 0 to risk and 0 to overdue. Rule 4 ignores an exposure accepted on the plan's day, but rule 3 still lets the plan upgrade it.
- S4-8 (X7) Recorded stage-3 responses replay byte for byte; their advisories have no amended_day or withdrawn_day keys in replays and show null in new reads. Late scans below the floor → stale_time, with no 14-day grace before the floor.

## Bad results caught

- Tester, Docker baseline on 6960605 (machine load 6–8 from an outside process): the largest interrupted quarter had its slowest plan at 0.782 s (p99 0.754 s), and the first of 7 consecutive slots=1000 plans took 1.019 s (1,335 upgrades), over the 1 s limit. Recorded as a defect. Fix: the planner bounds the greedy valuation (deployments by weight, a node budget and a wall-time guard, a greedy deadline); rule-4 fill stays exact. Targets: slowest plan <= 450 ms in the quarter, slots=1000 <= 600 ms, held-out score cost <= 0.5 points. Fixed in 4bb616c (work-based budget, F-D10): slowest plan 0.363 s, slots=1000 at most 0.523 s, held-out cost 0.0. Closed by the tester and the reviewer.
- Lead errors in the stage-4 brief, caught by the reviewer before use: F-D8 floored as_of after a stage-3 import (the spec floors only scans and known), and the "14 days per late scan" hint (a late scan can change intervals up to the present).

## Stage 4 evidence on 4bb616cc3e2e7f6e814bc8d87370e8e671b0b2a2

The service code is final at 4bb616c. Later commits touch only `tests/` and this file.

- Reviewer ACCEPT on 4bb616c (correctness ACCEPT on 6960605 carried over; only planner.py changed). Isolated harness C:/df-run/checks/s4-review-2: suites 1–4 at 8/8, 12/12, 6/6 and 6/6. Independent reference replay on 6960605: 70 trials, about 170,000 as_of/known reads, 0 differences. Rule 3/4 oracle: 1,000 worlds on 4bb616c and 1,200 on 6960605 (slots 1–8 and 1000, with acceptances), 0 violations. Plans byte-identical across independent builds (determinism, F-D10). Replay sweep: 0 mismatches live, after restart, after import, and after import plus restart.
- Tester (checks at db9fa7a, logs C:/df-run/checks/t-s4-1): functional 1,006/1,006. Imports and durability 63/63: X2–X8 with floors, kill -9, a 46-request byte-for-byte replay sweep, world_4 small quarters on 4 profiles. Docker timings (load 0.2): largest interrupted quarter slowest plan 0.363 s, p99 0.356 s, slots=1000 at most 0.523 s, memory 97 MiB. Heavy history: export 0.050 s, import 1.67 s, restart 1.28 s.
- Builder quarter scores against PLANNER=start (stage-4 starting policy; in-process; audits clean, including past and known reads). Held-out seeds 1–5 means: standard 60.5, shared 66.7, staggered 67.4, interrupted 64.1. Largest (seed 2, fresh start losses, on 6960605): 68.1 / 71.8 / 71.6 / 69.5. On 4bb616c the largest interrupted quarter is about 0.4 lower, because its plans reach the work cap.

## Known gaps

- The 0.65 s wall-clock guard in the greedy phase can make a plan machine-dependent on a very slow grader. It is a last resort only and is not reached on this machine.
- Quarter scores are in-process estimates; Docker latency was measured on one seed (the interrupted profile).
- C-D9-style tie-breaks in PLANNER=start are not observable; our zero may differ slightly from the judges'.
