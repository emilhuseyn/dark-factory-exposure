"""Ledger 7, 8, 10, 42 (after restart), 47, 9 (start time at volume): the image as the graders run it.

Builds the stage folder's Dockerfile, starts the image with -e PORT=<port> and a port mapping,
2 CPUs / 3 GiB, and kills it without giving the process a chance to shut down (docker kill -s KILL).
Needs docker (inside WSL2: bash tools/linux.sh python -m pytest .../test_docker.py).
Set EXPOSURE_DOCKER=0 to skip, EXPOSURE_STAGE_DIR to point at another folder.
"""
from __future__ import annotations

import os
import pathlib
import random
import shutil
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from helpers import FEED, OPS, SCAN, T1, Svc, fleet, rng

STAGE = pathlib.Path(os.environ.get("EXPOSURE_STAGE_DIR", pathlib.Path(__file__).resolve().parents[1]))
IMAGE = f"exposure-s1-tester:{uuid.uuid4().hex[:8]}"
HOST_PORT = int(os.environ.get("EXPOSURE_DOCKER_PORT", "18431"))
INNER_PORT = 7431          # any PORT: the service must honour it

pytestmark = pytest.mark.skipif(os.environ.get("EXPOSURE_DOCKER") == "0" or shutil.which("docker") is None,
                                reason="docker not available")


def sh(*args, check=True, timeout=900) -> subprocess.CompletedProcess:
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and p.returncode:
        raise AssertionError(f"{' '.join(args)} failed ({p.returncode}): {p.stdout[-800:]} {p.stderr[-800:]}")
    return p


@pytest.fixture(scope="module")
def image():
    sh("docker", "build", "-t", IMAGE, str(STAGE), timeout=1500)
    yield IMAGE
    sh("docker", "rmi", "-f", IMAGE, check=False)


class Box:
    def __init__(self, image, env=None, port=HOST_PORT):
        self.name = f"exposure-s1-{uuid.uuid4().hex[:8]}"
        self.port = port
        self.url = f"http://127.0.0.1:{port}"
        args = ["docker", "run", "-d", "--name", self.name, "-e", f"PORT={INNER_PORT}",
                "-p", f"{port}:{INNER_PORT}", "--cpus", "2", "--memory", "3g"]
        for k, v in (env or {}).items():
            args += ["-e", f"{k}={v}"]
        sh(*args, image)

    def wait(self, limit=60.0) -> float:
        t = time.monotonic()
        while time.monotonic() - t < limit:
            try:
                if httpx.get(self.url + "/health", timeout=1.0).status_code == 200:
                    return time.monotonic() - t
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        logs = sh("docker", "logs", "--tail", "40", self.name, check=False)
        raise AssertionError(f"no healthy response within {limit:g} s; logs: {logs.stdout[-600:]}{logs.stderr[-600:]}")

    def kill9(self):
        sh("docker", "kill", "--signal", "KILL", self.name)

    def start(self) -> float:
        sh("docker", "start", self.name)
        return self.wait()

    def stop(self):
        sh("docker", "rm", "-f", self.name, check=False)


@pytest.fixture
def box(image):
    b = Box(image)
    b.wait()
    yield b
    b.stop()


def svc_of(b):
    return Svc(b.url)


# ---- L47 / L7 files --------------------------------------------------------------------------

def test_L47_L7_folder_is_self_contained():
    """Job rule: stage-1/ holds the source, a Dockerfile and a RUN.md; no .git; LF endings."""
    assert (STAGE / "Dockerfile").is_file(), "Dockerfile missing"
    assert (STAGE / "RUN.md").is_file(), "RUN.md missing"
    assert not any(p.name == ".git" for p in STAGE.rglob(".git")), ".git inside the stage folder"
    run = (STAGE / "RUN.md").read_text(encoding="utf-8", errors="replace")
    assert "docker build" in run and "docker run" in run and "PORT" in run
    crlf = []
    for p in STAGE.rglob("*"):
        if p.is_file() and ".git" not in p.parts and "__pycache__" not in p.parts \
                and p.suffix not in (".png", ".jpg", ".gz", ".zip", ".db", ".pyc"):
            data = p.read_bytes()
            if b"\0" not in data and b"\r\n" in data:
                crlf.append(str(p.relative_to(STAGE)))
    assert not crlf, f"CRLF line endings in {crlf}"


# ---- L7 / L8 ---------------------------------------------------------------------------------

def test_L7_L8_builds_starts_on_PORT_and_is_healthy_under_60s(image):
    """§2: the image started with -e PORT=<port> and a port mapping is healthy within 60 s."""
    b = Box(image)
    try:
        took = b.wait(60)
        assert took < 60
        assert httpx.get(b.url + "/health", timeout=2).status_code == 200
        s = svc_of(b)
        s.reset().expect(204)
        s.release("p", "1.0.0", 0).expect(201)
        s.close()
    finally:
        b.stop()


