"""Stage 4 ledger X7 / X8 / F-D8: a stage-3 service's export imports into the stage-4 service.

Builds the frozen stage-3 folder (stage-3/ at ad2d5fc), plays the first days of a world_3 quarter against it
(requirements, `via`, yanks, freezes), exports, imports into the service under test (EXPOSURE_URL) and checks:
every earlier response replays byte for byte, advisories show `amended_day` / `withdrawn_day` null and exposures
`accepted_until` null, a scan dated before the document's highest day is 409 stale_time (even inside the 14 days),
`as_of` and `known` below it are 422, and the quarter continues.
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

from helpers import BASE, FEED, OPS, Svc, rng

HERE = pathlib.Path(__file__).resolve().parent


def _frozen(name):
    for base in (HERE.parents[1], pathlib.Path("/mnt/c/df-run/result"), pathlib.Path("C:/df-run/result")):
        if (base / name / "Dockerfile").is_file():
            return base / name
    return HERE.parents[1] / name


STAGE3 = pathlib.Path(os.environ.get("EXPOSURE_STAGE3_DIR", _frozen("stage-3")))
PORT = int(os.environ.get("EXPOSURE_STAGE3_PORT", "18603"))
WORLD_DIRS = [os.environ.get("EXPOSURE_WORLD_DIR", ""),
              "/mnt/c/df-run/starfield-buildathon-2026/challenges/exposure/test",
              "C:/df-run/starfield-buildathon-2026/challenges/exposure/test"]

pytestmark = pytest.mark.skipif(os.environ.get("EXPOSURE_DOCKER") == "0" or shutil.which("docker") is None,
                                reason="docker not available")


def world_3():
    for c in WORLD_DIRS:
        if c and (pathlib.Path(c) / "world_3.py").is_file():
            if c not in sys.path:
                sys.path.insert(0, c)
            import world_3
            return world_3
    pytest.skip("world_3.py not found (set EXPOSURE_WORLD_DIR)")


def sh(*args, check=True, timeout=1500):
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and p.returncode:
        raise AssertionError(f"{' '.join(args)} failed: {p.stdout[-600:]} {p.stderr[-600:]}")
    return p


@pytest.fixture(scope="module")
def stage3():
    """A running stage-3 service, built from the frozen stage-3 folder."""
    assert (STAGE3 / "Dockerfile").is_file(), f"no stage-3 folder at {STAGE3}"
    image = f"exposure-s3-frozen:{uuid.uuid4().hex[:6]}"
    sh("docker", "build", "-t", image, str(STAGE3))
    name = f"exposure-x7-{uuid.uuid4().hex[:6]}"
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
            raise AssertionError("stage-3 service did not become healthy")
        yield url
    finally:
        sh("docker", "rm", "-f", name, check=False)
        sh("docker", "rmi", "-f", image, check=False)


def _play_and_export(url, seed, days_played, **kw):
    w3 = world_3()
    http = w3.Http(url)
    world = w3.World(w3.make_quarter(seed, **kw), http, 3)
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

    assert post("/releases", world.feed, {"ecosystem": "wren", "package": "x7lib", "version": "1.0.0", "day": day},
                "x7-lib").status_code == 201
    assert post("/releases", world.feed, {"ecosystem": "wren", "package": "x7app", "version": "1.0.0", "day": day,
                                          "requires": [{"package": "x7lib", "range": {"introduced": None, "fixed": None}}]},
                "x7-app").status_code == 201
    assert post("/releases", world.feed, {"ecosystem": "wren", "package": "x7lib", "version": "1.0.0+b", "day": day},
                "x7-dup").status_code == 409
    assert post("/yanks", world.feed, {"ecosystem": "wren", "package": "x7lib", "version": "1.0.0", "day": day},
                "x7-yank").status_code == 200
    assert post("/freezes", world.ops, {"deployment_id": dep, "from": day + 500, "until": day + 501, "day": day},
                "x7-freeze").status_code == 201
    assert post("/freezes", world.ops, {"deployment_id": "no-such", "from": day, "until": day, "day": day},
                "x7-freeze-404").status_code == 404
    assert post("/releases", world.feed, {"package": "x7old", "version": "1.0.0", "day": max(0, day - 1)},
                "x7-stale").status_code in (201, 409)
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


def test_X7_stage3_export_imports_replays_byte_for_byte_and_the_quarter_continues(stage3):
    w3 = world_3()
    world, doc, raws, top, http = _play_and_export(stage3, 3, 12, deployments=25, teams=4, packages=15,
                                                    advisories=60, days=30)
    http.close()
    assert top >= 2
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
    assert ex and all(e["accepted_until"] is None and isinstance(e["via"], list) for e in ex)
    some = next(iter(world.advisories))
    a = s.get_advisory(some, world.ops).expect(200)["advisory"]
    assert a["amended_day"] is None and a["withdrawn_day"] is None
    s.close()
    http2 = w3.Http(BASE)
    world.service = http2
    try:
        world.play()
        w3.audit(world)                       # past reads of the usual days: the stage-3 document carries full history
        assert http2.slowest < 1.0
    finally:
        http2.close()


def test_X7_F_D8_floors_for_late_scans_as_of_and_known(stage3):
    world, doc, raws, top, http = _play_and_export(stage3, 5, 10, deployments=15, teams=3, packages=12,
                                                    advisories=30, days=20)
    http.close()
    assert top >= 3
    assert _import(doc).status == 204
    s = Svc(BASE)
    dep = next(iter(world.deployments))
    for path in ("/exposures", "/summary"):
        for day in (0, top - 1):
            # as_of is NOT floored after a stage-3 import: the document carries the whole history
            s.call("GET", path, world.ops, params={"as_of": day}).expect(200)
            s.call("GET", path, world.ops, params={"as_of": day, "known": top}).expect(200)
            # known below the floor is 422
            s.call("GET", path, world.ops, params={"as_of": day, "known": day}).expect(422, "validation_failed")
        s.call("GET", path, world.ops, params={"as_of": top, "known": top}).expect(200)
        s.call("GET", path, world.ops, params={"as_of": top + 1}).expect(422)
    # a scan dated before the highest day is stale_time, even inside the 14 days a late scan may lag
    def pk():
        d = s.deployment(dep, world.ops).expect(200)["deployment"]
        return {p["package"]: p["version"] for p in d["packages"]}
    now = pk()
    items = [(x["ecosystem"], x["package"], x["version"])
             for x in s.deployment(dep, world.ops).expect(200)["deployment"]["packages"]]
    for late in (top - 1, max(0, top - 3)):
        if late < top:
            s.scan_items(dep, items, late, token=world.scanner).expect(409, "stale_time")
    s.scan_items(dep, items, top, token=world.scanner).expect(200)
    assert pk() == now
    # the floor is kept after more history
    s.release("x7-later", "1.0.0", top + 3, token=world.feed).expect(201)
    s.call("GET", "/summary", world.ops, params={"as_of": top - 1, "known": top - 1}).expect(422)
    s.call("GET", "/summary", world.ops, params={"as_of": top + 3, "known": top + 3}).expect(200)
    # a scan after the floor may be late again, inside the 14 days
    s.scan_items(dep, items, top + 1, token=world.scanner).expect(200)
    s.close()


def test_X7_X8_new_features_after_an_import_and_the_own_export_keeps_every_read(stage3):
    world, doc, raws, top, http = _play_and_export(stage3, 7, 8, deployments=12, teams=3, packages=9,
                                                    advisories=24, days=16)
    http.close()
    assert _import(doc).status == 204
    s = Svc(BASE, timeout=30)
    adv = next(iter(world.advisories))
    s.amend(adv, top + 1, severity=95, token=world.feed).expect(200)
    other = [a for a in world.advisories if a != adv and world.advisories[a].get("exploited_day") is None]
    if other:
        s.exploit(other[0], top + 2, token=world.feed, since=top).expect(200)
    s.release("x8-tick", "1.0.0", top + 3, token=world.feed).expect(201)
    reads = {(a, k): (s.exposures_at(a, k, token=world.ops), s.summary_at(a, k, token=world.ops).json)
             for a, k in ((top, None), (top, top), (top + 1, top + 1), (top + 1, top + 3), (top + 2, top + 3), (top + 3, None))}
    doc2 = s.export().expect(200)
    s.reset().expect(204)
    s.import_(doc2).expect(204)
    after = {(a, k): (s.exposures_at(a, k, token=world.ops), s.summary_at(a, k, token=world.ops).json) for a, k in reads}
    assert after == reads
    s.call("GET", "/summary", world.ops, params={"as_of": top - 1, "known": top - 1}).expect(422)   # the floor is exported too
    s.scan_items(next(iter(world.deployments)), [], top - 1, token=world.scanner).expect(409, "stale_time")
    s.close()


def test_X7_tampered_stage3_document_is_422(stage3):
    world, doc, raws, top, http = _play_and_export(stage3, 4, 5, deployments=12, teams=3, packages=9,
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


# ---- the floors are durable, carried by a later export, cleared by reset ---------------------------------

from test_docker import Box, image  # noqa: E402,F401  (the stage-4 image fixture and container helper)


def test_X8_F_D8_floors_survive_a_kill9_restart_a_later_export_and_are_cleared_by_reset(stage3, image):
    world, doc, raws, top, http = _play_and_export(stage3, 6, 8, deployments=12, teams=3, packages=9,
                                                    advisories=24, days=16)
    http.close()
    assert top >= 2
    box = Box(image, port=18438)
    dep = next(iter(world.deployments))
    try:
        box.wait()
        s = Svc(box.url, timeout=30)
        s.import_(doc).expect(204)

        def floors_ok(svc):
            for path in ("/exposures", "/summary"):
                svc.call("GET", path, world.ops, params={"as_of": top - 1, "known": top - 1}).expect(422, "validation_failed")
                svc.call("GET", path, world.ops, params={"as_of": top - 1, "known": top}).expect(200)
                svc.call("GET", path, world.ops, params={"as_of": top}).expect(200)
            svc.scan_items(dep, [], top - 1, token=world.scanner).expect(409, "stale_time")

        floors_ok(s)
        s.close()
        box.kill9()
        box.start()
        s = Svc(box.url, timeout=30)
        floors_ok(s)                                        # journalled: survives the restart
        later = s.export().expect(200)
        s.reset().expect(204)                               # reset clears it
        s.import_(later).expect(204)
        floors_ok(s)                                        # a later export carries the floor
        s.close()
        box.kill9()
        box.start()
        s = Svc(box.url, timeout=30)
        floors_ok(s)
        s.reset().expect(204)
        s.release("after-reset", "1.0.0", 3).expect(201)
        s.call("GET", "/summary", OPS, params={"as_of": 0}).expect(200)      # no floor after a reset
        s.call("GET", "/summary", OPS, params={"as_of": 3, "known": 3}).expect(200)
        s.close()
    finally:
        box.stop()
