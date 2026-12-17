"""Ledger 9 (and 6, 44, 43 at volume): the data volume of spec §2, 50 requests in flight, every
answer under 1 s (10 s for reset/import); plans at volume obey rules 3/4."""
from __future__ import annotations

import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from helpers import OPS, SCAN, FEED, Svc, V, check_rules, inside, rng

TEAMS, DEPS, PKGS, VERS, ADVS, PERDEP = 20, 300, 100, 30, 600, 30


def build_fleet(r):
    teams = [{"team_id": f"t{i + 1:02}", "token": f"team-token-{i + 1:02}"} for i in range(TEAMS)]
    deps = []
    for i in range(DEPS):
        k = r.random()
        w = [r.randrange(7)] if k < 0.4 else sorted(r.sample(range(7), 2)) if k < 0.8 else list(range(7))
        deps.append({"deployment_id": f"d{i + 1:03}", "team_id": r.choice(teams)["team_id"],
                     "criticality": r.randint(1, 5), "windows": w})
    return {"teams": teams, "deployments": deps, "feed_token": FEED, "scanner_token": SCAN,
            "ops_token": OPS}


def parallel(fn, items, workers=16, base=None):
    clients = [Svc(base, timeout=30) if base else Svc(timeout=30) for _ in range(workers)]
    local = threading.local()
    counter = [0]
    lock = threading.Lock()

    def one(item):
        if not hasattr(local, "c"):
            with lock:
                local.c = clients[counter[0] % workers]
                counter[0] += 1
        return fn(local.c, item)

    try:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(one, items))
    finally:
        for c in clients:
            c.close()


@pytest.fixture(scope="module")
def big():
    r = random.Random(20260101)
    s = Svc(timeout=30)
    body = build_fleet(r)
    t = time.monotonic()
    s.reset(body).expect(204)
    assert time.monotonic() - t < 10
    names = [f"lib{i + 1:03}" for i in range(PKGS)]
    versions = [f"1.{k}.0" for k in range(VERS)]
    releases = [(n, v) for n in names for v in versions]
    for res in parallel(lambda c, nv: c.release(nv[0], nv[1], 0), releases):
        assert res.status == 201, res
    advisories = {}
    for i in range(ADVS):
        name = r.choice(names)
        ranges = []
        for _ in range(r.choice((1, 1, 1, 2, 3))):
            a = r.randrange(VERS - 1)
            b = r.randrange(a + 1, VERS)
            ranges.append(rng(f"1.{a}.0", f"1.{b}.0"))
        advisories[f"ADV-{i + 1:04}"] = (name, ranges, r.randint(0, 100), r.randint(0, 1000))
    for res in parallel(lambda c, kv: c.advisory(kv[0], kv[1][0], kv[1][1], kv[1][2], kv[1][3], 0),
                        list(advisories.items())):
        assert res.status == 201, res
    running = {}
    for d in body["deployments"]:
        pk = r.sample(names, PERDEP)
        running[d["deployment_id"]] = {p: r.choice(versions) for p in pk}
    for res in parallel(lambda c, kv: c.scan(kv[0], kv[1], 0), list(running.items())):
        assert res.status == 200, res
    yield {"svc": s, "body": body, "names": names, "versions": versions, "advisories": advisories,
           "running": running, "rng": r}
    s.close()


def _model_exposures(big):
    out = []
    for d, pk in big["running"].items():
        for p, v in pk.items():
            for a, (name, ranges, _, _) in big["advisories"].items():
                if name == p and inside(v, ranges):
                    out.append((d, a))
    return sorted(out)


def test_L9_L2_state_at_full_volume_matches_my_model(big):
    s = big["svc"]
    got = [(e["deployment_id"], e["advisory_id"]) for e in s.all_exposures()]
    assert got == _model_exposures(big)
    j = s.summary().expect(200)
    assert j["open_exposures"] == len(got)
    risk = 0
    crit = {d["deployment_id"]: d["criticality"] for d in big["body"]["deployments"]}
    for d, a in got:
        risk += crit[d] * big["advisories"][a][2]
    assert j["risk"] == risk and j["overdue"] == 0 and j["exploited_open"] == 0