def test_L7_runs_with_no_outbound_network(image):
    """§2: runtime networking has no outbound access: the service starts and works on an
    internal-only docker network (reached by container IP)."""
    net = f"exposure-s1-internal-{uuid.uuid4().hex[:6]}"
    name = f"exposure-s1-{uuid.uuid4().hex[:8]}"
    sh("docker", "network", "create", "--internal", net)
    try:
        sh("docker", "run", "-d", "--name", name, "--network", net, "-e", f"PORT={INNER_PORT}",
           "--cpus", "2", "--memory", "3g", image)
        ip = sh("docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", name).stdout.strip()
        url = f"http://{ip}:{INNER_PORT}"
        ok = False
        t = time.monotonic()
        while time.monotonic() - t < 60:
            try:
                if httpx.get(url + "/health", timeout=1).status_code == 200:
                    ok = True
                    break
            except httpx.HTTPError:
                time.sleep(0.2)
        if not ok:
            running = sh("docker", "inspect", "-f", "{{.State.Running}}", name).stdout.strip()
            if running == "true" and not _reachable_from_host(ip):
                pytest.skip("container IP is not reachable from this host")
            logs = sh("docker", "logs", "--tail", "40", name, check=False)
            raise AssertionError(f"not healthy without network: {logs.stdout[-500:]}{logs.stderr[-500:]}")
        s = Svc(url)
        s.reset().expect(204)
        s.release("p", "1.0.0", 0).expect(201)
        s.close()
    finally:
        sh("docker", "rm", "-f", name, check=False)
        sh("docker", "network", "rm", net, check=False)


def _reachable_from_host(ip):
    p = subprocess.run(["ping", "-c", "1", "-W", "1", ip], capture_output=True)
    return p.returncode == 0


def test_L8_other_port_value(image):
    """§2: the port comes from PORT (a different value works too)."""
    name = f"exposure-s1-{uuid.uuid4().hex[:8]}"
    sh("docker", "run", "-d", "--name", name, "-e", "PORT=9090", "-p", f"{HOST_PORT + 1}:9090", image)
    try:
        t = time.monotonic()
        while time.monotonic() - t < 60:
            try:
                if httpx.get(f"http://127.0.0.1:{HOST_PORT + 1}/health", timeout=1).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.2)
        raise AssertionError("not healthy on PORT=9090")
    finally:
        sh("docker", "rm", "-f", name, check=False)


# ---- L10 durability --------------------------------------------------------------------------

def _populate(s):
    s.reset().expect(204)
    for v in ("1.0.0", "1.1.0", "1.2.0"):
        s.release("libz", v, 1).expect(201)
    s.advisory("A1", "libz", [rng("1.0.0", "1.2.0")], 75, 120, 1).expect(201)
    s.scan("d1", {"libz": "1.0.0"}, 3).expect(200)
    s.scan("d2", {"libz": "1.1.0"}, 3).expect(200)
    s.change("d1", 4, criticality=5, windows=[2, 5]).expect(200)
    s.exploit("A1", 5).expect(200)
    s.tokens(5, team_id="t1", token="t1-rotated").expect(200)
    s.tokens(5, role="scanner", token="scan-rotated").expect(200)
    s.call("POST", "/releases", FEED, {"package": "keyed", "version": "1.0.0", "day": 6}, key="kept").expect(201)
    s.plan(7, 2).expect(201)
    s.call("POST", "/plans", OPS, {"day": 8, "slots": 1}, key="plankey").expect(201)
    s.call("POST", "/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 8},
           key="refused").expect(409, "already_released")


def _view(s):
    return {
        "deps": [s.deployment(d).json for d in ("d1", "d2", "d3", "d10")],
        "exposures": s.all_exposures(), "summary": s.summary().json,
        "adv": s.get_advisory("A1").json,
        "t1-old": s.call("GET", "/deployments/d1", T1).status,
        "t1-new": s.call("GET", "/deployments/d1", "t1-rotated").status,
        "scan-old": s.scan("d1", {"libz": "1.0.0"}, 9, token=SCAN).status,
        "feed": s.call("GET", "/summary", FEED).status,
    }


