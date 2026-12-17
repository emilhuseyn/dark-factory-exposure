"""Stage 3 ledger X4 / X5 / C-D7: a stage-2 service's export imports into the stage-3 service.

Builds the frozen stage-2 folder (stage-2/ at 95630f4), plays the first days of a world_2 quarter
against it (ecosystems, respelled versions, yanks, freezes), exports, imports into the service
under test (EXPOSURE_URL) and checks: every earlier response replays byte for byte, releases
require nothing (so every exposure's `via` is its own package), the ecosystems are kept, `as_of`
below the document's highest day is 422, and the quarter continues and audits clean.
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


STAGE2 = pathlib.Path(os.environ.get("EXPOSURE_STAGE2_DIR", _frozen("stage-2")))
PORT = int(os.environ.get("EXPOSURE_STAGE2_PORT", "18602"))
WORLD_DIRS = [os.environ.get("EXPOSURE_WORLD_DIR", ""),
              "/mnt/c/df-run/starfield-buildathon-2026/challenges/exposure/test",
              "C:/df-run/starfield-buildathon-2026/challenges/exposure/test"]

pytestmark = pytest.mark.skipif(os.environ.get("EXPOSURE_DOCKER") == "0" or shutil.which("docker") is None,
                                reason="docker not available")


def world_2():
    for c in WORLD_DIRS:
        if c and (pathlib.Path(c) / "world_2.py").is_file():
            if c not in sys.path:
                sys.path.insert(0, c)
            import world_2
            return world_2
    pytest.skip("world_2.py not found (set EXPOSURE_WORLD_DIR)")


def sh(*args, check=True, timeout=1500):
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and p.returncode:
        raise AssertionError(f"{' '.join(args)} failed: {p.stdout[-600:]} {p.stderr[-600:]}")
    return p


@pytest.fixture(scope="module")
def stage2():
    """A running stage-2 service built from the frozen stage-2 folder."""
    assert (STAGE2 / "Dockerfile").is_file(), f"no stage-2 folder at {STAGE2}"
    image = f"exposure-s2-frozen:{uuid.uuid4().hex[:6]}"
    sh("docker", "build", "-t", image, str(STAGE2))
    name = f"exposure-x4-{uuid.uuid4().hex[:6]}"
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
            raise AssertionError("stage-2 service did not become healthy")
        yield url
    finally:
        sh("docker", "rm", "-f", name, check=False)
        sh("docker", "rmi", "-f", image, check=False)


def _play_and_export(url, seed, days_played, **kw):
    w2 = world_2()
    http = w2.Http(url)
    world = w2.World(w2.make_quarter(seed, **kw), http, 2)
    for _ in range(days_played):
        world.step()
    c = httpx.Client(base_url=url, timeout=10)
    day = world.accepted
    dep = next(iter(world.deployments))
    raws = []

    def post(path, token, body, key):
        r = c.post(path, json=body, headers={"Authorization": f"Bearer {token}", "Idempotency-Key": key})
        raws.append((path, token, body, key, r.status_code, r.content))
        return r

    assert post("/releases", world.feed, {"ecosystem": "heron", "package": "x4pkg", "version": "1.0", "day": day},
                "x4-rel").status_code == 201
    assert post("/releases", world.feed, {"ecosystem": "heron", "package": "x4pkg", "version": "1.0.0", "day": day},
                "x4-dup").status_code == 409                                   # the same version, another spelling
    assert post("/yanks", world.feed, {"ecosystem": "heron", "package": "x4pkg", "version": "1.0.0", "day": day},
                "x4-yank").status_code == 200
    assert post("/yanks", world.feed, {"ecosystem": "heron", "package": "x4pkg", "version": "1.0", "day": day},
                "x4-yank-again").status_code == 409
    assert post("/freezes", world.ops, {"deployment_id": dep, "from": day + 500, "until": day + 501, "day": day},
                "x4-freeze").status_code == 201
    assert post("/freezes", world.ops, {"deployment_id": "no-such", "from": day, "until": day, "day": day},
                "x4-freeze-404").status_code == 404
    top = c.get("/summary", headers={"Authorization": f"Bearer {world.ops}"}).json()["day"]
    doc = c.get("/_test/export")
    assert doc.status_code == 200
    c.close()
    return world, doc.json(), raws, top, http


def _import(doc):
    s = Svc(BASE, timeout=30)
    r = s.import_(doc)
    s.close()
    return r


def test_X4_stage2_export_imports_replays_byte_for_byte_and_the_quarter_continues(stage2):
    w2 = world_2()
    world, doc, raws, top, http = _play_and_export(stage2, 3, 12, deployments=25, teams=4, packages=15,
                                                    advisories=60, days=30)
    http.close()
    r = _import(doc)
    assert r.status == 204, r
    c = httpx.Client(base_url=BASE, timeout=10)
    try:
        for path, token, body, key, status, content in raws:
            again = c.post(path, json=body, headers={"Authorization": f"Bearer {token}", "Idempotency-Key": key})
            assert again.status_code == status, (path, key, again.status_code, status)
            assert again.content == content, (path, key, again.content, content)
        (path, token, body, key), (status, answer) = world.last, world.last_answer
        again = c.post(path, json=body, headers={"Authorization": f"Bearer {token}", "Idempotency-Key": key})
        assert (again.status_code, again.json()) == (status, answer)
    finally:
        c.close()
    s = Svc(BASE)
    ex = s.all_exposures(world.ops)
    assert ex, "the imported fleet has open exposures"
    assert all(e["via"] == [e["package"]] for e in ex), "releases require nothing: every package is top-level"
    assert {e["ecosystem"] for e in ex} >= {"plain", "wren", "heron", "crane"} & {e["ecosystem"] for e in ex}
    assert len({e["ecosystem"] for e in ex}) >= 2, "the ecosystems were kept"
    dep = next(iter(world.deployments))
    d = s.deployment(dep, world.ops).expect(200)["deployment"]
    assert all("ecosystem" in p for p in d["packages"])
    s.close()
    http2 = w2.Http(BASE)
    world.service = http2
    try:
        world.play()
        w2.audit(world)
        assert http2.slowest < 1.0
    finally:
        http2.close()


def test_X5_as_of_below_the_documents_highest_day_is_422(stage2):
    world, doc, raws, top, http = _play_and_export(stage2, 5, 10, deployments=15, teams=3, packages=12,
                                                    advisories=30, days=20)
    http.close()
    assert top >= 2
    assert _import(doc).status == 204
    s = Svc(BASE)
    dep = next(iter(world.deployments))
    for path in ("/exposures", "/summary"):
        for day in (0, top - 1):
            s.call("GET", path, world.ops, params={"as_of": day}).expect(422, "validation_failed")
        s.call("GET", path, world.ops, params={"as_of": top}).expect(200)
        s.call("GET", path, world.ops, params={"as_of": top + 1}).expect(422, "validation_failed")
    for day in (0, top - 1):
        s.call("GET", f"/deployments/{dep}", world.ops, params={"as_of": day}).expect(422, "validation_failed")
    d = s.call("GET", f"/deployments/{dep}", world.ops, params={"as_of": top}).expect(200)["deployment"]
    assert d == s.deployment(dep, world.ops).expect(200)["deployment"]
    # stage 4 (F-D8): the same floor for `known` and for late scans
    for path in ("/exposures", "/summary"):
        s.call("GET", path, world.ops, params={"as_of": top, "known": top}).expect(200)
        s.call("GET", path, world.ops, params={"as_of": top - 1, "known": top}).expect(422)
    items = [(x["ecosystem"], x["package"], x["version"]) for x in d["packages"]]
    s.scan_items(dep, items, top - 1, token=world.scanner).expect(409, "stale_time")
    s.scan_items(dep, items, top, token=world.scanner).expect(200)
    # the highest day, plans and tokens survived; new history begins after the document
    s.plan(top, 3, token=world.ops).expect(409, "already_planned")
    s.release("x5-later", "1.0.0", top + 1, token=world.feed).expect(201)
    assert s.call("GET", "/summary", world.ops, params={"as_of": top + 1}).status == 200
    s.call("GET", "/summary", world.ops, params={"as_of": top - 1}).expect(422)
    s.close()


def test_X4_X6_the_imported_service_exports_and_reimports_with_history(stage2):
    world, doc, raws, top, http = _play_and_export(stage2, 7, 8, deployments=12, teams=3, packages=9,
                                                    advisories=24, days=16)
    http.close()
    assert _import(doc).status == 204
    s = Svc(BASE, timeout=30)
    s.release("x6-new", "1.0.0", top + 1, token=world.feed, ecosystem="wren",
              requires=[{"package": "x6-lib", "range": {"introduced": None, "fixed": None}}]).expect(201)
    before = {d: s.call("GET", "/summary", world.ops, params={"as_of": d}).json for d in (top, top + 1)}
    doc2 = s.export().expect(200)
    s.reset().expect(204)
    s.import_(doc2).expect(204)
    after = {d: s.call("GET", "/summary", world.ops, params={"as_of": d}).json for d in (top, top + 1)}
    assert before == after
    s.call("GET", "/summary", world.ops, params={"as_of": top - 1}).expect(422)
    s.release("x6-new", "1.0.0", top + 1, token=world.feed, ecosystem="wren").expect(409, "already_released")
    s.close()


def test_X4_tampered_stage2_document_is_422(stage2):
    world, doc, raws, top, http = _play_and_export(stage2, 4, 5, deployments=12, teams=3, packages=9,
                                                    advisories=20, days=12)
    http.close()
    s = Svc(BASE)
    s.reset().expect(204)
    ref = s.summary().json
    for mutate in (lambda d: d.update(extra=1), lambda d: d.pop(next(iter(d)))):
        bad = copy.deepcopy(doc)
        mutate(bad)
        _import(bad).expect(422, "validation_failed")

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
    bad = copy.deepcopy(doc)
    cur = bad
    for k in p[:-1]:
        cur = cur[k]
    cur[p[-1]] += "x"
    _import(bad).expect(422, "validation_failed")
    assert s.summary().json == ref
    s.close()


# ---- S3-9: the as_of floor is durable, carried by a later export, and cleared by reset ---------------

from test_docker import Box, image  # noqa: E402,F401  (the stage-3 image fixture and container helper)
from helpers import OPS as _OPS  # noqa: E402


def test_X5_S3_9_floor_survives_a_kill9_restart_a_later_export_and_is_cleared_by_reset(stage2, image):
    world, doc, raws, top, http = _play_and_export(stage2, 6, 8, deployments=12, teams=3, packages=9,
                                                    advisories=24, days=16)
    http.close()
    assert top >= 2
    box = Box(image, port=18436)
    try:
        box.wait()
        s = Svc(box.url, timeout=30)
        s.import_(doc).expect(204)

        def floor_ok(svc):
            for path in ("/exposures", "/summary"):
                svc.call("GET", path, world.ops, params={"as_of": top - 1}).expect(422, "validation_failed")
                svc.call("GET", path, world.ops, params={"as_of": top}).expect(200)

        floor_ok(s)
        s.close()
        box.kill9()
        box.start()
        s = Svc(box.url, timeout=30)
        floor_ok(s)                                        # journalled: survives the restart
        later = s.export().expect(200)
        s.reset().expect(204)                              # reset clears it
        s.import_(later).expect(204)
        floor_ok(s)                                        # a later export carries the floor
        s.close()
        box.kill9()
        box.start()
        s = Svc(box.url, timeout=30)
        floor_ok(s)
        s.reset().expect(204)
        s.release("after-reset", "1.0.0", 3).expect(201)
        s.call("GET", "/summary", _OPS, params={"as_of": 0}).expect(200)      # no floor after a reset
        s.call("GET", "/summary", _OPS, params={"as_of": 3}).expect(200)
        s.close()
    finally:
        box.stop()
