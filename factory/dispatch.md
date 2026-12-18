The single dispatch of the judged run, posted to @Lead on 17 Dec 2026 at 11:41:57 (UTC+4). This is the text exactly as room.json stores it; the first token is the @Lead mention picked in the Band composer.

```text
@[[528ecc80-935d-4d8b-8a13-5f6cd50cad3d]] You are the lead seat for our factory. Build all four stages of the track below, coordinating the builder, tester and reviewer seats and keeping every stage in its own complete, buildable folder.

Workspace root: C:/df-run
Kickoff checkout (read only): C:/df-run/starfield-buildathon-2026
Track: exposure
Result repository: C:/df-run/result
Specs: kickoff checkout/challenges/exposure/spec/stage-1.md to stage-4.md
Stage N's simulator and quarter generator: kickoff checkout/challenges/exposure/test/world_N.py, with test/held.py for scoring. Like the spec, open it only when stage N starts.
Folder layout in the result repository: stage-1/, stage-2/, stage-3/, stage-4/. The repository holds only a .gitattributes file that enforces LF line endings; any language is fine.

Build each stage from its own spec, starting from the previous stage's code. Do not open a later stage's spec until the stage before it is complete, and do not change a stage folder once the next spec is open. When a stage is final, copy its folder to the next stage folder (no .git inside) and widen the copy. Each service needs its own Dockerfile, RUN.md and source, must build and serve from a clean container with no outbound network, and must answer every request within the limits the spec sets. Commit in the result repository only; do not push. Have the reviewer check each stage, and after each one post the full committed revision in the room. Every delegated handoff must carry the complete task and the full text of the current spec.

How the result is judged (from the event's participant guide; the spec is the contract):
- Each stage folder is graded against every suite up to its own number with the full held-back test set; the shipped tests are only a small sample (3% to 9%). Code written to the shipped tests disqualifies the entry: build to the spec, and before a stage is final ask what the shipped checks never asked.
- A stage folder also loses its claim if it passes the next stage's whole suite.
- Quarter score: judges play three held-back simulated quarters against each stage folder (later stages weigh more). A quarter scores zero if the service breaks a rule of the spec, answers after the 1-second limit, or reports anything different from what the simulator told it. Above that, the score is how much of the gap between the starting policy the spec describes and zero loss your plans close. Estimate it locally: world = world_N.World(world_N.make_quarter(seed), world_N.Http(url), N); world.play(); world_N.audit(world); then held.quarter_score(world.result.loss, start_loss), where start_loss is the loss of the same quarter played against a service that follows the starting policy the spec describes. The held quarters themselves are not shipped.
- The stage-2 user interface is judged on being coherent, presentation-ready, responsive and clear in the states the stage-2 spec names, over maintainable code.

Environment (this machine is Windows; seats run Git Bash):
- Python 3.12, Docker and the event harness exist only inside WSL2. Run the harness with: bash C:/df-run/tools/harness.sh run --track exposure --repo C:/df-run/result --stage N --out C:/df-run/checks/RUN_NAME
- Add --mode isolated for the final check of a stage (no outbound network, 2 vCPU, 3 GiB, as graders run it). --out must be a new folder each run (a new RUN_NAME). The script allows one run at a time; a second call waits.
- Run any other Linux command (docker, python with the harness venv, curl) with: bash C:/df-run/tools/linux.sh COMMAND ARGS. Windows paths in arguments are translated; the command runs in the Linux view of the current folder.
- Files must use LF line endings (the repository enforces it). Each seat's Git author is already set by its environment; just commit.

Save wall-clock time: run independent work in parallel, such as reviewing while checks run. Avoid repeating work another seat has already verified. Run one harness check at a time. When all four stages are done, post the final report.
```
