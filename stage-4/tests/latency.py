"""Latency measurements of a largest(P) quarter in Docker (--cpus 2 --memory 3g): the slowest request, the
slowest and 99th-percentile plan, GET /_test/export at the end (full history), a plan with slots=1000 on the
final state, and the container's memory.

  bash C:/df-run/tools/linux.sh python C:/df-run/result/stage-3/tests/latency.py --profiles standard shared staggered --seed 2
Also: --planner start (the starting policy), --day-limit N (stop early; for a quick look).
"""
from __future__ import annotations

import argparse
import os
import pathlib
import statistics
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


def load_world():
    for c in WORLD_DIRS:
        if c and (pathlib.Path(c) / "world_4.py").is_file():
            sys.path.insert(0, c)
            import world_4
            return world_4
    raise SystemExit("world_4.py not found: set EXPOSURE_WORLD_DIR")


def sh(*args, check=True, timeout=1800):
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and p.returncode:
        raise SystemExit(f"{' '.join(args)} failed: {p.stdout[-500:]} {p.stderr[-800:]}")
    return p


def pct(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profiles", nargs="*", default=["standard", "shared", "staggered", "interrupted"])
    ap.add_argument("--seed", type=int, default=2)
    ap.add_argument("--image")
    ap.add_argument("--planner", default="best")
    ap.add_argument("--port", type=int, default=18521)
    ap.add_argument("--all-windows", action="store_true",
                    help="every deployment open every day, none frozen, for the whole quarter (the worst case for rule 4)")
    ap.add_argument("--big-plans", type=int, default=4, help="consecutive plans with slots=1000 at the end")
    a = ap.parse_args()
    w4 = load_world()
    image = a.image or f"exposure-latency:{uuid.uuid4().hex[:6]}"
    if not a.image:
        print(f"building {STAGE} ...", flush=True)
        sh("docker", "build", "-t", image, str(STAGE))
    rows = []
    for profile in a.profiles:
        name = f"exposure-latency-{uuid.uuid4().hex[:6]}"
        sh("docker", "run", "-d", "--name", name, "-e", "PORT=8080", "-e", f"PLANNER={a.planner}",
           "-p", f"{a.port}:8080", "--cpus", "2", "--memory", "3g", image)
        url = f"http://127.0.0.1:{a.port}"
        try:
            t = time.monotonic()
            while time.monotonic() - t < 60:
                try:
                    if httpx.get(url + "/health", timeout=1).status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.2)
            calls = []

            class Timed(w4.Http):
                def _timed(self, method, path, **kwargs):
                    t0 = time.monotonic()
                    try:
                        return super()._timed(method, path, **kwargs)
                    finally:
                        calls.append((method, path, time.monotonic() - t0))

            http = Timed(url)
            quarter = w4.make_quarter(a.seed, profile=profile, **w4.largest(profile))
            if a.all_windows:
                for d in quarter["reset"]["deployments"]:
                    d["windows"] = list(range(7))
                for events in quarter["days"]:
                    events["freezes"] = []
                    kept = []
                    for ch in events.get("changes", []):
                        ch.pop("windows", None)
                        if len(ch) > 1:
                            kept.append(ch)
                    events["changes"] = kept
            world = w4.World(quarter, http, 4)
            err = None
            try:
                world.play()
                w4.audit(world)
            except Exception as e:  # noqa: BLE001
                err = f"{type(e).__name__}: {e}"[:300]
            plans = [d for m, p, d in calls if p == "/plans"]
            allc = [d for _, _, d in calls]
            slowest = max(calls, key=lambda c: c[2]) if calls else ("", "", 0)
            c = httpx.Client(base_url=url, timeout=30)
            t = time.monotonic()
            exp = c.get("/_test/export")
            export_s, export_mb = time.monotonic() - t, len(exp.content) / 1e6
            top = world.accepted
            ops = {"Authorization": f"Bearer {world.ops}"}
            big = []
            for i, slots in enumerate((1000,) * a.big_plans):
                t = time.monotonic()
                r = c.post("/plans", json={"day": top + 1 + i, "slots": slots},
                           headers={**ops, "Idempotency-Key": f"lat-{uuid.uuid4().hex}"})
                big.append((time.monotonic() - t, r.status_code, len(r.json().get("plan", {}).get("upgrades", [])) if r.status_code == 201 else 0))
            c.close()
            mem = sh("docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", name, check=False).stdout.strip()
            row = {"profile": profile, "calls": len(calls), "slowest": f"{slowest[2]:.3f} s ({slowest[0]} {slowest[1]})",
                   "plans": len(plans), "plan_slowest": max(plans) if plans else 0,
                   "plan_p99": pct(plans, 0.99) if plans else 0, "plan_median": statistics.median(plans) if plans else 0,
                   "export_s": export_s, "export_mb": export_mb, "slots1000": big, "mem": mem, "error": err,
                   "slowest_after_slots": max(allc) if allc else 0}
            rows.append(row)
            print(row, flush=True)
        finally:
            sh("docker", "rm", "-f", name, check=False)
    print("\nprofile   calls  slowest-request            plan slowest/p99/median (s)   export s / MB   slots=1000 (s, status, upgrades)   memory")
    for r in rows:
        print(f"{r['profile']:<9} {r['calls']:>6}  {r['slowest']:<26} {r['plan_slowest']:.3f}/{r['plan_p99']:.3f}/{r['plan_median']:.3f}"
              f"            {r['export_s']:.3f} / {r['export_mb']:.1f}      "
              f"{[(round(d, 3), s, n) for d, s, n in r['slots1000']]}   {r['mem']}   {'BROKE: ' + r['error'] if r['error'] else 'audit clean'}")
    if not a.image:
        sh("docker", "rmi", "-f", image, check=False)


if __name__ == "__main__":
    main()