def test_L9_L3_L4_plan_at_full_volume(big):
    s = big["svc"]
    windows = {d["deployment_id"]: d["windows"] for d in big["body"]["deployments"]}
    rel = {p: set(big["versions"]) for p in big["names"]}
    exposures = []
    for d, pk in big["running"].items():
        for p, v in pk.items():
            for a, (name, ranges, _, _) in big["advisories"].items():
                if name == p and inside(v, ranges):
                    exposures.append((d, p, v, ranges))
    for day, slots in ((0, 1000), (1, 7)):
        t = time.monotonic()
        plan = s.plan(day, slots)
        assert time.monotonic() - t < 1.0, f"plan took {time.monotonic() - t:.2f} s"
        plan = plan.expect(201)["plan"]
        check_rules(plan, day, slots, windows, big["running"], rel, exposures)
    assert big["svc"].highest_day() == 1


def test_L9_L44_fifty_in_flight_all_under_one_second(big):
    s = big["svc"]
    r = random.Random(7)
    deps = list(big["running"])
    names, versions = big["names"], big["versions"]
    day = s.highest_day()
    ops = []
    for i in range(50 * 6):
        k = i % 6
        if k == 0:
            ops.append(("exposures", {"limit": 500}))
        elif k == 1:
            ops.append(("summary", None))
        elif k == 2:
            ops.append(("dep", r.choice(deps)))
        elif k == 3:
            ops.append(("depx", r.choice(deps)))
        elif k == 4:
            d = r.choice(deps)
            ops.append(("scan", (d, {p: r.choice(versions) for p in r.sample(names, PERDEP)})))
        else:
            ops.append(("advisory", i))

    def run(c, op):
        kind, arg = op
        if kind == "exposures":
            return c.exposures(**arg)
        if kind == "summary":
            return c.summary()
        if kind == "dep":
            return c.deployment(arg)
        if kind == "depx":
            return c.exposures(deployment_id=arg)
        if kind == "scan":
            return c.scan(arg[0], arg[1], day)
        return c.advisory(f"LOAD-{arg:05}", names[arg % PKGS],
                          [rng("1.3.0", "1.9.0")], arg % 101, arg % 1001, day)

    res = parallel(run, ops, workers=50)
    slow = max(x.elapsed for x in res)
    bad = [x for x in res if x.status not in (200, 201)]
    assert not bad, bad[:3]
    assert slow < 1.0, f"slowest response {slow:.2f} s"


def test_L9_L44_plan_while_readers_and_scanners_run(big):
    s = big["svc"]
    r = random.Random(11)
    deps = list(big["running"])
    names, versions = big["names"], big["versions"]
    base = s.highest_day()
    for step in range(1, 4):
        day = base + step
        ops = [("plan", None)] + [("exposures", None)] * 20 + [("summary", None)] * 10 + [
            ("scan", (r.choice(deps), {p: r.choice(versions) for p in r.sample(names, PERDEP)}))
            for _ in range(19)]

        def run(c, op, day=day):
            kind, arg = op
            if kind == "plan":
                return c.plan(day, 1000)
            if kind == "exposures":
                return c.exposures(limit=500)
            if kind == "summary":
                return c.summary()
            return c.scan(arg[0], arg[1], day)

        res = parallel(run, ops, workers=50)
        assert all(x.status in (200, 201) for x in res), [x for x in res if x.status not in (200, 201)][:3]
        assert max(x.elapsed for x in res) < 1.0, max(x.elapsed for x in res)


def test_L9_L43_export_import_at_full_volume(big):
    s = big["svc"]
    before = (s.summary().json, s.all_exposures())
    t = time.monotonic()
    doc = s.export()
    assert doc.status == 200 and time.monotonic() - t < 1.0, f"export {time.monotonic() - t:.2f} s (limit 1 s)"
    t = time.monotonic()
    s.import_(doc.json).expect(204)
    assert time.monotonic() - t < 10, f"import {time.monotonic() - t:.2f} s"
    assert (s.summary().json, s.all_exposures()) == before
    t = time.monotonic()
    s.reset(big["body"]).expect(204)
    assert time.monotonic() - t < 10
