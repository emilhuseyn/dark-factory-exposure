"""Stage 2 ledger P4/R15: full data volume with four ecosystems, yanks and freezes; every answer
under 1 s with 50 in flight; plans obey the slot rules at volume; filtered reads stay fast."""
from __future__ import annotations

import random
import time

import pytest

import vers
from helpers import OPS, Svc, check_rules2, rng
from test_load import PERDEP, PKGS, VERS, ADVS, build_fleet, parallel

ECO_OF = ["plain", "wren", "heron", "crane"]


def version_text(eco: str, k: int) -> str:
    return {"plain": f"1.{k}.0", "wren": f"1.{k}.0", "heron": f"1.{k}", "crane": f"1.{k}-1"}[eco]


def respell(eco: str, text: str, r) -> str:
    if eco == "wren":
        return text + "+build.1" if r.random() < 0.2 else text
    if eco == "heron":
        return text + ".0" if r.random() < 0.2 else text
    if eco == "crane":
        return "0:" + text if r.random() < 0.2 else text
    return text


@pytest.fixture(scope="module")
def big2():
    r = random.Random(77)
    s = Svc(timeout=30)
    body = build_fleet(r)
    s.reset(body).expect(204)
    pk = [(ECO_OF[i % 4], f"lib{i // 4 + 1:03}") for i in range(PKGS)]       # every name is in a few ecosystems
    for res in parallel(lambda c, x: c.rel(x[0][0], x[0][1], version_text(x[0][0], x[1]), 0),
                        [(p, k) for p in pk for k in range(VERS)]):
        assert res.status == 201, res
    advisories = {}
    for i in range(ADVS):
        eco, name = r.choice(pk)
        a = r.randrange(VERS - 1)
        b = r.randrange(a + 1, VERS)
        advisories[f"ADV-{i + 1:04}"] = (eco, name, [rng(version_text(eco, a), version_text(eco, b))],
                                         r.randint(0, 100), r.randint(0, 1000))
    for res in parallel(lambda c, kv: c.adv(kv[0], kv[1][0], kv[1][1], kv[1][2], kv[1][3], kv[1][4], 0),
                        list(advisories.items())):
        assert res.status == 201, res
    running = {}
    scans = []
    for d in body["deployments"]:
        chosen = r.sample(pk, PERDEP)
        items = []
        run = {}
        for eco, name in chosen:
            k = r.randrange(VERS)
            text = respell(eco, version_text(eco, k), r)
            items.append((eco, name, text))
            run[(eco, name)] = text
        running[d["deployment_id"]] = run
        scans.append((d["deployment_id"], items))
    for res in parallel(lambda c, x: c.scan_items(x[0], x[1], 0), scans):
        assert res.status == 200, res
    yanks = []
    for eco, name in r.sample(pk, 60):
        yanks.append((eco, name, version_text(eco, r.randrange(VERS))))
    for res in parallel(lambda c, x: c.yank(x[1], x[2], 0, ecosystem=x[0]), yanks):
        assert res.status == 200, res
    freezes = [(d["deployment_id"], r.randint(0, 6), r.randint(0, 3)) for d in r.sample(body["deployments"], 100)]
    for res in parallel(lambda c, x: c.freeze(x[0], x[1], x[1] + x[2], 0), freezes):
        assert res.status == 201, res
    yield {"svc": s, "body": body, "pk": pk, "advisories": advisories, "running": running,
           "yanks": yanks, "freezes": freezes, "rng": r}
    s.close()


def test_P4_plan_at_full_volume_obeys_slot_rules_and_is_fast(big2):
    s = big2["svc"]
    windows = {d["deployment_id"]: d["windows"] for d in big2["body"]["deployments"]}
    releases = {p: [version_text(p[0], k) for k in range(VERS)] for p in big2["pk"]}
    ranges_by = {}
    for eco, name, rr, _, _ in big2["advisories"].values():
        ranges_by.setdefault((eco, name), []).append(rr)
    exposures = []
    for d, run in big2["running"].items():
        for (eco, name), ver in run.items():
            for rr in ranges_by.get((eco, name), ()):
                if vers.inside(eco, ver, rr):
                    exposures.append((d, (eco, name), ver, rr))
    frozen = {}
    for d, start, length in big2["freezes"]:
        frozen.setdefault(d, []).append((start, start + length))
    yanked = {(eco, name, vers.key(eco, v)) for eco, name, v in big2["yanks"]}
    for day, slots in ((0, 1000), (1, 18), (2, 6), (3, 40)):
        t = time.monotonic()
        resp = s.plan(day, slots)
        took = time.monotonic() - t
        assert took < 1.0, f"plan for day {day} took {took:.2f} s"
        plan = resp.expect(201)["plan"]
        check_rules2(plan, day, slots, windows, big2["running"], releases, exposures, frozen, yanked)


def test_R15_filtered_reads_and_fifty_in_flight_under_one_second(big2):
    s = big2["svc"]
    r = random.Random(3)
    deps = list(big2["running"])
    day = s.highest_day()
    ops = []
    for i in range(300):
        k = i % 6
        if k == 0:
            ops.append(("ex", {"ecosystem": r.choice(ECO_OF), "limit": 50}))
        elif k == 1:
            ops.append(("ex", {"limit": 500}))
        elif k == 2:
            ops.append(("summary", None))
        elif k == 3:
            ops.append(("dep", r.choice(deps)))
        elif k == 4:
            d = r.choice(deps)
            items = []
            for eco, name in r.sample(big2["pk"], PERDEP):
                items.append((eco, name, version_text(eco, r.randrange(VERS))))
            ops.append(("scan", (d, items)))
        else:
            ops.append(("freeze", (r.choice(deps), day + r.randint(0, 3))))

    def run(c, op):
        kind, arg = op
        if kind == "ex":
            return c.exposures(**arg)
        if kind == "summary":
            return c.summary()
        if kind == "dep":
            return c.deployment(arg)
        if kind == "scan":
            return c.scan_items(arg[0], arg[1], day)
        return c.freeze(arg[0], arg[1], arg[1] + 2, day)

    res = parallel(run, ops, workers=50)
    bad = [x for x in res if x.status not in (200, 201)]
    assert not bad, bad[:3]
    slow = max(x.elapsed for x in res)
    assert slow < 1.0, f"slowest response {slow:.2f} s"


def test_P4_export_import_at_full_volume_with_stage2_state(big2):
    s = big2["svc"]
    before = (s.summary().json, s.all_exposures(ecosystem="heron"))
    t = time.monotonic()
    doc = s.export()
    assert doc.status == 200 and time.monotonic() - t < 1.0, f"export {time.monotonic() - t:.2f} s"
    t = time.monotonic()
    s.import_(doc.json).expect(204)
    assert time.monotonic() - t < 10
    assert (s.summary().json, s.all_exposures(ecosystem="heron")) == before
