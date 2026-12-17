"""Ledger 44 (and the latency half of 9): up to 50 requests in flight act as some serial order;
concurrent retries of one key have one effect."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

from helpers import FEED, OPS, SCAN, Svc, rng

N = 50


def _burst(calls):
    """Run callables (each gets its own client) all at once; returns their responses."""
    clients = [Svc() for _ in calls]
    barrier = threading.Barrier(len(calls))

    def run(i):
        barrier.wait()
        return calls[i](clients[i])

    try:
        with ThreadPoolExecutor(max_workers=len(calls)) as ex:
            out = list(ex.map(run, range(len(calls))))
    finally:
        for c in clients:
            c.close()
    for r in out:
        assert r.elapsed < 1.0, f"a request took {r.elapsed:.2f} s"
    return out


def test_L44_distinct_releases_all_apply(fresh):
    res = _burst([(lambda c, i=i: c.release(f"cp{i:02}", "1.0.0", 0)) for i in range(N)])
    assert [r.status for r in res] == [201] * N
    fresh.scan("d1", {f"cp{i:02}": "1.0.0" for i in range(N)}, 0).expect(200)
    assert len(fresh.packages("d1")) == N


def test_L44_same_release_distinct_keys_exactly_one_wins(fresh):
    res = _burst([(lambda c: c.release("race", "1.0.0", 0)) for _ in range(N)])
    codes = sorted(r.status for r in res)
    assert codes == [201] + [409] * (N - 1), codes
    assert {r.code for r in res if r.status == 409} == {"already_released"}


def test_L44_same_key_same_body_one_effect_identical_answers(fresh):
    body = {"package": "race", "version": "1.0.0", "day": 0}
    res = _burst([(lambda c: c.call("POST", "/releases", FEED, body, key="one-key")) for _ in range(N)])
    assert {r.status for r in res} == {201}, [r.status for r in res]
    assert len({r.text for r in res}) == 1
    fresh.release("race", "1.0.0", 0).expect(409, "already_released")


def test_L44_same_key_advisory_and_plan(fresh):
    adv = {"advisory_id": "RA", "package": "race", "ranges": [rng(None, None)], "severity": 5,
           "likelihood": 5, "day": 0}
    res = _burst([(lambda c: c.call("POST", "/advisories", FEED, adv, key="adv-key")) for _ in range(N)])
    assert {r.status for r in res} == {201} and len({r.text for r in res}) == 1
    res = _burst([(lambda c: c.call("POST", "/plans", OPS, {"day": 3, "slots": 2}, key="plan-key"))
                  for _ in range(N)])
    assert {r.status for r in res} == {201} and len({r.text for r in res}) == 1
    fresh.plan(3, 2).expect(409, "already_planned")


def test_L44_one_plan_per_day_under_race(fresh):
    res = _burst([(lambda c: c.plan(5, 3)) for _ in range(N)])
    codes = sorted(r.status for r in res)
    assert codes == [201] + [409] * (N - 1), codes
    assert {r.code for r in res if r.status == 409} == {"already_planned"}


def test_L44_same_exploited_race(fresh):
    fresh.advisory("EX", "race", [rng(None, None)], 5, 5, 0).expect(201)
    res = _burst([(lambda c, i=i: c.exploit("EX", i)) for i in range(N)])
    ok = [r for r in res if r.status == 200]
    assert len(ok) >= 1
    first_day = {r.json["advisory"]["exploited_day"] for r in ok}
    assert len(first_day) == 1
    stored = fresh.get_advisory("EX").expect(200)["advisory"]["exploited_day"]
    assert stored in first_day
    for r in res:
        assert r.status in (200, 409)
        if r.status == 409:
            assert r.code in ("already_exploited", "stale_time")


def test_L44_day_race_is_some_serial_order(fresh):
    """Requests with days 1..50 in flight: in any serial order the highest-day request is accepted,
    the final highest day is 50, every stale refusal is below an accepted day, and a refused
    request left no trace."""
    res = _burst([(lambda c, i=i: c.release(f"dp{i + 1:02}", "1.0.0", i + 1)) for i in range(N)])
    by_day = {i + 1: r for i, r in enumerate(res)}
    assert by_day[N].status == 201
    assert fresh.highest_day() == N
    accepted = {d for d, r in by_day.items() if r.status == 201}
    for d, r in by_day.items():
        assert r.status in (201, 409), r
        if r.status == 409:
            assert r.code == "stale_time"
            assert any(a > d for a in accepted)
    # accepted ones are released, refused ones are not
    for d, r in by_day.items():
        s = fresh.scan("d1", {f"dp{d:02}": "1.0.0"}, N)
        if r.status == 201:
            s.expect(200)
        else:
            s.expect(409, "unknown_release")




def test_L44_scan_atomicity_under_readers(fresh):
    """A scan replaces everything at once: concurrent readers see all of one list or all of the other."""
    pk = [f"ap{i}" for i in range(10)]
    for p in pk:
        fresh.release(p, "1.0.0", 0).expect(201)
        fresh.advisory(f"ADV-{p}", p, [rng(None, None)], 10, 1, 0).expect(201)
    a_set, b_set = pk[:5], pk[5:]
    allowed = [frozenset(f"ADV-{p}" for p in a_set), frozenset(f"ADV-{p}" for p in b_set)]
    fresh.scan("d1", {p: "1.0.0" for p in a_set}, 0).expect(200)
    seen = []
    lock = threading.Lock()

    def writer(i):
        which = b_set if i % 2 == 0 else a_set
        return lambda c: c.scan("d1", {p: "1.0.0" for p in which}, 0)

    def reader():
        def go(c):
            r = c.exposures(deployment_id="d1")
            if r.status == 200:
                with lock:
                    seen.append(frozenset(e["advisory_id"] for e in r.json["exposures"]))
            return r
        return go

    calls = [writer(i // 2) if i % 2 == 0 else reader() for i in range(N)]
    res = _burst(calls)
    assert all(r.status == 200 for r in res), [r for r in res if r.status != 200][:3]
    assert seen
    for s in seen:
        assert s in allowed, f"a reader saw a mixture: {sorted(s)}"
    final = frozenset(fresh.packages("d1"))
    got = frozenset(e["advisory_id"] for e in fresh.all_exposures())
    assert got == frozenset(f"ADV-{p}" for p in final)
