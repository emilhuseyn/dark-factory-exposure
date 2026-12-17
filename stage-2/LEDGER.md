# Stage 2 requirements ledger

Source: `challenges/exposure/spec/stage-2.md`. The stage-1 spec and every stage-1 ledger line
(`stage-1/LEDGER.md`, lines 1–59, D1–D9) continue to apply, read with "package" meaning
"package in its ecosystem" and versions compared in the package's ecosystem.
Seats: B builder, T tester, R reviewer. Evidence: `T:` tester check in `stage-2/tests/`,
`H` harness (suites 1 and 2), `Q` world_2 quarter estimate, `R` review/code reading,
`UI` browser check of the dashboard.

## Ledger

| # | Requirement | Section | Seat | Evidence | Status |
|---|---|---|---|---|---|
| S1 | Stage-1 behaviour (lines 1–59) still holds; the stage-1 suite still passes | intro | B | H suite 1, T (stage-1 checks carried forward) | met (647ae22) |
| E1 | `ecosystem` ∈ {plain, wren, heron, crane}, optional on releases, advisories and each scan entry; absent ⇒ `plain`; any other value (including null, non-string, wrong case) → 422 | Ecosystems | B | T:ecosystem-field | met (647ae22) |
| E2 | A package is (ecosystem, name): the same name in two ecosystems is two packages, each with its own releases, advisories and exposures; one deployment may run both | Ecosystems | B | T:two-ecosystems | met (647ae22) |
| E3 | Every record that names a package carries `ecosystem` beside it (release, advisory, deployment packages, exposure, plan upgrade), including `plain` | Ecosystems | B | T:records-carry-ecosystem | met (647ae22) |
| E4 | Deployment `packages` ordered by ecosystem name, then package name (string order) | Ecosystems | B | T:package-order | met (647ae22) |
| E5 | A scan listing the same (ecosystem, package) twice → 422; the same name in two ecosystems is allowed | Ecosystems, §8 | B | T:scan-duplicates | met (647ae22) |
| E6 | `GET /exposures?ecosystem=` filters to that ecosystem; any other value → 422; combines with `deployment_id`, `limit`, `after` | Ecosystems | B | T:exposure-ecosystem-filter | met (647ae22) |
| V1 | Version text is validated in the package's ecosystem (release, range bounds in the advisory's ecosystem, scan entry); invalid or longer than 64 characters → 422 | Versions | B | T:version-grammar-per-ecosystem | met (647ae22) |
| V2 | "Number": decimal, ≤ 9 digits, no leading zero (except crane digit runs, which may have leading zeros, ≤ 9 digits) | Versions | B | T:numbers | met (647ae22) |
| V3 | wren grammar: `N.N.N[-pre][+build]`; identifiers `[0-9A-Za-z-]+` separated by dots; an all-digit pre-release identifier must be a number (no leading zero); build identifiers may have leading zeros; empty identifiers → 422 | wren | B | T:wren-grammar | met (647ae22) |
| V4 | wren order: core numerically; release > pre-release; pre-release identifiers left to right (numeric vs numeric as numbers, alnum vs alnum as strings, numeric NEWER than alnum: `1.0.0-alpha` < `1.0.0-1`); shorter prefix is older; build ignored | wren | B | T:wren-order | met (647ae22) |
| V5 | heron grammar: `[N!]N(.N){0,4}` then at most one of `aN`, `bN`, `rcN`, `.postN`, `.devN` | heron | B | T:heron-grammar | met (647ae22) |
| V6 | heron order: epoch; release padded with zeros (`2.0` = `2.0.0`); suffix `.dev` < `a` < `b` < `rc` < none < `.post`; same kind by number | heron | B | T:heron-order | met (647ae22) |
| V7 | crane grammar: `[N:]upstream[-revision]`; upstream starts with a digit; upstream and revision from `[0-9A-Za-z.+~]`; digit runs ≤ 9 digits, leading zeros allowed; no revision ⇒ revision `0` | crane | B | T:crane-grammar | met (647ae22) |
| V8 | crane order: epoch, upstream, revision; alternating non-digit/digit runs; digit runs numerically (empty = 0); non-digit runs char by char with `~` < end < letters < `.` < `+`, letters as strings | crane | B | T:crane-order | met (647ae22) |
| V9 | "Same version" = neither older; every rule (duplicate release, unknown_release, ranges, newer-than, rule 3 "released") uses it, not text equality | Versions | B | T:same-version | met (647ae22) |
| V10 | Records keep the request's text: release as released, ranges as published, deployment packages and exposure `version` as the latest scan wrote them, upgrade as the plan wrote it | Versions | B | T:spelling-kept | met (647ae22) |
| V11 | Range validation in the ecosystem order: when both bounds set, `introduced` older than `fixed` (same version → 422) | Versions, §3 | B | T:range-validation | met (647ae22) |
| V12 | A rescan with the same version written differently keeps the exposure open (same `opened_day`/`fix_by`) and shows the new text | Versions, §9 | B | T:respelled-scan | met (647ae22) |
| P1 | Slot cost: upgrades of one non-plain package to the same version (any spelling) share one slot across deployments; each plain upgrade costs one slot | Plans | B | T:slot-cost, Q | met (647ae22) |
| P2 | Rule 3: slots used ≤ `slots`; ≤ 1 upgrade per deployment and package | Plans | B | T:plan-rule3, Q | met (647ae22) |
| P3 | Rule 4 counts slots: fewer than `slots` slots used only when no further rule-3 upgrade would close an open exposure | Plans | B | T:plan-rule4, Q | met (647ae22) |
| P4 | Planner beats the stage-2 starting policy on every sampled quarter, audits clean, < 1 s per plan at full volume | Starting policy | B | Q | met (647ae22) |
| P5 | `PLANNER=start` follows the stage-2 starting policy exactly: §14 ranking; target = oldest version that closes the exposure and keeps slots ≤ `slots` (so free riders joining an existing group continue after slots are full); exposures with no such version passed over; walk to the end; upgrade names the release as released | Starting policy | B | Q | met (647ae22) |
| Y1 | `POST /yanks` (feed, Idempotency-Key): ecosystem optional; version must be a released version (same version) else `409 unknown_release`; already yanked → `409 already_yanked`; `200 {"yank": {ecosystem, package, version as released, day}}` | Yanked | B | T:yanks | met (647ae22) |
| Y2 | From the yank on, no plan upgrades to the yanked release (any spelling); a scan may still report it | Yanked | B | T:yank-excluded, Q | met (647ae22) |
| Y3 | Yanks follow day/stale_time, auth (only feed), idempotency and check-order rules | Yanked, §3–§12 | B | T:yanks | met (647ae22) |
| F1 | `POST /freezes` (own team or ops, Idempotency-Key): `{deployment_id, from, until, day}`; `from` ≥ `day`, `until` ≥ `from` else 422; unknown or foreign deployment → 404; `201 {"freeze": {...}}` | Freezes | B | T:freezes | met (647ae22) |
| F2 | On every day from `from` to `until` (inclusive) of any freeze, plans have no upgrade of that deployment | Freezes | B | T:freeze-plan, Q | met (647ae22) |
| F3 | Team callers now make POSTs: their idempotency keys are scoped to the team; feed/scanner/ops cannot see them | Freezes, §12 | B | T:idempotency | met (647ae22) |
| X1 | Export/import includes ecosystems, yanks and freezes; import of the service's own export restores everything | §13 | B | T:export-import | met (647ae22) |
| X2 | `POST /_test/import` accepts a stage-1 service export (stage-1/ revision 8ab80f9): every package `plain`, the quarter continues where it stopped, and responses completed before the export replay exactly as they were (stage-1 shape) | Upgrades | B | T:stage1-import (export from the stage-1 image, import into stage 2) | met (647ae22) |
| X3 | Any other foreign or tampered document → 422, changes nothing | §13 | B | T:export-import | met (647ae22) |
| D1 | `GET /dashboard` 200 HTML without a token; served by the service; loads nothing from any other host (inline or same-origin assets) | Dashboard | B | UI, T:dashboard-static | met (647ae22) |
| D2 | `dashboard-token` input, `dashboard-open` button reading the fleet with that token | Dashboard | B | UI | met (647ae22) |
| D3 | `dashboard-refresh` reads again, keeping token and ecosystem filter | Dashboard | B | UI | met (647ae22) |
| D4 | `dashboard-error` visible with a message when the token is not the ops token (unknown, team, feed, scanner, empty); no fleet part shown then; absent/hidden otherwise | Dashboard | B | UI | met (647ae22) |
| D5 | `summary-day`, `summary-open-exposures`, `summary-overdue`, `summary-exploited-open`, `summary-risk` show the five summary fields as plain decimal integers | Dashboard | B | UI | met (647ae22) |
| D6 | `exposures-ecosystem` select with five options: "" and the four ecosystems; choosing shows the matching exposures | Dashboard | B | UI | met (647ae22) |
| D7 | `exposures` container whose children are the rows: the first 50 of `GET /exposures` in the chosen ecosystem, in order | Dashboard | B | UI | met (647ae22) |
| D8 | Per row: `exposure-{d}/{a}`, `-package` ("heron libz"), `-version`, `-due` (fix_by integer), `-state` (exploited > overdue > open) | Dashboard | B | UI | met (647ae22) |
| D9 | Before a successful open, no `summary-*` or `exposure-*` element is visible; after a failed open none is visible either | Dashboard | B | UI | met (647ae22) |
| D10 | Presentation: coherent, presentation-ready, responsive (narrow and wide viewports), clear loading, empty-list and error states | job (judging) | B | R visual review, UI screenshots | met (647ae22) |
| G1 | Folder `stage-2/` self-contained (Dockerfile, RUN.md, source), no `.git`, LF; built from the stage-1 code | job | B | H isolated, R | met (647ae22) |
| G2 | `stage-2/` holds the stage-2 solution, not a later one | job | B, L | L (stage 3 spec unopened) | met (647ae22) |