def test_L10_L42_kill9_restart_keeps_state_and_replays(box):
    """§2: state survives a restart that gives the process no chance to shut down; §12: a repeat
    is recognised after a restart."""
    s = svc_of(box)
    _populate(s)
    first_kept = s.call("POST", "/releases", FEED, {"package": "keyed", "version": "1.0.0", "day": 6}, key="kept")
    first_plan = s.call("POST", "/plans", OPS, {"day": 8, "slots": 1}, key="plankey")
    first_refused = s.call("POST", "/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 8}, key="refused")
    before = _view(s)
    s.close()
    box.kill9()
    box.start()
    s = svc_of(box)
    assert _view(s) == before
    again = s.call("POST", "/releases", FEED, {"package": "keyed", "version": "1.0.0", "day": 6}, key="kept")
    assert (again.status, again.json) == (first_kept.status, first_kept.json)
    again = s.call("POST", "/plans", OPS, {"day": 8, "slots": 1}, key="plankey")
    assert (again.status, again.json) == (first_plan.status, first_plan.json)
    again = s.call("POST", "/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 8}, key="refused")
    assert (again.status, again.json) == (first_refused.status, first_refused.json)
    s.call("POST", "/releases", FEED, {"package": "keyed", "version": "9.9.9", "day": 6},
           key="kept").expect(409, "idempotency_key_reuse")
    s.plan(8, 2).expect(409, "already_planned")
    assert s.highest_day() == 8
    s.release("keyed", "1.0.1", 7).expect(409, "stale_time")
    s.tokens(8, team_id="t2", token="t1-rotated").expect(409, "token_taken")
    s.close()


def test_L10_kill_immediately_after_each_response(box):
    """§2: every response the service has sent stays true after a restart, however soon the kill comes."""
    s = svc_of(box)
    s.reset().expect(204)
    sent = []
    for i in range(6):
        pkg = f"kp{i}"
        key = f"kill-{i}"
        r = s.call("POST", "/releases", FEED, {"package": pkg, "version": "1.0.0", "day": i}, key=key)
        r.expect(201)
        sent.append((pkg, key, i, r.json))
        s.close()
        box.kill9()
        box.start()
        s = svc_of(box)
        for p, k, d, j in sent:
            rr = s.call("POST", "/releases", FEED, {"package": p, "version": "1.0.0", "day": d}, key=k)
            assert (rr.status, rr.json) == (201, j), (i, p, rr)
            s.scan("d1", {p: "1.0.0"}, i).expect(200)         # released: known
    s.close()


def test_L10_kill_during_concurrent_writes(box):
    """Responses that reached a client are never lost; the highest day is not below any accepted day."""
    s = svc_of(box)
    s.reset().expect(204)
    done = []
    lock = threading.Lock()
    stop = threading.Event()

    def writer(n):
        c = Svc(box.url, timeout=5)
        i = 0
        while not stop.is_set():
            pkg = f"w{n}x{i}"
            try:
                r = c.call("POST", "/releases", FEED, {"package": pkg, "version": "1.0.0", "day": i},
                           key=f"{pkg}-key")
            except httpx.HTTPError:
                break
            if r.status == 201:
                with lock:
                    done.append((pkg, f"{pkg}-key", i, r.json))
            i += 1
        c.close()

    threads = [threading.Thread(target=writer, args=(n,)) for n in range(16)]
    for t in threads:
        t.start()
    time.sleep(1.5)
    box.kill9()
    stop.set()
    for t in threads:
        t.join(timeout=20)
    assert done, "no write completed before the kill"
    box.start()
    s = svc_of(box)
    top = max(d for _, _, d, _ in done)
    assert s.highest_day() >= top
    for pkg, key, day, js in done:
        rr = s.call("POST", "/releases", FEED, {"package": pkg, "version": "1.0.0", "day": day}, key=key)
        assert (rr.status, rr.json) == (201, js), (pkg, rr)
    s.close()


def test_L9_L10_start_time_and_state_at_full_volume(image):
    """§2: start to first healthy response ≤ 60 s with the full data volume on disk."""
    from test_load import build_fleet, PKGS, VERS, ADVS, PERDEP, parallel
    b = Box(image, port=HOST_PORT + 2)
    try:
        b.wait()
        r = random.Random(5)
        s = Svc(b.url, timeout=30)
        body = build_fleet(r)
        s.reset(body).expect(204)
        names = [f"lib{i + 1:03}" for i in range(PKGS)]
        versions = [f"1.{k}.0" for k in range(VERS)]
        for res in parallel(lambda c, nv: Svc.release(c, nv[0], nv[1], 0), [(n, v) for n in names for v in versions], base=b.url):
            assert res.status == 201
        advs = []
        for i in range(ADVS):
            a = r.randrange(VERS - 1)
            advs.append((f"ADV-{i + 1:04}", r.choice(names), [rng(f"1.{a}.0", f"1.{r.randrange(a + 1, VERS)}.0")],
                         r.randint(0, 100), r.randint(0, 1000)))
        for res in parallel(lambda c, x: c.advisory(x[0], x[1], x[2], x[3], x[4], 0), advs, base=b.url):
            assert res.status == 201
        scans = [(d["deployment_id"], {p: r.choice(versions) for p in r.sample(names, PERDEP)})
                 for d in body["deployments"]]
        for res in parallel(lambda c, x: c.scan(x[0], x[1], 0), scans, base=b.url):
            assert res.status == 200
        for day in range(1, 6):
            s.plan(day, 1000).expect(201)
        before = (s.summary().json, s.all_exposures(), s.deployment("d001").json)
        s.close()
        b.kill9()
        took = b.start()
        assert took < 60, f"start took {took:.1f} s"
        s = Svc(b.url, timeout=30)
        t = time.monotonic()
        after = (s.summary().json, s.all_exposures(), s.deployment("d001").json)
        assert after == before
        s.plan(5, 1000).expect(409, "already_planned")
        s.close()
        print(f"start after kill with full volume: {took:.1f} s")
    finally:
        b.stop()


def test_L53_L59_reset_and_import_are_durable_across_kill9(box):
    """Ledger 53/59: reset is durable and clears token history, keys and plans; import is durable."""
    s = svc_of(box)
    _populate(s)
    s.reset().expect(204)                                  # clears rotated tokens, keys, plans
    s.close()
    box.kill9()
    box.start()
    s = svc_of(box)
    assert s.summary().json == {"day": 0, "open_exposures": 0, "overdue": 0, "exploited_open": 0, "risk": 0}
    s.call("GET", "/deployments/d1", "t1-rotated").expect(401)
    s.call("GET", "/deployments/d1", T1).expect(200)
    s.plan(7, 2).expect(201)                               # no plan for day 7 survived
    s.tokens(7, team_id="t1", token="t1-rotated").expect(200)   # token history was cleared
    s.call("POST", "/releases", FEED, {"package": "other", "version": "1.0.0", "day": 7},
           key="kept").expect(201)                         # the old key "kept" is gone
    # import is durable
    _populate_after = s.export().expect(200)
    s.reset().expect(204)
    s.import_(_populate_after).expect(204)
    before = _view(s)
    s.close()
    box.kill9()
    box.start()
    s = svc_of(box)
    assert _view(s) == before
    s.close()


def _history_calls(s):
    """A small timeline (plain libz) with known as_of answers; returns the days to read."""
    s.reset().expect(204)
    for v in ("1.0.0", "1.1.0", "1.2.0"):
        s.release("libz", v, 0).expect(201)
    s.release("app", "1.0.0", 0, requires=[{"package": "libz", "range": {"introduced": None, "fixed": None}}]).expect(201)
    s.advisory("A1", "libz", [rng("1.0.0", "1.2.0")], 75, 120, 0).expect(201)
    s.scan("d1", {"libz": "1.0.0"}, 1).expect(200)
    s.change("d1", 3, criticality=5).expect(200)
    s.exploit("A1", 4).expect(200)
    s.scan("d1", {"libz": "1.1.0", "app": "1.0.0"}, 6).expect(200)
    s.scan("d1", {"libz": "1.2.0"}, 9).expect(200)
    s.scan("d1", {"libz": "1.0.0", "app": "1.0.0"}, 12).expect(200)
    s.release("tick", "1.0.0", 20).expect(201)
    return list(range(0, 21))


def _past(s, days):
    return {(d, what): s.call("GET", path, OPS, params={"as_of": d}).json
            for d in days for what, path in (("ex", "/exposures"), ("sum", "/summary"), ("dep", "/deployments/d1"))}


def test_A6_L10_past_reads_survive_kill9_and_the_exact_bytes_are_the_same(box):
    """as_of reads are the same after a restart that gives the process no chance to shut down."""
    s = svc_of(box)
    days = _history_calls(s)
    before = _past(s, days)
    raw_before = {d: httpx.get(box.url + "/summary", params={"as_of": d}, headers={"Authorization": f"Bearer {OPS}"}).content
                  for d in days}
    assert before[(4, "sum")]["exploited_open"] == 1 and before[(2, "ex")]["exposures"][0]["exploited"] is False
    s.close()
    box.kill9()
    box.start()
    s = svc_of(box)
    assert _past(s, days) == before
    for d in days:
        assert httpx.get(box.url + "/summary", params={"as_of": d}, headers={"Authorization": f"Bearer {OPS}"}).content \
            == raw_before[d]
    s.scan("d1", {"libz": "1.2.0"}, 25).expect(200)                       # history goes on after the restart
    assert _past(s, days) == before
    s.close()


def test_A6_X6_past_reads_survive_export_import_inside_a_restarted_container(box):
    s = svc_of(box)
    days = _history_calls(s)
    before = _past(s, days)
    doc = s.export().expect(200)
    s.close()
    box.kill9()
    box.start()
    s = svc_of(box)
    s.reset().expect(204)
    s.import_(doc).expect(204)
    s.close()
    box.kill9()
    box.start()
    s = svc_of(box)
    assert _past(s, days) == before
    s.close()
