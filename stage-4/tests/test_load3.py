"""Stage 3 ledger A6 / PL5 / R15 at full volume: 180 days of history, then reads of the past for any day.

300 deployments with 30 packages each, 100 packages with 30 releases (3,000), 600 advisories spread over
the days, requirements between packages, scans every day, yanks, freezes; then every kind of as_of read
for days spread over the 180 and 50 reads in flight must answer in under a second, and a plan too."""
from __future__ import annotations

import random
import time

import pytest

from helpers import OPS, Svc, rng
from test_load import DEPS, PERDEP, PKGS, VERS, build_fleet, parallel

ECO_OF = ["plain", "wren", "heron", "crane"]
DAYS = 180


def vtext(eco, k):
    return {"plain": f"1.{k}.0", "wren": f"1.{k}.0", "heron": f"1.{k}", "crane": f"1.{k}-1"}[eco]


@pytest.fixture(scope="module")
def history():
    r = random.Random(33)
    s = Svc(timeout=30)
    body = build_fleet(r)
    s.reset(body).expect(204)
    pk = [(ECO_OF[i % 4], f"lib{i // 4 + 1:03}") for i in range(PKGS)]
    rows = []
    for eco, name in pk:
        same_eco = [p for e, p in pk if e == eco and p != name]
        for k in range(VERS):
            needs = [{"package": d, "range": {"introduced": None if r.random() < 0.5 else vtext(eco, 0),
                                              "fixed": None if r.random() < 0.6 else vtext(eco, VERS - 1)}}
                     for d in r.sample(same_eco, r.randint(0, 2))] if k % 3 == 0 else []
            rows.append((eco, name, vtext(eco, k), needs))
    for res in parallel(lambda c, x: c.release(x[1], x[2], 0, ecosystem=x[0], requires=x[3]), rows):
        assert res.status == 201, res
    advisories, per_day = {}, {}
    for i in range(600):
        eco, name = r.choice(pk)
        a = r.randrange(VERS - 1)
        b = r.randrange(a + 1, VERS)
        day = r.randrange(DAYS)
        per_day.setdefault(day, []).append((f"ADV-{i + 1:04}", eco, name, [rng(vtext(eco, a), vtext(eco, b))],
                                            r.randint(0, 100), r.randint(0, 1000)))
    running = {}
    deps = [d["deployment_id"] for d in body["deployments"]]
    for day in range(DAYS):
        items = []
        if day == 0:        # every deployment runs 30 packages from the start
            for d in deps:
                running[d] = {key: vtext(key[0], r.randrange(VERS)) for key in r.sample(pk, PERDEP)}
                items.append((d, [(e, p, v) for (e, p), v in running[d].items()]))
        else:               # as in the world: a few percent of the deployments change a package or two each day
            for d in r.sample(deps, max(1, DEPS // 25)):
                cur = running[d]
                for key in r.sample(sorted(cur), 2):
                    cur[key] = vtext(key[0], r.randrange(VERS))
                items.append((d, [(e, p, v) for (e, p), v in cur.items()]))
        for res in parallel(lambda c, x: c.scan_items(x[0], x[1], day), items):
            assert res.status == 200, res
        for a in per_day.get(day, ()):
            assert s.adv(a[0], a[1], a[2], a[3], a[4], a[5], day).status == 201
        if day % 7 == 3:
            s.freeze(r.choice(deps), day + 1, day + 3, day).expect(201)
        if day % 11 == 5:
            eco, name = r.choice(pk)
            s.yank(name, vtext(eco, r.randrange(VERS)), day, ecosystem=eco).expect(200)
        s.plan(day, 18 if day % 7 < 5 else 6).expect(201)
    yield {"svc": s, "deps": deps, "pk": pk, "rng": r}
    s.close()


def test_A6_every_past_read_under_one_second_with_fifty_in_flight(history):
    s = history["svc"]
    r = random.Random(5)
    deps = history["deps"]
    ops = []
    for i in range(300):
        day = r.choice([0, 1, 17, 45, 90, 120, 150, 178, 179, r.randrange(DAYS)])
        kind = i % 4
        if kind == 0:
            ops.append(("ex", {"as_of": day, "limit": 500}))
        elif kind == 1:
            ops.append(("sum", day))
        elif kind == 2:
            ops.append(("dep", (r.choice(deps), day)))
        else:
            ops.append(("ex", {"as_of": day, "ecosystem": r.choice(ECO_OF), "limit": 50}))

    def run(c, op):
        kind, arg = op
        if kind == "ex":
            return c.exposures(**arg)
        if kind == "sum":
            return c.call("GET", "/summary", OPS, params={"as_of": arg})
        return c.call("GET", f"/deployments/{arg[0]}", OPS, params={"as_of": arg[1]})

    res = parallel(run, ops, workers=50)
    bad = [x for x in res if x.status != 200]
    assert not bad, bad[:3]
    slow = max(x.elapsed for x in res)
    assert slow < 1.0, f"slowest past read {slow:.2f} s"


def test_A6_paging_through_the_whole_past_of_a_day_is_complete_and_fast(history):
    s = history["svc"]
    for day in (60, 120, 179):
        t = time.monotonic()
        rows = s.all_exposures(as_of=day)
        took = time.monotonic() - t
        sm = s.call("GET", "/summary", OPS, params={"as_of": day}).expect(200)
        assert sm["open_exposures"] == len(rows) and sm["day"] == day
        assert [(e["deployment_id"], e["advisory_id"]) for e in rows] == sorted((e["deployment_id"], e["advisory_id"]) for e in rows)
        assert took < 5.0, f"{len(rows)} exposures of day {day} took {took:.2f} s over several pages"


def test_A6_the_highest_day_read_equals_no_as_of_at_volume(history):
    s = history["svc"]
    top = s.highest_day()
    assert s.all_exposures(as_of=top) == s.all_exposures()
    assert s.call("GET", "/summary", OPS, params={"as_of": top}).json == s.summary().json


def test_A6_export_and_import_at_full_volume_with_history(history):
    s = history["svc"]
    probe = [0, 60, 119, 179]
    before = {d: (s.call("GET", "/summary", OPS, params={"as_of": d}).json, s.all_exposures(as_of=d)) for d in probe}
    t = time.monotonic()
    doc = s.export()
    assert doc.status == 200 and time.monotonic() - t < 1.0, f"export {time.monotonic() - t:.2f} s"
    t = time.monotonic()
    s.import_(doc.json).expect(204)
    assert time.monotonic() - t < 10, f"import {time.monotonic() - t:.2f} s"
    after = {d: (s.call("GET", "/summary", OPS, params={"as_of": d}).json, s.all_exposures(as_of=d)) for d in probe}
    assert after == before


def test_PL5_a_plan_at_full_volume_with_requirements_answers_in_under_a_second(history):
    s = history["svc"]
    top = s.highest_day()
    for i, slots in enumerate((1000, 18, 6)):
        t = time.monotonic()
        resp = s.plan(top + 1 + i, slots)
        took = time.monotonic() - t
        assert resp.status == 201 and took < 1.0, f"plan took {took:.2f} s"
