"""Stage 2 ledger X2 (and X3): a stage-1 service's export imports into the stage-2 service.

Builds the frozen stage-1 folder (stage-1/ at 8ab80f9), plays the first days of a world_1 quarter
against it, exports, imports the document into the service under test (EXPOSURE_URL), then
checks that responses completed before the export replay byte for byte, that every package is
`plain`, and that the quarter continues to its end and audits clean.
"""
from __future__ import annotations

import copy
import os
import pathlib
import shutil
import subprocess
import sys
import time
import uuid

import httpx
import pytest

from helpers import BASE, Svc

HERE = pathlib.Path(__file__).resolve().parent
def _frozen(name):
    for base in (HERE.parents[1], pathlib.Path("/mnt/c/df-run/result"), pathlib.Path("C:/df-run/result")):
        if (base / name / "Dockerfile").is_file():
            return base / name
    return HERE.parents[1] / name


STAGE1 = pathlib.Path(os.environ.get("EXPOSURE_STAGE1_DIR", _frozen("stage-1")))
PORT = int(os.environ.get("EXPOSURE_STAGE1_PORT", "18601"))
WORLD_DIRS = [os.environ.get("EXPOSURE_WORLD_DIR", ""),
              "/mnt/c/df-run/starfield-buildathon-2026/challenges/exposure/test",
              "C:/df-run/starfield-buildathon-2026/challenges/exposure/test"]

pytestmark = pytest.mark.skipif(os.environ.get("EXPOSURE_DOCKER") == "0" or shutil.which("docker") is None,
                                reason="docker not available")


def world_1():
    for c in WORLD_DIRS:
        if c and (pathlib.Path(c) / "world_1.py").is_file():
            if c not in sys.path:
                sys.path.insert(0, c)
            import world_1
            return world_1
    pytest.skip("world_1.py not found (set EXPOSURE_WORLD_DIR)")


def sh(*args, check=True, timeout=1500):
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and p.returncode:
        raise AssertionError(f"{' '.join(args)} failed: {p.stdout[-600:]} {p.stderr[-600:]}")
    return p