## Decisions

- E-D1 Freeze `deployment_id` is a body field, not a path id: an unknown or foreign deployment is a state check (404) after body validation, repeated key and stale_time.
- E-D2 Yank permission: feed only. Freeze: ops, or a team for its own deployments; feed and scanner → 403.
- E-D3 A yank's `version` may be any spelling of a released version; the answer and records name it as released.
- E-D4 Overlapping freezes are allowed; frozen means inside any freeze.
- E-D5 Responses replayed for requests completed before a stage-1 export keep their stage-1 bytes (no `ecosystem`); new reads show `ecosystem: "plain"`.
- E-D6 The dashboard error shows for any token that is not the current ops token, including 401 and 403 answers and an empty token. A network failure also shows an error state.
- E-D7 Releasing a version that is the same as an already released one (any spelling) → `409 already_released`; a release of a yanked version is still `already_released`.
- E-D8 Durability: each journal record is written to the kernel (one write) before the reply, and fsynced by a background thread within about 20 ms; reset and import fsync before answering. Reason: §2 names a container restart that gives the process no chance to shut down. The kernel page cache survives a process kill and a container restart, while an fsync per reply measured 0.3–1.0 s stalls under Docker on this machine, which risks the 1 s limit that zeroes a quarter. Accepted risk: a host crash may lose the last ~20 ms (outside the spec's failure model).

## Bad results caught

- Lead error in ledger V4 (said numeric < alnum, the spec says a numeric identifier is newer than an alphanumeric one): caught by the tester before any code was written, fixed in the ledger.

## Reviewer sharpenings (binding, added after the ledger challenge)

- R2 (V3) An all-digit wren pre-release identifier with a leading zero or more than 9 digits → 422. Build identifiers have no such limit (`1.0.0+007` is valid). Empty identifiers (`1.0.0-`, `1.0.0-a..b`, `1.0.0+`) → 422. A lone `-` is a valid alphanumeric identifier. Versions are ASCII only and at most 64 characters.
- R3 (V5/V6) A heron release has 1–5 numbers; six → 422. A suffix without a number, two suffixes, or uppercase (`RC1`) → 422. Order: `2.0.dev0` < `2.0a0` < `2.0b0` < `2.0rc0` < `2.0` < `2.0.post0` < `2.0.1`. `0!2.0` = `2.0` = `2.0.0`.
- R4 (V7/V8) A crane epoch is a number, so `01:1.2` → 422. Digit runs elsewhere may have leading zeros (`1.02` = `1.2`). A 10-digit run → 422. A revision may start with a non-digit (`1.0-a`). `1.0-` and `-1` → 422. Order: `1.2~rc1` < `1.2` < `1.2a` < `1.2.1` < `1.2+x`. `1.2` = `1.2-0` = `0:1.2`. Letters compare as strings (`B` < `a`).
- R5 (V9) A duplicate release in another spelling → `already_released`. `unknown_release` in scans and yanks accepts any spelling of a released version. A deployment running heron `2.0.0` while `2.0` is released is not a candidate for an upgrade to `2.0`.
- R6 (V12) A rescan with a new spelling shows the new text in the deployment and its exposures, with `opened_day` and `fix_by` unchanged. An exposure's `version` follows a rescan to another version inside the range.
- R7 (E6) The ecosystem filter is applied before paging (`has_more` and `after` refer to the filtered list). `?ecosystem=` (empty) → 422. Unknown query parameters are still ignored.
- R8 (P1/P3) The slot group key is (ecosystem, package, same version), not the text. Once the slots are used up, free riders joining an existing group remain allowed. Rule 4 binds only while slots remain. A plain upgrade always costs one slot.
- R9 (Y1) A yank answers 200 with `{"yank": {...}}`. Unknown fields → 422. `unknown_release` and `already_yanked` come after stale_time. A different spelling of an already yanked version → `already_yanked`.
- R10 (F1) A freeze with `from` < day, `until` < from, a non-integer or a boolean → 422. `from` == day and `until` == from are valid. A team that is not the owner → 404, never 403. Feed and scanner → 403. Recorded 404/409 refusals replay. Frozen deployments are exempt from rule 4.
- R11 (D7/D4) The `exposures` container holds only row elements: no header row, empty-state text, "more" note or spinner inside it. `dashboard-error` is absent or hidden before the first open and after a success, shown after any failure (401/403/404/500/network), and cleared by a later success.
- R12 (D3/D6) `exposures-ecosystem` and `dashboard-refresh` are visible and enabled from the start. The option values are exactly "", plain, wren, heron, crane. "" means no ecosystem parameter is sent (an empty parameter → 422 per R7). `-package` is exactly "<ecosystem> <package>", also for plain. `-due` is digits only. Rows keep the response order. A slow earlier response never overwrites a later one.
- R13 (D9) A failed open after a successful one removes the old fleet from view. The token input is a text-like field and the token is never stored. Nothing loads from another host (fonts, CDN). `GET /dashboard` needs no Authorization. Integers render with no locale formatting.
- R14 (X2) A stage-1 export (stage-1 format, salt and digest) stays accepted next to the stage-2 format. A tampered stage-1 document → 422. Every recorded stage-1 response, refusals included, replays byte for byte. New requests after the import are answered in stage-2 shape.
- R15 (P4) Plans stay under 1 s at full volume with all four ecosystems, yanks and freezes. A dashboard filter that matches few exposures stays fast (no full scan per request).
- R16 (build hint) Differentially fuzz the version parser and comparator against `world_2.order` as a dev check only. The service never imports it.
- Tester found a defect in 4c7a356: a version given as a JSON list or object (release, range bound, scan entry, yank) answered 500 instead of 422 (TypeError: unhashable type in the cached parser). This also broke stage-1 line 13. Routed to the builder unchanged; the reviewer withdrew ACCEPT and rejected 4c7a356. Fixed in 647ae22 (type check before the cached parser); closed by the tester (704/704 incl. a list/object sweep of every body field) and the reviewer (diff read, sweep, probes).

## Stage 2 evidence on 647ae22dc3fab1262cc8e91b1a411e70a43a229f

The service code is final at 647ae22. Later commits touch only `tests/` and this file.

- Reviewer ACCEPT 647ae22 (after REJECT of 4c7a356): isolated harness C:/df-run/checks/s2-review-2, suite 1 8/8, suite 2 12/12 including the browser dashboard check, stage 3 fails as it should. Own differential fuzz of the version parser and comparator against world_2.order: 560,000 checks, 0 differences. About 44 API probes, X2 byte-for-byte replay, kill -9 probe. Code read of E-D8 durability. Dashboard screenshots in 5 states at 375 and 1280 px (C:/df-run/reviewer/shots-s2/).
- Tester (checks at ff098af, outputs C:/df-run/checks/t-s2-1/): functional 704/704 (all ledger lines, D1–D10 in a real browser, wrong-type sweep of every body field), docker 9/9, X2 + load + small quarters 19/19.
- Quarter scores vs PLANNER=start (world_2, same planner on 4c7a356): seed 1 55.7, 2 56.7, 3 64.0, 4 72.6, 5 63.1, largest-2 64.2, largest-3 62.8 (mean 62.7). Slowest response 0.091 s; every audit clean.

## Known gaps

- Line 59 / E-D8: write-before-reply and the torn tail are covered by the reviewer's code reading plus the kill -9 checks. A host crash may lose the last ~20 ms (accepted, outside the spec's failure model).
- D10 presentation is judged by the reviewer's screenshots; code checks cover only overflow, viewport and title.
- Non-blocking: the dashboard renders integers with String(number), which loses precision above 2^53. Not reachable at this data volume.
- Process: the builder committed 647ae22 on the tester's all-clear before the lead's. The tester's images were already built from 4c7a356, so no evidence was affected.
