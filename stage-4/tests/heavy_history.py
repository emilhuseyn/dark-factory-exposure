"""Heavy history in Docker (--cpus 2 --memory 3g): N deployments x 30 packages, EVERY deployment rescanned every
day for 180 days (a grader's history may be this heavy), a daily plan, then timed over HTTP:
  GET /_test/export (seconds, MB), POST /_test/import of that document (seconds), the default planner with
  slots=1000 on the final state, a kill -9 restart (seconds to healthy), the slowest request of the build-up,
  and the container's memory.

  bash C:/df-run/tools/linux.sh python C:/df-run/result/stage-3/tests/heavy_history.py [--deployments 100] [--planner best]
"""
from __future__ import annotations

import argparse
import os
import pathlib
import random
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx

HERE = pathlib.Path(__file__).resolve().parent
STAGE = pathlib.Path(os.environ.get("EXPOSURE_STAGE_DIR", HERE.parent))
DAYS, PERDEP, PKGS, VERS = 180, 30, 100, 30


def sh(*args, check=True, timeout=1800):
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and p.returncode:
        raise SystemExit(f"{' '.join(args)} failed: {p.stdout[-500:]} {p.stderr[-800:]}")
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--deployments", type=int, default=100)
    ap.add_argument("--planner", default="best")
    ap.add_argument("--port", type=int, default=18531)
    ap.add_argument("--image")
    a = ap.parse_args()
    image = a.image or f"exposure-heavy:{uuid.uuid4().hex[:6]}"
    if not a.image:
        sh("docker", "build", "-t", image, str(STAGE))
    name = f"exposure-heavy-{uuid.uuid4().hex[:6]}"
    sh("docker", "run", "-d", "--name", name, "-e", "PORT=8080", "-e", f"PLANNER={a.planner}", "-p", f"{a.port}:8080",
       "--cpus", "2", "--memory", "3g", image)
    url = f"http://127.0.0.1:{a.port}"

    def wait(limit=60.0):
        t = time.monotonic()
        while time.monotonic() - t < limit:
            try:
                if httpx.get(url + "/health", timeout=1).status_code == 200:
                    return time.monotonic() - t
            except httpx.HTTPError:
                time.sleep(0.1)
        raise SystemExit("not healthy")

    try:
        wait()
        r = random.Random(11)
        teams = [{"team_id": f"t{i + 1:02}", "token": f"tt{i + 1:02}"} for i in range(20)]
        deps = [{"deployment_id": f"d{i + 1:03}", "team_id": r.choice(teams)["team_id"], "criticality": r.randint(1, 5),
                 "windows": sorted(r.sample(range(7), 2))} for i in range(a.deployments)]
        body = {"teams": teams, "deployments": deps, "feed_token": "F", "scanner_token": "S", "ops_token": "O"}
        c = httpx.Client(base_url=url, timeout=30)
        c.post("/_test/reset", json=body, timeout=10).raise_for_status()
        local = threading.local()
        slowest = [0.0, ""]
        lock = threading.Lock()

        def post(path, token, payload):
            if not hasattr(local, "c"):
                local.c = httpx.Client(base_url=url, timeout=30)
            t = time.monotonic()
            resp = local.c.post(path, json=payload, headers={"Authorization": f"Bearer {token}",
                                                             "Idempotency-Key": uuid.uuid4().hex})
            d = time.monotonic() - t
            with lock:
                if d > slowest[0]:
                    slowest[:] = [d, path]
            assert resp.status_code in (200, 201), (path, resp.status_code, resp.text[:200])
            return resp

        names = [f"lib{i + 1:03}" for i in range(PKGS)]
        versions = [f"1.{k}.0" for k in range(VERS)]
        with ThreadPoolExecutor(16) as ex:
            list(ex.map(lambda nv: post("/releases", "F", {"package": nv[0], "version": nv[1], "day": 0}),
                        [(n, v) for n in names for v in versions]))
            for i in range(600):
                a0 = r.randrange(VERS - 1)
                b0 = r.randrange(a0 + 1, VERS)
                post("/advisories", "F", {"advisory_id": f"ADV-{i + 1:04}", "package": r.choice(names),
                                          "ranges": [{"introduced": versions[a0], "fixed": versions[b0]}],
                                          "severity": r.randint(0, 100), "likelihood": r.randint(0, 1000), "day": 0})
            running = {d["deployment_id"]: {n: r.choice(versions) for n in r.sample(names, PERDEP)} for d in deps}
            t0 = time.monotonic()
            for day in range(DAYS):
                items = []
                for d, cur in running.items():
                    for n in r.sample(sorted(cur), 2):
                        cur[n] = r.choice(versions)
                    items.append((d, [{"package": n, "version": v} for n, v in sorted(cur.items())]))
                list(ex.map(lambda it: post(f"/deployments/{it[0]}/scans", "S", {"day": day, "packages": it[1]}), items))
                post("/plans", "O", {"day": day, "slots": 18 if day % 7 < 5 else 6})
            build = time.monotonic() - t0
        t = time.monotonic()
        exp = c.get("/_test/export")
        export_s, mb = time.monotonic() - t, len(exp.content) / 1e6
        t = time.monotonic()
        imp = c.post("/_test/import", content=exp.content, headers={"Content-Type": "application/json"}, timeout=30)
        import_s = time.monotonic() - t
        t = time.monotonic()
        big = c.post("/plans", json={"day": DAYS + 1, "slots": 1000},
                     headers={"Authorization": "Bearer O", "Idempotency-Key": uuid.uuid4().hex})
        slots_s = time.monotonic() - t
        mem = sh("docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", name, check=False).stdout.strip()
        sh("docker", "kill", "--signal", "KILL", name)
        sh("docker", "start", name)
        started = wait()
        mem2 = sh("docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", name, check=False).stdout.strip()
        print(f"deployments {a.deployments} x {PERDEP} packages, {DAYS} days, every deployment rescanned daily "
              f"({a.deployments * DAYS} scans), planner {a.planner}")
        print(f"  build-up {build:.0f} s, slowest request during it {slowest[0]:.3f} s ({slowest[1]})")
        print(f"  EXPORT {export_s:.3f} s, {mb:.1f} MB (limit 1 s)")
        print(f"  IMPORT {import_s:.3f} s, status {imp.status_code} (limit 10 s)")
        print(f"  PLAN slots=1000 {slots_s:.3f} s, status {big.status_code}, "
              f"{len(big.json().get('plan', {}).get('upgrades', [])) if big.status_code == 201 else '-'} upgrades")
        print(f"  restart after kill -9: healthy in {started:.2f} s (limit 60 s)")
        print(f"  memory: {mem} before the restart, {mem2} after")
    finally:
        sh("docker", "rm", "-f", name, check=False)
        if not a.image:
            sh("docker", "rmi", "-f", image, check=False)


if __name__ == "__main__":
    main()
