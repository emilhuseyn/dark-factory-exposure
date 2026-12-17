"""Quarter estimator: plays world_N quarters (N = --stage, default 2) against the default planner and against
PLANNER=start (the spec's §14 starting policy), audits each, and prints
start_loss, loss and held.quarter_score per seed plus the slowest response.

Usage (inside WSL2, where docker and the harness venv are):
  bash C:/df-run/tools/linux.sh python C:/df-run/result/stage-1/tests/quarter.py --seeds 1 2 3 4 5 --largest 1
  bash C:/df-run/tools/linux.sh python C:/df-run/result/stage-1/tests/quarter.py --no-docker \
        --url http://127.0.0.1:8080 --start-url http://127.0.0.1:8081 --seeds 1 2

Options:
  --seeds N...        quarter seeds (default size: world_1.make_quarter defaults, 200 deployments, 90 days)
  --largest N...      seeds played at world_1.largest() sizes (300 deployments, 180 days)
  --no-docker         use --url (default planner) and --start-url (PLANNER=start) that already run
  --image TAG         reuse an image instead of building the stage folder
  --keep              leave the containers running
Exit status 1 when any quarter broke a rule or the default planner is worse than the starting policy.
The judges' start_loss comes from the held key; here it is measured from the PLANNER=start build.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import subprocess
import sys
import time
import uuid

import httpx

HERE = pathlib.Path(__file__).resolve().parent
STAGE = pathlib.Path(os.environ.get("EXPOSURE_STAGE_DIR", HERE.parent))
WORLD_DIRS = [os.environ.get("EXPOSURE_WORLD_DIR", ""),
              "/mnt/c/df-run/starfield-buildathon-2026/challenges/exposure/test",
              "C:/df-run/starfield-buildathon-2026/challenges/exposure/test"]


def load_world(stage=2):
    import importlib
    for c in WORLD_DIRS:
        if c and (pathlib.Path(c) / "world_1.py").is_file():
            sys.path.insert(0, c)
            import held
            import world_1
            return importlib.import_module(f"world_{stage}"), held, world_1
    raise SystemExit("world_1.py not found: set EXPOSURE_WORLD_DIR")


def sh(*args, check=True, timeout=1500):
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and p.returncode:
        raise SystemExit(f"{' '.join(args)} failed: {p.stdout[-500:]} {p.stderr[-800:]}")
    return p


class Container:
    def __init__(self, image, port, env=None):
        self.name = f"exposure-quarter-{uuid.uuid4().hex[:6]}"
        self.url = f"http://127.0.0.1:{port}"
        args = ["docker", "run", "-d", "--name", self.name, "-e", "PORT=8080", "-p", f"{port}:8080",
                "--cpus", "2", "--memory", "3g"]
        for k, v in (env or {}).items():
            args += ["-e", f"{k}={v}"]
        sh(*args, image)
        t = time.monotonic()
        while time.monotonic() - t < 60:
            try:
                if httpx.get(self.url + "/health", timeout=1).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.2)
        raise SystemExit(f"{self.name} did not become healthy: {sh('docker', 'logs', self.name, check=False).stderr[-500:]}")

    def stop(self):
        sh("docker", "rm", "-f", self.name, check=False)


def play(world_1, held, url, quarter, stage=2):
    """Returns (loss, slowest, calls, error)."""
    http = world_1.Http(url)
    try:
        world = world_1.World(quarter, http, stage)
        world.play()
        world_1.audit(world)
        return world.result.loss, http.slowest, http.calls, None
    except Exception as e:  # noqa: BLE001 - a quarter that breaks scores zero
        return None, http.slowest, http.calls, f"{type(e).__name__}: {e}"[:300]
    finally:
        http.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, nargs="*", default=[1, 2, 3])
    ap.add_argument("--largest", type=int, nargs="*", default=[])
    ap.add_argument("--no-docker", action="store_true")
    ap.add_argument("--url")
    ap.add_argument("--start-url")
    ap.add_argument("--image")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--stage", type=int, default=3)
    ap.add_argument("--profiles", nargs="*", default=["standard"],
                    help="stage 3: standard shared staggered")
    a = ap.parse_args()
    world_1, held, base_world = load_world(a.stage)
    boxes = []
    if a.no_docker:
        if not (a.url and a.start_url):
            raise SystemExit("--no-docker needs --url and --start-url")
        url, start_url = a.url, a.start_url
    else:
        image = a.image or f"exposure-quarter:{uuid.uuid4().hex[:6]}"
        if not a.image:
            print(f"building {STAGE} ...", flush=True)
            sh("docker", "build", "-t", image, str(STAGE))
        d = Container(image, 18511)
        s = Container(image, 18512, {"PLANNER": "start"})
        boxes = [d, s]
        url, start_url = d.url, s.url
    def kwargs(profile, big):
        kw = dict(world_1.largest(profile)) if big and a.stage >= 3 else dict(base_world.largest()) if big else {}
        if a.stage >= 3:
            kw["profile"] = profile
        return kw

    profiles = a.profiles if a.stage >= 3 else [None]
    jobs = [(seed, (profile or "default"), kwargs(profile, False)) for profile in profiles for seed in a.seeds]
    jobs += [(seed, (profile or "default") + "/big", kwargs(profile, True)) for profile in profiles
             for seed in a.largest]
    rows, worst = [], False
    print(f"{'seed':>6} {'profile':>14} {'start_loss':>14} {'loss':>14} {'score':>6} {'slowest':>8} {'calls':>7}  note")
    try:
        for seed, size, kw in jobs:
            quarter = world_1.make_quarter(seed, **kw)
            start_loss, s_slow, s_calls, s_err = play(world_1, held, start_url, quarter, a.stage)
            quarter = world_1.make_quarter(seed, **kw)
            loss, slow, calls, err = play(world_1, held, url, quarter, a.stage)
            note = ""
            if s_err:
                note += f"[start broke: {s_err}] "
            if err:
                note += f"[BROKE: {err}] "
                worst = True
            score = 0.0
            if loss is not None and start_loss:
                score = held.quarter_score(loss, start_loss)
                if loss > start_loss:
                    note += "[WORSE than starting policy] "
                    worst = True
            if slow >= 1.0:
                note += "[SLOW >= 1 s] "
                worst = True
            print(f"{seed:>6} {size:>14} {start_loss if start_loss is not None else '-':>14} "
                  f"{loss if loss is not None else '-':>14} {score:>6} {slow:>8.3f} {calls:>7}  {note}", flush=True)
            rows.append(score)
    finally:
        if not a.keep:
            for b in boxes:
                b.stop()
    if rows:
        print(f"mean quarter score {sum(rows) / len(rows):.1f} over {len(rows)} quarters")
    sys.exit(1 if worst else 0)


if __name__ == "__main__":
    main()
