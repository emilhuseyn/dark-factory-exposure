# Exposure, built by a four-seat BAND factory

Entry for the Starfield Labs x BAND Dark Factory Hackathon (December 2026).

- **Team:** Emil Huseynov (solo operator), Baku, Azerbaijan
- **Track:** exposure
- **Seats:** Lead, Builder, Tester and Reviewer. All four are Claude Code seats in one Band Desktop room.
- **Human input in the submitted run:** one dispatch message to @Lead on 17 Dec 2026 at 11:41:57 (UTC+4). After that, nothing was posted in the room until the lead's final report.
- **Stage reached:** 4. On a fresh clone, `harness run --all --mode isolated` reports that
  `stage-1/` to `stage-4/` each claim their stage on the shipped checks. The organizers'
  full suites decide which stages count.
- **Delivery time:** 29 h 19 min, from 17 Dec 11:42 to 18 Dec 17:01. The machine slept
  for 14 h 11 min of it (see `FACTORY.md`, section 6).

## How to read this repository

| Path | What it is |
|---|---|
| `FACTORY.md` | How the factory works and how to stand it up: seats, setup, design choices and their cost, measured time and model spend, how it catches bad work, and what failed |
| `mandates/` | One generic mandate per seat. Each starts with its harness, model and effort |
| `factory/` | The operator files that run the seats: the seat launcher, seat settings, WSL wrappers and the dispatch text |
| `room.json` | The whole room, downloaded unchanged from the Band console ("Download full session") |
| `usage.json` | Tokens per model, from `python -m harness usage` |
| `stage-1/` ... `stage-N/` | One complete, buildable service per finished stage: its `Dockerfile`, `RUN.md`, source, the seats' own checks (`tests/`) and the requirements ledger (`LEDGER.md`) |

Each stage folder holds the band's work and nothing else. The operator committed only the
first commit (`.gitattributes`) and the files at the repository root listed above, after
the run ended.

## Reading the history

Every commit under `stage-N/` was made by a seat. The author name shows which seat made it
(`Lead (Band seat)`, `Builder (Band seat)`, `Tester (Band seat)`). The Reviewer seat
commits nothing: it posts ACCEPT or REJECT verdicts in the room. Commit messages name the
ledger lines they cover, so each commit can be matched to the room message that asked
for it. The history was pushed as the seats made it, without amend, rebase or squash.

## AI disclosure

All code, tests and ledgers under `stage-N/` were written by AI agents: Claude Code seats
running Claude Opus 5.5 and Claude Sonnet 5.5. The operator wrote the mandates, the seat
launcher and the dispatch, with help from an AI assistant (Claude Code, outside the band).
`README.md`, `FACTORY.md` and the presentation were drafted by that assistant from the
room log, the git history and the operator's run log, then reviewed by the operator.
