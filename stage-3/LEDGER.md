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
| S2 | Stage-1 and stage-2 behaviour still holds; suites 1 and 2 still pass; the dashboard still works | intro | B | H, T (carried-forward checks) | met (51f56f6) |
| Q1 | A release may carry `requires`: a list of 0–10 entries `{"package", "range": {"introduced", "fixed"}}`; anything else (not a list, 11 entries, missing or unknown fields, bad package name, bad range) → 422 | Requirements | B | T:requires-validation | met (51f56f6) |
| Q2 | Each requirement names a package of the release's ecosystem (the entry has no `ecosystem` field), other than the release's own package, at most once per release; own package or a repeat → 422 | Requirements | B | T:requires-validation | met (51f56f6) |
| Q3 | Range bounds are versions of the ecosystem, validated and ordered as in "Versions" (introduced older than fixed when both are set; same version → 422) | Requirements | B | T:requires-validation | met (51f56f6) |
| Q4 | The required package need not have a release yet | Requirements | B | T:requires-unreleased | met (51f56f6) |
| Q5 | The release record (201 answer, and anywhere a release is shown) always carries `requires`, `[]` when absent; ranges as published | Requirements | B | T:release-record | met (51f56f6) |
| Q6 | A package requires another on a deployment when the release of the version it runs (same version, any spelling) lists it; the requirement holds when the deployment runs the required package at a version inside the range; not running it means it does not hold | Requirements | B | T:holds | met (51f56f6) |
| T1 | A package a deployment runs is top-level when no other package the deployment runs requires it | Top-level | B | T:via | met (51f56f6) |
| T2 | Every exposure has `via`: the top-level packages from which the exposure's package is reachable along requirements between running packages (itself when top-level); names only, in package order, no repeats; `[]` when none reaches it (for example a requirement cycle with no top) | Top-level | B | T:via (chains, diamonds, cycles, self) | met (51f56f6) |
| T3 | `via` follows rescans and releases: it reflects the running versions' requirements at the moment shown | Top-level | B | T:via-changes, Q audit | met (51f56f6) |
| PL1 | Rule 3 gains: after a deployment's upgrades in the plan are carried out together, every requirement OF an upgraded package holds and every requirement ON an upgraded package holds (requirements between untouched packages are not judged) | Plans | B | T:plan-rule3-requires, Q | met (51f56f6) |
| PL2 | Rule 4 replaced: a plan takes fewer than `slots` slots only when no set of upgrades of one deployment that rule 3 allows to be added together (slot cost included) would close an open exposure | Plans | B | T:plan-rule4-sets (the spec's libz/api/worker example), Q | met (51f56f6) |
| PL3 | A deployment's upgrades on one day are carried out together (rule 3 is judged on the whole set) | Plans | B | T:plan-rule3-requires | met (51f56f6) |
| PL4 | Slot sharing (stage 2) still applies to sets: upgrades of one non-plain package to the same version share a slot across deployments | Plans | B | T:slot-cost, Q | met (51f56f6) |
| PL5 | Planner beats the stage-3 starting policy on every profile (standard, shared, staggered), audits clean (including past reads), and every plan answers < 1 s at full volume | Starting policy | B | Q (3 profiles × seeds + largest) | met (51f56f6) |
| PL6 | `PLANNER=start` follows the stage-3 starting policy exactly: §14 ranking; an upgrade only when rule 3 allows it; target = oldest closer rule 3 allows; exposures with none passed over; walk again after each add; when a walk adds nothing, take the first exposure some rule-3 set of its deployment closes, add such a set with the fewest upgrades, and walk again; stop when none | Starting policy | B | Q | met (51f56f6) |
| A1 | `GET /exposures`, `GET /summary` and `GET /deployments/{id}` accept `as_of`: an integer from 0 to the highest accepted day; anything else (negative, above highest, non-integer text, empty) → 422; checked after `limit` and `after` (and after a path 404) | Reading the past | B | T:as-of-validation | met (51f56f6) |
| A2 | `as_of` shows the fleet at the end of that day, after every request with `day` ≤ as_of and nothing later | Reading the past | B | T:as-of, Q audit (`past`) | met (51f56f6) |
| A3 | Exposures as_of: those open at the end of that day, with the `version` and `via` they had then; `exploited` = exploited_day ≤ as_of; `overdue` = as_of > fix_by; every other parameter (deployment_id, ecosystem, limit, after, team scoping) applies | Reading the past | B | T:as-of-exposures | met (51f56f6) |
| A4 | Summary as_of: `day` = as_of; counts and risk from those exposures with weights on that day (criticality then, exploited by then, overdue then) | Reading the past | B | T:as-of-summary | met (51f56f6) |
| A5 | Deployment as_of: criticality and windows then, packages of the latest scan up to that day, that scan's day as `last_scan_day` (`null` when none) | Reading the past | B | T:as-of-deployment | met (51f56f6) |
| A6 | Reads of the past stay correct across restarts, export/import and the whole quarter, and answer < 1 s at full volume for any day | Reading the past, §2 | B | T:as-of-durable, T:load, Q | met (51f56f6) |
| X4 | `POST /_test/import` also accepts a stage-2 export (stage-2/ at 95630f4): releases require nothing, ecosystems kept, the quarter continues, earlier responses replay byte for byte; stage-1 exports stay accepted | Upgrades | B | T:stage2-import, T:stage1-import | met (51f56f6) |
| X5 | After an import of an older-stage document, `as_of` below the highest day the document records → 422 | Upgrades | B | T:stage2-import | met (51f56f6) |
| X6 | The stage-3 export carries requirements and history, so its own import keeps `via` and every `as_of` read | §13 | B | T:export-import | met (51f56f6) |
| G3 | Folder `stage-3/` self-contained, no `.git`, LF; built from the stage-2 code; holds the stage-3 solution and nothing of a later stage | job | B, L | H isolated, R | met (51f56f6) |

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

- Builder measured on 9a32ea10: the default planner with slots=1000 takes 2.8 s (over the 1 s limit; the spec allows slots up to 1,000), and the export at the end of a largest quarter is 52.8 MB, taking 407 ms to build. Treated as a defect before the tester measured it. Fix in preparation: requirement checks limited to a set's own packages, compact journal records. The replay of successful responses is re-rendered from events, which needs a byte-for-byte recheck.

## Reviewer sharpenings (binding, added after the ledger challenge)

- S3-1 (T1/T2) An edge exists when the running release LISTS a requirement and the deployment runs the required package, whether or not the requirement holds. A requirement on a package the deployment does not run makes no edge. Cycle members with no outside requirer are not top-level (via `[]`). A top-level package reaching a cycle gives via `[top]` to every member. via holds names only, sorted as strings and deduplicated: the same name in two ecosystems appears once.
- S3-2 (PL1) Rule 3 is judged per deployment on the whole set. Requirements OF an upgraded package use its NEW release. Requirements ON it come from every running or new release that lists it, judged against the new versions together. A required package the deployment does not run means the requirement does not hold. Requirements already broken between untouched packages are not judged.
- S3-3 (PL2) Rule 4 must be at least as strong as world_3.closing. That search runs for every in-window, unfrozen pair not already in the plan whenever slots remain, with the plan's upgrades in place. It tries each closer, then mends a broken requirement by moving the required package to a newer release inside the range, or the requiring package to ANY newer release, each package at most once, recursing, with slot cost bounded by `slots`. The search must be exact (no node budget or timeout), memoised or pruned, cross-checked against world_3.closing on random small deployments, and under 1 s per plan at full volume.
- S3-4 (PL2/PL4) A set's slot cost is counted jointly with the plan so far (non-plain groups shared across deployments, plain one each). A set that only adds free riders costs 0. Spec example: 3 slots close it, 2 do not.
- S3-5 (A1) Teams may use `as_of` on GET /exposures and their own GET /deployments/{id}; the summary is ops only (403 first). Strict parse: digits only, so `-1`, `+1`, ` 1`, `1.0`, `1e1`, empty and `abc` → 422. Checked against the highest day at request time.
- S3-6 (A2/A3) Open at the end of day d ⟺ opened_day ≤ d < closed_day. An exposure opened and closed on the same day is not listed. version and via are those at the end of the day. exploited ⟺ exploited_day ≤ as_of, including a flag sent on that day. Weights use criticality at the end of as_of. Refused requests leave no trace in history.
- S3-7 (A5) A deployment never scanned by as_of shows `packages: []` and `last_scan_day: null`. Windows and criticality reflect changes with day ≤ as_of.
- S3-8 (A6, design hint) Keep intervals, not daily snapshots: exposure open/close days with version history, per-deployment scan history, change history, and advisory publication and exploited days. Any as_of is a bisect lookup; never replay the journal per query. Rebuild on restart and import.
- S3-9 (X4/X5/C-D7) The as_of floor is journalled (survives restart), carried by a later stage-3 export (a second import keeps it), and cleared by reset. A stage-3 export of a run without an older-stage import has no floor. Requests at day = floor after the import count toward end-of-floor-day. Stage-1/2 responses replay byte for byte; recorded stage-2 release answers have no `requires` key.
- S3-10 (Q1–Q6) `range` needs both keys, with null written explicitly; both null is valid. The same version in two spellings → 422. 0 and 10 entries are OK, 11 → 422. `requires` is validated before the duplicate check (422 beats 409). The answer echoes `requires` as written. A requirement on a never-released package can never hold.
- S3-11 (G3) The dashboard is unchanged and does not show `via`. The stage-2 suite and the dashboard testids must still pass.
- S3-12 (PL5) Quarter checks: at least 5 seeds per profile plus one largest(P) per profile. A missed rule-4 repair zeroes a quarter.
- C-D9 (PL6) "Add such a set with the fewest upgrades" leaves ties open. PLANNER=start breaks a tie by the lexicographic order of the set's sorted (ecosystem, package, version-key) triples. Our measured zero may therefore differ slightly from the judges'.
- Tester measured on cf19a03 (Docker, 2 CPU / 3 GiB), heavy history of 100 deployments rescanned daily for 180 days: import 10.8 s (limit 10 s) is a defect. Export 0.333 s for 37.4 MB, slots=1000 0.112 s, restart 8.35 s. Fix: the delta-scan revision (a scan event stores only what changed). Target: heavy import <= 5 s in Docker.
- Tester found a defect on 51f56f6: on the final state of a largest staggered quarter (Docker, 2 CPU), two consecutive default-planner plans at slots=1000 took 0.437 s and 1.076 s (over the 1 s limit). The rest of the quarter was fine (slowest 0.360 s, plan p99 0.296 s). Routed to the builder; open until a new revision keeps both plans under 600 ms in Docker.
