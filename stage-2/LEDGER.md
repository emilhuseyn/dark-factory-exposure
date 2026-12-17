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
| S1 | Stage-1 behaviour (lines 1–59) still holds; the stage-1 suite still passes | intro | B | H suite 1, T (stage-1 checks carried forward) | open |
| E1 | `ecosystem` ∈ {plain, wren, heron, crane}, optional on releases, advisories and each scan entry; absent ⇒ `plain`; any other value (including null, non-string, wrong case) → 422 | Ecosystems | B | T:ecosystem-field | open |
| E2 | A package is (ecosystem, name): the same name in two ecosystems is two packages, each with its own releases, advisories and exposures; one deployment may run both | Ecosystems | B | T:two-ecosystems | open |
| E3 | Every record that names a package carries `ecosystem` beside it (release, advisory, deployment packages, exposure, plan upgrade), including `plain` | Ecosystems | B | T:records-carry-ecosystem | open |
| E4 | Deployment `packages` ordered by ecosystem name, then package name (string order) | Ecosystems | B | T:package-order | open |
| E5 | A scan listing the same (ecosystem, package) twice → 422; the same name in two ecosystems is allowed | Ecosystems, §8 | B | T:scan-duplicates | open |
| E6 | `GET /exposures?ecosystem=` filters to that ecosystem; any other value → 422; combines with `deployment_id`, `limit`, `after` | Ecosystems | B | T:exposure-ecosystem-filter | open |
| V1 | Version text is validated in the package's ecosystem (release, range bounds in the advisory's ecosystem, scan entry); invalid or longer than 64 characters → 422 | Versions | B | T:version-grammar-per-ecosystem | open |
| V2 | "Number": decimal, ≤ 9 digits, no leading zero (except crane digit runs, which may have leading zeros, ≤ 9 digits) | Versions | B | T:numbers | open |
| V3 | wren grammar: `N.N.N[-pre][+build]`; identifiers `[0-9A-Za-z-]+` separated by dots; an all-digit pre-release identifier must be a number (no leading zero); build identifiers may have leading zeros; empty identifiers → 422 | wren | B | T:wren-grammar | open |
| V4 | wren order: core numerically; release > pre-release; pre-release identifiers left to right (numeric vs numeric as numbers, alnum vs alnum as strings, numeric NEWER than alnum: `1.0.0-alpha` < `1.0.0-1`); shorter prefix is older; build ignored | wren | B | T:wren-order | open |
| V5 | heron grammar: `[N!]N(.N){0,4}` then at most one of `aN`, `bN`, `rcN`, `.postN`, `.devN` | heron | B | T:heron-grammar | open |
| V6 | heron order: epoch; release padded with zeros (`2.0` = `2.0.0`); suffix `.dev` < `a` < `b` < `rc` < none < `.post`; same kind by number | heron | B | T:heron-order | open |
| V7 | crane grammar: `[N:]upstream[-revision]`; upstream starts with a digit; upstream and revision from `[0-9A-Za-z.+~]`; digit runs ≤ 9 digits, leading zeros allowed; no revision ⇒ revision `0` | crane | B | T:crane-grammar | open |
| V8 | crane order: epoch, upstream, revision; alternating non-digit/digit runs; digit runs numerically (empty = 0); non-digit runs char by char with `~` < end < letters < `.` < `+`, letters as strings | crane | B | T:crane-order | open |
| V9 | "Same version" = neither older; every rule (duplicate release, unknown_release, ranges, newer-than, rule 3 "released") uses it, not text equality | Versions | B | T:same-version | open |
| V10 | Records keep the request's text: release as released, ranges as published, deployment packages and exposure `version` as the latest scan wrote them, upgrade as the plan wrote it | Versions | B | T:spelling-kept | open |
| V11 | Range validation in the ecosystem order: when both bounds set, `introduced` older than `fixed` (same version → 422) | Versions, §3 | B | T:range-validation | open |
| V12 | A rescan with the same version written differently keeps the exposure open (same `opened_day`/`fix_by`) and shows the new text | Versions, §9 | B | T:respelled-scan | open |
| P1 | Slot cost: upgrades of one non-plain package to the same version (any spelling) share one slot across deployments; each plain upgrade costs one slot | Plans | B | T:slot-cost, Q | open |
| P2 | Rule 3: slots used ≤ `slots`; ≤ 1 upgrade per deployment and package | Plans | B | T:plan-rule3, Q | open |
| P3 | Rule 4 counts slots: fewer than `slots` slots used only when no further rule-3 upgrade would close an open exposure | Plans | B | T:plan-rule4, Q | open |
| P4 | Planner beats the stage-2 starting policy on every sampled quarter, audits clean, < 1 s per plan at full volume | Starting policy | B | Q | open |
| P5 | `PLANNER=start` follows the stage-2 starting policy exactly: §14 ranking; target = oldest version that closes the exposure and keeps slots ≤ `slots` (so free riders joining an existing group continue after slots are full); exposures with no such version passed over; walk to the end; upgrade names the release as released | Starting policy | B | Q | open |
| Y1 | `POST /yanks` (feed, Idempotency-Key): ecosystem optional; version must be a released version (same version) else `409 unknown_release`; already yanked → `409 already_yanked`; `200 {"yank": {ecosystem, package, version as released, day}}` | Yanked | B | T:yanks | open |
| Y2 | From the yank on, no plan upgrades to the yanked release (any spelling); a scan may still report it | Yanked | B | T:yank-excluded, Q | open |
| Y3 | Yanks follow day/stale_time, auth (only feed), idempotency and check-order rules | Yanked, §3–§12 | B | T:yanks | open |
| F1 | `POST /freezes` (own team or ops, Idempotency-Key): `{deployment_id, from, until, day}`; `from` ≥ `day`, `until` ≥ `from` else 422; unknown or foreign deployment → 404; `201 {"freeze": {...}}` | Freezes | B | T:freezes | open |
| F2 | On every day from `from` to `until` (inclusive) of any freeze, plans have no upgrade of that deployment | Freezes | B | T:freeze-plan, Q | open |
| F3 | Team callers now make POSTs: their idempotency keys are scoped to the team; feed/scanner/ops cannot see them | Freezes, §12 | B | T:idempotency | open |
| X1 | Export/import includes ecosystems, yanks and freezes; import of the service's own export restores everything | §13 | B | T:export-import | open |
| X2 | `POST /_test/import` accepts a stage-1 service export (stage-1/ revision 8ab80f9): every package `plain`, the quarter continues where it stopped, and responses completed before the export replay exactly as they were (stage-1 shape) | Upgrades | B | T:stage1-import (export from the stage-1 image, import into stage 2) | open |
| X3 | Any other foreign or tampered document → 422, changes nothing | §13 | B | T:export-import | open |
| D1 | `GET /dashboard` 200 HTML without a token; served by the service; loads nothing from any other host (inline or same-origin assets) | Dashboard | B | UI, T:dashboard-static | open |
| D2 | `dashboard-token` input, `dashboard-open` button reading the fleet with that token | Dashboard | B | UI | open |
| D3 | `dashboard-refresh` reads again, keeping token and ecosystem filter | Dashboard | B | UI | open |
| D4 | `dashboard-error` visible with a message when the token is not the ops token (unknown, team, feed, scanner, empty); no fleet part shown then; absent/hidden otherwise | Dashboard | B | UI | open |
| D5 | `summary-day`, `summary-open-exposures`, `summary-overdue`, `summary-exploited-open`, `summary-risk` show the five summary fields as plain decimal integers | Dashboard | B | UI | open |
| D6 | `exposures-ecosystem` select with five options: "" and the four ecosystems; choosing shows the matching exposures | Dashboard | B | UI | open |
| D7 | `exposures` container whose children are the rows: the first 50 of `GET /exposures` in the chosen ecosystem, in order | Dashboard | B | UI | open |
| D8 | Per row: `exposure-{d}/{a}`, `-package` ("heron libz"), `-version`, `-due` (fix_by integer), `-state` (exploited > overdue > open) | Dashboard | B | UI | open |
| D9 | Before a successful open, no `summary-*` or `exposure-*` element is visible; after a failed open none is visible either | Dashboard | B | UI | open |
| D10 | Presentation: coherent, presentation-ready, responsive (narrow and wide viewports), clear loading, empty-list and error states | job (judging) | B | R visual review, UI screenshots | open |
| G1 | Folder `stage-2/` self-contained (Dockerfile, RUN.md, source), no `.git`, LF; built from the stage-1 code | job | B | H isolated, R | open |
| G2 | `stage-2/` holds the stage-2 solution, not a later one | job | B, L | L (stage 3 spec unopened) | open |

## Decisions

- E-D1 Freeze `deployment_id` is a body field, not a path id: an unknown or foreign deployment is a state check (404) after body validation, repeated key and stale_time.
- E-D2 Yank permission: feed only. Freeze: ops, or a team for its own deployments; feed and scanner → 403.
- E-D3 A yank's `version` may be any spelling of a released version; the answer and records name it as released.
- E-D4 Overlapping freezes are allowed; frozen means inside any freeze.
- E-D5 Responses replayed for requests completed before a stage-1 export keep their stage-1 bytes (no `ecosystem`); new reads show `ecosystem: "plain"`.
- E-D6 The dashboard error shows for any token that is not the current ops token, including 401 and 403 answers and an empty token. A network failure also shows an error state.
- E-D7 Releasing a version that is the same as an already released one (any spelling) → `409 already_released`; a release of a yanked version is still `already_released`.

## Bad results caught

- Lead error in ledger V4 (said numeric < alnum, the spec says a numeric identifier is newer than an alphanumeric one): caught by the tester before any code was written, fixed in the ledger.
