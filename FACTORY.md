# FACTORY.md

A four-seat software factory in one Band Desktop room. It takes one dispatched job, such
as a staged specification, and delivers it without a human in the loop. The seats are
Lead, Builder, Tester and Reviewer. In the submitted run it built all four stages of the
exposure track from one dispatch.

## 1. Seats

| Seat | Harness | Model | Effort | Owns | Commits |
|---|---|---|---|---|---|
| Lead | Claude Code | claude-opus-5-5 | high | The plan, the requirements ledger, handoffs, stage gates, the final report. Writes no product code | ledgers |
| Builder | Claude Code | claude-opus-5-5 | high | The implementation: one scoped item at a time, handed off with its revision hash | service code |
| Tester | Claude Code | claude-sonnet-5-5 | high | Black-box checks written from the requirements before reading the code; runs the shipped simulator and scorer | `tests/` |
| Reviewer | Claude Code | claude-sonnet-5-5 | high | The independent gate: ACCEPT or REJECT on a named revision, after a clean build in the stricter isolated mode | nothing (verdicts in the room) |

Each seat's mandate is in `mandates/<seat>.md`. It is loaded as the seat's Band owner
instructions (`band agent instructions set`). The mandates name no endpoint, field or
error code. The track lives only in the dispatch.

**Why these models.** Coordination and implementation decide whether the band gets
through a stage at all, so Lead and Builder run the strongest model. Testing and review are
many shorter runs against a written contract, so they run Sonnet, which costs less per
token. All seats run at effort high.

## 2. How the work flows

1. **Dispatch.** The operator posts one message to @Lead: the workspace paths, the track,
   where the specs are, the stage rules, how the result is judged and how to run the
   harness on this machine (`factory/dispatch.md`). In the submitted run this is the only
   human input.
2. **Ledger first.** For each stage, the lead reads the whole spec and writes
   `stage-N/LEDGER.md`: every testable statement, its source section, the seat that
   delivers it and the evidence that will show it is met. The reviewer challenges the
   ledger before any code is written ("reviewer sharpenings"). Their binding additions go
   into the ledger.
3. **Parallel work.** The builder copies the previous stage folder forward (no `.git`
   inside) and widens it. At the same time the tester writes black-box checks from the
   ledger, without reading the builder's code. Every handoff in the room carries the
   whole task: pasted requirements, ledger lines, absolute paths and what "done" means.
4. **Gate.** A stage is final only when all of these hold on the same revision:
   - the reviewer has posted ACCEPT for that named revision;
   - the tester has reported its own checks on that revision;
   - every ledger line has evidence or is recorded as a known gap;
   - the shipped checks of this stage and every earlier stage pass, in isolated mode
     (no outbound network, 2 vCPU, 3 GiB, as the graders run it).
5. **Next stage.** Only then does the lead open the next spec. A finished folder is never
   edited again.
6. **Final report.** The lead posts each stage's final revision, the check results, the
   remaining gaps, the band's decisions and the bad results it caught.

Ambiguities are settled inside the band: the lead picks the reading the text supports
best and records it in the ledger with the reason (for example C-D9 on tie-breaking in
stage 3). No seat asks a human.

## 3. Stand it up yourself

You need Windows 11 or Linux, Band Desktop 0.6.3 or later, Claude Code, Docker, and
Python 3.12 for the event harness. On Windows the harness and Docker run in WSL2.

1. **Seats.** In Band Desktop, create four agents (Lead, Builder, Tester, Reviewer) with
   the Claude Code runtime. Set each agent's model and effort as in the table above, and
   load its mandate: `band agent instructions set` with `mandates/<seat>.md`.
2. **Clean seat profile.** Point every seat at a launcher (`factory/seat-claude.cs`,
   built with `csc`). The launcher starts Claude Code with:
   - `CLAUDE_CONFIG_DIR` set to a fresh profile, so no personal memory or instructions
     reach the seats;
   - a per-seat Git author (`Builder (Band seat)` and so on), so history shows who did what;
   - the workspace folder named in `seat-cwd.txt` as the working directory.

   The profile's `settings.json` (`factory/seat-settings.json`) turns off auto-memory and
   co-author trailers, excludes user-level CLAUDE.md files and denies the Skill tool.