@pytest.fixture(scope="module")
def stage1():
    """A running stage-1 service, built from the frozen stage-1 folder."""
    assert (STAGE1 / "Dockerfile").is_file(), f"no stage-1 folder at {STAGE1}"
    image = f"exposure-s1-frozen:{uuid.uuid4().hex[:6]}"
    sh("docker", "build", "-t", image, str(STAGE1))
    name = f"exposure-x2-{uuid.uuid4().hex[:6]}"
    sh("docker", "run", "-d", "--name", name, "-e", "PORT=8080", "-p", f"{PORT}:8080", image)
    url = f"http://127.0.0.1:{PORT}"
    try:
        t = time.monotonic()
        while time.monotonic() - t < 60:
            try:
                if httpx.get(url + "/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.2)
        else:
            raise AssertionError("stage-1 service did not become healthy")
        yield url
    finally:
        sh("docker", "rm", "-f", name, check=False)
        sh("docker", "rmi", "-f", image, check=False)


def _play_and_export(stage1_url, seed, days_played, **kw):
    w1 = world_1()
    http1 = w1.Http(stage1_url)
    quarter = w1.make_quarter(seed, **kw)
    world = w1.World(quarter, http1, 1)
    for _ in range(days_played):
        world.step()
    # a few extra requests whose exact bytes the stage-1 service sent
    c = httpx.Client(base_url=stage1_url, timeout=10)
    day = world.accepted
    raws = []
    dep = next(iter(world.deployments))

    def post(path, token, body, key):
        r = c.post(path, json=body, headers={"Authorization": f"Bearer {token}", "Idempotency-Key": key})
        raws.append((path, token, body, key, r.status_code, r.content))
        return r

    assert post("/releases", world.feed, {"package": "x2pkg", "version": "1.0.0", "day": day}, "x2-rel").status_code == 201
    assert post("/releases", world.feed, {"package": "x2pkg", "version": "1.0.0", "day": day}, "x2-dup").status_code == 409
    assert post(f"/deployments/{dep}/scans", world.scanner,
                {"day": day, "packages": [{"package": "x2pkg", "version": "1.0.0"}]}, "x2-scan").status_code == 200
    world.reported[dep] = {"x2pkg": "1.0.0"}                    # the world knows what that scan said
    world.truth[dep] = {"x2pkg": "1.0.0"}
    world.scans.setdefault(dep, []).append((day, len(world.scans.get(dep, [])), {"x2pkg": "1.0.0"}))
    world.scanned[dep] = day
    world.releases.setdefault("x2pkg", set()).add("1.0.0")
    world.told(dep)
    assert post(f"/deployments/{dep}/scans", world.scanner,
                {"day": day - 1 if day else 0, "packages": []}, "x2-stale").status_code in (200, 409)
    # the last request the world made, with its answer
    last = (world.last, world.last_answer)
    doc = c.get("/_test/export")
    assert doc.status_code == 200
    c.close()
    return world, doc.json(), raws, last, http1


def _import(doc):
    s = Svc(BASE, timeout=30)
    r = s.import_(doc)
    s.close()
    return r


def test_X2_stage1_export_imports_replays_and_quarter_continues(stage1):
    w1 = world_1()
    world, doc, raws, last, http1 = _play_and_export(
        stage1, 3, 12, deployments=25, teams=4, packages=12, advisories=60, days=30)
    http1.close()
    r = _import(doc)
    assert r.status == 204, r
    c = httpx.Client(base_url=BASE, timeout=10)
    try:
        # every response completed before the export is repeated exactly as it was
        for path, token, body, key, status, content in raws:
            again = c.post(path, json=body, headers={"Authorization": f"Bearer {token}", "Idempotency-Key": key})
            assert again.status_code == status, (path, key, again.status_code, status)
            assert again.content == content, (path, key, again.content, content)
        # the world's own last request replays as stage 1 sent it
        (path, token, body, key), (status, answer) = last
        again = c.post(path, json=body, headers={"Authorization": f"Bearer {token}", "Idempotency-Key": key})
        assert (again.status_code, again.json()) == (status, answer)
    finally:
        c.close()
    # ledger X5/C-D7: after an older-stage import as_of is at least the document's highest day
    s = Svc(BASE)
    top = s.summary(world.ops).expect(200)["day"]
    assert top >= 1
    for path in ("/exposures", "/summary"):
        s.call("GET", path, world.ops, params={"as_of": top - 1}).expect(422, "validation_failed")
        s.call("GET", path, world.ops, params={"as_of": top}).expect(200)
    dep0 = next(iter(world.deployments))
    s.call("GET", f"/deployments/{dep0}", world.ops, params={"as_of": top - 1}).expect(422, "validation_failed")
    s.call("GET", f"/deployments/{dep0}", world.ops, params={"as_of": top}).expect(200)
    # stage 4 (F-D8): the same floor for `known` and for late scans
    s.call("GET", "/summary", world.ops, params={"as_of": top, "known": top}).expect(200)
    s.call("GET", "/summary", world.ops, params={"as_of": top - 1, "known": top}).expect(422)
    cur = s.deployment(dep0, world.ops).expect(200)["deployment"]
    items = [(x["ecosystem"], x["package"], x["version"]) for x in cur["packages"]]
    s.scan_items(dep0, items, top - 1, token=world.scanner).expect(409, "stale_time")
    s.close()
    # new reads show plain
    s = Svc(BASE)
    dep = next(iter(world.deployments))
    d = s.deployment(dep, world.ops).expect(200)["deployment"]
    assert d["packages"], "the deployment lost its packages"
    assert all(p["ecosystem"] == "plain" for p in d["packages"]), d
    ex = s.all_exposures(world.ops)
    assert ex and all(e["ecosystem"] == "plain" for e in ex)
    s.close()
    # the quarter continues where it stopped, against the service under test
    http2 = w1.Http(BASE)
    world.service = http2
    try:
        world.play()
        w1.audit(world)
        assert http2.slowest < 1.0
    finally:
        http2.close()


def test_X2_highest_day_plans_and_tokens_survive_the_transfer(stage1):
    world, doc, raws, last, http1 = _play_and_export(
        stage1, 5, 9, deployments=15, teams=3, packages=8, advisories=30, days=20)
    http1.close()
    assert _import(doc).status == 204
    s = Svc(BASE)
    summary = s.summary(world.ops).expect(200)
    assert summary["day"] == world.accepted
    # plans of the played days exist; the next day is free
    s.plan(world.day - 1, 3, token=world.ops).expect(409, "already_planned")
    s.release("x2-after", "1.0.0", world.accepted - 1, token=world.feed).expect(409, "stale_time")
    s.release("x2-after", "1.0.0", world.accepted, token=world.feed).expect(201)
    # tokens: current ones work, the retired ones do not (rotations are part of the state)
    for old in list(world.renamed):
        assert s.call("GET", "/summary", old).status == 401
    for team, tok in world.team_tokens.items():
        s.call("GET", "/exposures", tok).expect(200)
    s.close()


def test_X3_tampered_stage1_document_is_422(stage1):
    world, doc, raws, last, http1 = _play_and_export(
        stage1, 4, 5, deployments=12, teams=3, packages=8, advisories=20, days=12)
    http1.close()
    before = Svc(BASE)
    before.reset().expect(204)
    ref = before.summary().json
    for mutate in (lambda d: d.update(extra=1) if isinstance(d, dict) else None,
                   lambda d: d.pop(next(iter(d))) if isinstance(d, dict) else None):
        bad = copy.deepcopy(doc)
        mutate(bad)
        _import(bad).expect(422, "validation_failed")
    assert before.summary().json == ref
    # and a value changed deep inside
    def first_str(node, path=()):
        if isinstance(node, dict):
            for k, v in node.items():
                r = first_str(v, path + (k,))
                if r:
                    return r
        elif isinstance(node, list):
            for i, v in enumerate(node):
                r = first_str(v, path + (i,))
                if r:
                    return r
        elif isinstance(node, str) and node:
            return path
        return None
    p = first_str(doc)
    if p:
        bad = copy.deepcopy(doc)
        cur = bad
        for k in p[:-1]:
            cur = cur[k]
        cur[p[-1]] += "x"
        _import(bad).expect(422, "validation_failed")
    assert before.summary().json == ref
    before.close()
