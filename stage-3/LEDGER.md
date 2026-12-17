# Stage 3 requirements ledger

Source: `challenges/exposure/spec/stage-3.md`. Every stage-1 line (`stage-1/LEDGER.md`,
1–59, D1–D9) and stage-2 line (`stage-2/LEDGER.md`: S1, E, V, P, Y, F, X, D, G, R2–R16,
E-D1–E-D8) continues to apply, with rule 3 extended and rule 4 replaced as below.
Seats: B builder, T tester, R reviewer. Evidence: `T:` tester check in `stage-3/tests/`,
`H` harness (suites 1, 2 and 3), `Q` world_3 quarters for each profile (standard, shared,
staggered), `R` review / code reading.

## Ledger

| # | Requirement | Section | Seat | Evidence | Status |
|---|---|---|---|---|---|
| S2 | Stage-1 and stage-2 behaviour still holds; suites 1 and 2 still pass; the dashboard still works | intro | B | H, T (carried-forward checks) | open |
| Q1 | A release may carry `requires`: a list of 0–10 entries `{"package", "range": {"introduced", "fixed"}}`; anything else (not a list, 11 entries, missing or unknown fields, bad package name, bad range) → 422 | Requirements | B | T:requires-validation | open |
| Q2 | Each requirement names a package of the release's ecosystem (the entry has no `ecosystem` field), other than the release's own package, at most once per release; own package or a repeat → 422 | Requirements | B | T:requires-validation | open |
| Q3 | Range bounds are versions of the ecosystem, validated and ordered as in "Versions" (introduced older than fixed when both are set; same version → 422) | Requirements | B | T:requires-validation | open |
| Q4 | The required package need not have a release yet | Requirements | B | T:requires-unreleased | open |
| Q5 | The release record (201 answer, and anywhere a release is shown) always carries `requires`, `[]` when absent; ranges as published | Requirements | B | T:release-record | open |
| Q6 | A package requires another on a deployment when the release of the version it runs (same version, any spelling) lists it; the requirement holds when the deployment runs the required package at a version inside the range; not running it means it does not hold | Requirements | B | T:holds | open |
| T1 | A package a deployment runs is top-level when no other package the deployment runs requires it | Top-level | B | T:via | open |
| T2 | Every exposure has `via`: the top-level packages from which the exposure's package is reachable along requirements between running packages (itself when top-level); names only, in package order, no repeats; `[]` when none reaches it (for example a requirement cycle with no top) | Top-level | B | T:via (chains, diamonds, cycles, self) | open |
| T3 | `via` follows rescans and releases: it reflects the running versions' requirements at the moment shown | Top-level | B | T:via-changes, Q audit | open |
| PL1 | Rule 3 gains: after a deployment's upgrades in the plan are carried out together, every requirement OF an upgraded package holds and every requirement ON an upgraded package holds (requirements between untouched packages are not judged) | Plans | B | T:plan-rule3-requires, Q | open |
| PL2 | Rule 4 replaced: a plan takes fewer than `slots` slots only when no set of upgrades of one deployment that rule 3 allows to be added together (slot cost included) would close an open exposure | Plans | B | T:plan-rule4-sets (the spec's libz/api/worker example), Q | open |
| PL3 | A deployment's upgrades on one day are carried out together (rule 3 is judged on the whole set) | Plans | B | T:plan-rule3-requires | open |
| PL4 | Slot sharing (stage 2) still applies to sets: upgrades of one non-plain package to the same version share a slot across deployments | Plans | B | T:slot-cost, Q | open |
| PL5 | Planner beats the stage-3 starting policy on every profile (standard, shared, staggered), audits clean (including past reads), and every plan answers < 1 s at full volume | Starting policy | B | Q (3 profiles × seeds + largest) | open |
| PL6 | `PLANNER=start` follows the stage-3 starting policy exactly: §14 ranking; an upgrade only when rule 3 allows it; target = oldest closer rule 3 allows; exposures with none passed over; walk again after each add; when a walk adds nothing, take the first exposure some rule-3 set of its deployment closes, add such a set with the fewest upgrades, and walk again; stop when none | Starting policy | B | Q | open |
| A1 | `GET /exposures`, `GET /summary` and `GET /deployments/{id}` accept `as_of`: an integer from 0 to the highest accepted day; anything else (negative, above highest, non-integer text, empty) → 422; checked after `limit` and `after` (and after a path 404) | Reading the past | B | T:as-of-validation | open |
| A2 | `as_of` shows the fleet at the end of that day, after every request with `day` ≤ as_of and nothing later | Reading the past | B | T:as-of, Q audit (`past`) | open |
| A3 | Exposures as_of: those open at the end of that day, with the `version` and `via` they had then; `exploited` = exploited_day ≤ as_of; `overdue` = as_of > fix_by; every other parameter (deployment_id, ecosystem, limit, after, team scoping) applies | Reading the past | B | T:as-of-exposures | open |
| A4 | Summary as_of: `day` = as_of; counts and risk from those exposures with weights on that day (criticality then, exploited by then, overdue then) | Reading the past | B | T:as-of-summary | open |
| A5 | Deployment as_of: criticality and windows then, packages of the latest scan up to that day, that scan's day as `last_scan_day` (`null` when none) | Reading the past | B | T:as-of-deployment | open |
| A6 | Reads of the past stay correct across restarts, export/import and the whole quarter, and answer < 1 s at full volume for any day | Reading the past, §2 | B | T:as-of-durable, T:load, Q | open |
| X4 | `POST /_test/import` also accepts a stage-2 export (stage-2/ at 95630f4): releases require nothing, ecosystems kept, the quarter continues, earlier responses replay byte for byte; stage-1 exports stay accepted | Upgrades | B | T:stage2-import, T:stage1-import | open |
| X5 | After an import of an older-stage document, `as_of` below the highest day the document records → 422 | Upgrades | B | T:stage2-import | open |
| X6 | The stage-3 export carries requirements and history, so its own import keeps `via` and every `as_of` read | §13 | B | T:export-import | open |
| G3 | Folder `stage-3/` self-contained, no `.git`, LF; built from the stage-2 code; holds the stage-3 solution and nothing of a later stage | job | B, L | H isolated, R | open |

## Decisions

- C-D1 `requires` entries carry exactly `package` and `range`. An `ecosystem` field inside an entry → 422 (the requirement is always in the release's ecosystem).
- C-D2 `requires: null` → 422. Omitting `requires` = `[]`.
- C-D3 A release that is the same version as one already released (any spelling) is still `409 already_released`, whatever its `requires`.
- C-D4 `via` is computed from the running packages' releases as known now. Releases are immutable, so `via` changes only when what runs changes.
- C-D5 `as_of` with a value above the highest accepted day → 422. `as_of` equal to the highest day returns the same as no `as_of`.
- C-D6 Validation order for `GET /exposures`: token, permission, `deployment_id` existence (404), `ecosystem`, `limit`, `after`, then `as_of`. For `GET /deployments/{id}`: path 404 before `as_of` 422.
- C-D7 After an import of a stage-1 document, the same `as_of` floor (the document's highest day) applies as for stage 2.
- C-D8 Requirements from releases count only for the release the deployment runs (same version). A deployment running an unreleased version cannot happen (scans reject it).

## Bad results caught

(none yet)