3. **Workspace.** Keep the seats' workspace apart from your own files. It holds a clone of
   the kickoff repository, `tools/`, an empty `checks/` folder and an empty result
   repository with only `.gitattributes` (`* text=auto eol=lf`).
4. **Wrappers (Windows only).** `factory/linux.sh` runs any command inside WSL2 with the
   harness venv and translates Windows paths. `factory/harness.sh` runs the harness behind
   a file lock, so only one heavy check runs at a time.
5. **Dispatch.** Make a new room, add the four seats, and post the dispatch to @Lead. Then
   send nothing until the final report. A "looks good, continue" is steering.

## 4. How the factory catches bad work

Four independent nets:
- the ledger, which the reviewer challenges before any code is written;
- the tester's black-box checks, written before the code is read;
- the reviewer's clean isolated build and its own probes;
- the shipped simulator and scorer, which the tester runs on every candidate revision.

Bad results caught in the submitted run:

| Stage | What went wrong | Caught by | Fixed |
|---|---|---|---|
| 1 | Bugs in the tester's own checks: a helper mixed up a caller and its new token, and a full-volume check wrote to whatever listened on port 8080 | Tester's own runs | Checks fixed and re-run green; no service defect |
| 2 | The lead's ledger had a version-ordering rule backwards (pre-release identifiers) | Tester, before any code was written | Ledger corrected |
| 2 | A version sent as a list or an object made the service answer 500 instead of 422 | Tester's type sweep (every body field with list, object, number and null) | Recorded in the ledger at `5dfa1d6`, fixed in `647ae22` |
| 3 | A plan with 1,000 maintenance slots took 2.8 s, against a 1 s limit | Builder's own measurement, before handoff | Recorded at `8c7cfa4`, fixed in `cf19a03` (0.39 s in Docker) |
| 3 | Importing a heavy history (100 deployments rescanned daily for 180 days) took 10.8 s, against a 10 s limit | Tester's heavy-history run in Docker (2 CPU, 3 GiB) | Recorded at `34a922b`; scans stored as changes in `51f56f6`; re-measured at 1.86 s |
| 3 | On the fix above, two back-to-back plans with 1,000 slots took 0.44 s and 1.08 s | Tester's consecutive-plan run in Docker | Recorded at `d4ab910`, fixed in `dd26095`; re-measured at 0.35 s, 0.58 s with every deployment in window |
| 4 | The lead's ledger had a wrong import floor and a wrong "14-day" hint for late scans | Tester and reviewer, in the ledger challenge, before any code used them | Ledger corrected at `b38a76c` (F-D8) |
| 4 | A plan with 1,000 slots took 1.02 s on the first stage-4 revision | Tester's Docker baseline | Recorded at `bfcca27`; a work-based planner budget (F-D10) in `4bb616c`; re-measured at 0.52 s |

The stage-1 planner was also tuned in 11 variants. None gained anything on held-out
seeds, so none was adopted.

## 5. Measured time and model spend

Wall-clock times are for the submitted run, 17-18 Dec 2026, Baku time (UTC+4). A stage
is final at the lead's ledger commit that closes it.

| Stage | Opened | Final | Wall-clock | Of which the machine slept |
|---|---|---|---|---|
| 1 | 17 Dec 11:41:57 (dispatch) | 17 Dec 13:56 | 2 h 14 min | none |
| 2 | 17 Dec 13:58 | 17 Dec 16:41 | 2 h 43 min | none |
| 3 | 17 Dec 16:42 | 18 Dec 01:41 | 8 h 59 min | 3 h 37 min (section 6) |
| 4 | 18 Dec 01:41 | 18 Dec 16:57 | 15 h 16 min | 10 h 34 min (section 6) |

- **Delivery time** (first to last seat message in `room.json`): 17 Dec 11:42:07 to
  18 Dec 17:01:26, 29 h 19 min. The machine slept for 14 h 11 min of that, so the seats
  worked for about 15 h 8 min.
- **Tokens per model** (`usage.json`, four seat sessions, nothing excluded):

  | Model | Seats | Input | Cache write | Cache read | Output | At list price |
  |---|---|---|---|---|---|---|
  | claude-opus-5-5 | Lead, Builder | 2,314 | 4,141,000 | 417,874,072 | 880,254 | USD 121.89 |
  | claude-sonnet-5-5 | Tester, Reviewer | 1,746 | 4,516,976 | 312,480,561 | 739,672 | USD 49.94 |

  The list-price column uses the prices in the event harness (`harness/usage.py`); the
  total is USD 171.83. The seats actually ran on one Claude Max subscription, so the run
  cost nothing beyond that plan. Cache reads are 67 percent of the list-price total: each
  seat rereads its long context on every turn.
- **Hardware:** one laptop, Windows 11 with WSL2, Docker in WSL2.
- **Commits:** Lead 20 (ledgers), Tester 18 (checks), Builder 12 (service code). The
  Reviewer commits nothing; its verdicts are in the room.

Quarter scores from the shipped simulator, as the percentage of the gap to zero loss
closed against the starting policy. These are the band's own estimates on held-out seeds;
the graders' runs decide.

| Stage | Mean quarter score | Slowest measured response (Docker, 2 CPU, 3 GiB) |
|---|---|---|
| 1 | 54.5 (range 48.7-61.9) | 0.464 s |
| 2 | 62.7 (range 55.7-72.6) | 0.091 s |
| 3 | 65.5 standard, 71.5 shared, 73.3 staggered | 0.58 s (1,000-slot plan, every deployment in window) |
| 4 | 60.5 standard, 66.7 shared, 67.4 staggered, 64.1 interrupted | 0.52 s (1,000-slot plan); plain plans 0.36 s; heavy import 1.7 s |

## 6. What failed, and what we changed

- **Attempt 1 (15 Dec, abandoned).** The workspace was the operator's own repository. In
  its first minute, the lead read the operator's notes from the practice run. The guide
  counts practice memory as human input, so we abandoned the room before any code was
  written.
  - **Change:** a separate workspace, the launcher's `seat-cwd.txt`, and an emptied seat
    profile.
- **Attempt 2 (16 Dec, abandoned in stage 3).** A Windows update rebooted the machine
  during stage 3. Band Desktop resumed the seats from their sessions. But a handoff the
  builder had already taken from its inbox is not delivered again, so the builder stayed
  idle. Going on would have needed a message in the room, which counts as human input.
  - **Change:** we finished the pending updates and started again in a fresh room and a
    fresh result repository.
- **Attempt 3 (17-18 Dec, submitted).** The machine slept twice, and both pauses count in
  delivery time:
  - 17 Dec, 18:57 to 22:35: the laptop's lid was closed on battery and Windows went into
    Modern Standby.
  - 18 Dec, 03:01 to 13:36: the laptop ran on battery until Windows put it to sleep at
    critical charge.

  Both times the seats went on by themselves after wake. A background check finished, the
  tester reported, and the room continued. Nobody posted anything.
  - **Lesson:** keep the machine on mains power, with sleep disabled, and check the
    charger, for the whole run. The two pauses cost 14 h 11 min of the 29 h 19 min
    delivery time.
- **Single-machine timing.** Seats share one laptop's CPU. Timing checks are run one at a
  time through the harness lock. The 2 CPU / 3 GiB Docker limits make the numbers match
  what the graders run.

## 7. Cost of the design choices

- **Ledger first and reviewer challenge.** This costs about 5-15 minutes per stage before
  any code. It caught a wrong rule (stage 2) before it was built, and it gives the tester
  a list to check that is wider than the shipped tests.
- **Tests before code.** The tester sometimes writes a wrong check, which then has to be
  fixed (stages 1, 2 and 3). Each such case was found in the first run and fixed in the
  room.
- **Isolated mode for every gate.** Each run takes about 6 minutes and blocks the machine,
  but it is how the graders run.
- **One dispatch for all stages.** There is no human checkpoint between stages. A bad
  stage cannot be stopped from outside, so the gate in section 2 carries all the weight.

## 8. AI disclosure

Everything under `stage-N/` was written by the four AI seats above. The operator wrote
the mandates, the launcher and the dispatch, with help from an AI assistant (Claude Code,
outside the band). This file was drafted by that assistant from the room log, the git
history and the operator's run log, then reviewed by the operator.
