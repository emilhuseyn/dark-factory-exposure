"""Ledger 3, 4, 17, 36, 37, 38: GET /exposures ordering and paging, plans."""
from __future__ import annotations

import pytest

from helpers import OPS, T1, check_rules, rng


def _many(fresh, deps, advs, pkg="mp"):
    """Fleet with extra deployments, every deployment running `pkg`, one advisory per id."""
    from helpers import fleet
    base = fleet(deployments=[{"deployment_id": d, "team_id": "t1", "criticality": 1,
                               "windows": [0, 1, 2, 3, 4, 5, 6]} for d in deps])
    fresh.reset(base).expect(204)
    fresh.release(pkg, "1.0.0", 0).expect(201)
    fresh.release(pkg, "2.0.0", 0).expect(201)
    for a in advs:
        fresh.advisory(a, pkg, [rng("1.0.0", "2.0.0")], 50, 1, 0).expect(201)
    for d in deps:
        fresh.scan(d, {pkg: "1.0.0"}, 0).expect(200)


# ---- L17 / L36 ordering -----------------------------------------------------------------------

def test_L17_L36_order_is_string_order_deployment_then_advisory(fresh):
    """§9: open exposures in deployment_id order, then advisory_id; §3: strings, char by char."""
    deps = ["d1", "d10", "d2", "D1", "d-1", "d.1", "d:1", "d_1", "d1-", "d1.", "a9"]
    advs = ["A2", "A10", "A1", "a1", "A-1", "A.1", "A_1", "A1-"]
    _many(fresh, deps, advs)
    got = [(e["deployment_id"], e["advisory_id"]) for e in fresh.all_exposures()]
    want = sorted((d, a) for d in deps for a in advs)
    assert got == want


def test_L17_L36_after_uses_tuple_order_not_joined_string(fresh):
    """§9: `after` = <deployment_id>/<advisory_id>: continues with those that sort after it.
    'd1-' sorts after 'd1' although 'd1-/A1' < 'd1/A1' as joined text."""
    deps = ["d1", "d1-", "d10", "d2"]
    _many(fresh, deps, ["A1", "A2"])
    full = [(e["deployment_id"], e["advisory_id"]) for e in fresh.all_exposures()]
    assert full == sorted(full) and len(full) == 8
    j = fresh.exposures(after="d1/A1").expect(200)
    assert [(e["deployment_id"], e["advisory_id"]) for e in j["exposures"]] == full[1:]
    j = fresh.exposures(after="d1/A2").expect(200)
    assert [(e["deployment_id"], e["advisory_id"]) for e in j["exposures"]] == full[2:]
    # an `after` that is no exposure still splits the order
    j = fresh.exposures(after="d1/A15").expect(200)          # 'A1' < 'A15' < 'A2'
    assert [(e["deployment_id"], e["advisory_id"]) for e in j["exposures"]] == full[1:]
    j = fresh.exposures(after="d1/A2x").expect(200)
    assert [(e["deployment_id"], e["advisory_id"]) for e in j["exposures"]] == full[2:]
    j = fresh.exposures(after="d1-/A1").expect(200)
    assert [(e["deployment_id"], e["advisory_id"]) for e in j["exposures"]] == full[3:]
    j = fresh.exposures(after="zzz/zzz").expect(200)
    assert j == {"exposures": [], "has_more": False}
    j = fresh.exposures(after="A/A").expect(200)
    assert len(j["exposures"]) == 8


def test_L36_paging_walk_with_limit_1_2_3(fresh):
    deps = ["d1", "d10", "d2", "d3"]
    _many(fresh, deps, ["A1", "A2", "A3"])
    full = [(e["deployment_id"], e["advisory_id"]) for e in fresh.all_exposures()]
    assert len(full) == 12
    for limit in (1, 2, 3, 5, 12, 13):
        got, after, pages = [], None, 0
        while True:
            q = {"limit": limit, **({"after": after} if after else {})}
            j = fresh.exposures(**q).expect(200)
            assert len(j["exposures"]) <= limit
            got += [(e["deployment_id"], e["advisory_id"]) for e in j["exposures"]]
            pages += 1
            assert pages < 50
            if not j["has_more"]:
                break
            assert len(j["exposures"]) == limit
            after = f"{j['exposures'][-1]['deployment_id']}/{j['exposures'][-1]['advisory_id']}"
        assert got == full, limit


def test_L36_has_more_exact(fresh):
    _many(fresh, ["d1", "d2"], ["A1", "A2"])
    j = fresh.exposures(limit=4).expect(200)
    assert len(j["exposures"]) == 4 and j["has_more"] is False        # exactly 4 exist
    j = fresh.exposures(limit=3).expect(200)
    assert len(j["exposures"]) == 3 and j["has_more"] is True
    j = fresh.exposures(limit=1, after="d2/A1").expect(200)
    assert [(e["deployment_id"], e["advisory_id"]) for e in j["exposures"]] == [("d2", "A2")]
    assert j["has_more"] is False
    j = fresh.exposures(limit=1, after="d2/A2").expect(200)
    assert j == {"exposures": [], "has_more": False}


def test_L36_deployment_filter(fresh):
    _many(fresh, ["d1", "d2", "d3"], ["A1", "A2"])
    j = fresh.exposures(deployment_id="d2").expect(200)
    assert [(e["deployment_id"], e["advisory_id"]) for e in j["exposures"]] == [("d2", "A1"), ("d2", "A2")]
    j = fresh.exposures(deployment_id="d2", after="d2/A1").expect(200)
    assert [e["advisory_id"] for e in j["exposures"]] == ["A2"]
    j = fresh.exposures(deployment_id="d2", limit=1).expect(200)
    assert len(j["exposures"]) == 1 and j["has_more"] is True
    fresh.exposures(deployment_id="zzz").expect(404, "not_found")


@pytest.mark.parametrize("limit", ["0", "-1", "501", "1000", "abc", "1.5", "1e2", "0x10"])
def test_L36_bad_limit_is_422(fresh, limit):
    fresh.exposures(limit=limit).expect(422, "validation_failed")


@pytest.mark.parametrize("limit", ["1", "2", "500", "100"])
def test_L36_good_limits(fresh, limit):
    fresh.exposures(limit=limit).expect(200)


@pytest.mark.parametrize("after", ["d1", "d1/", "/A1", "d1/A1/x", "d 1/A1", "d1//A1", "d1/A 1",
                                   "d1/é", "/", "d1\\A1", "d1/" + "A" * 65])
def test_L36_bad_after_is_422(fresh, after):
    """§9: an `after` that is not two ids joined by `/` is 422."""
    fresh.exposures(after=after).expect(422, "validation_failed")


def test_L36_default_limit_100_and_max_500(fresh):
    """§9: limit default 100, 1 to 500."""
    from helpers import fleet
    fresh.reset(fleet()).expect(204)
    fresh.release("mp", "1.0.0", 0).expect(201)
    fresh.release("mp", "2.0.0", 0).expect(201)
    for i in range(501):
        fresh.advisory(f"A{i:04}", "mp", [rng("1.0.0", "2.0.0")], 10, 1, 0).expect(201)
    fresh.scan("d1", {"mp": "1.0.0"}, 0).expect(200)
    j = fresh.exposures().expect(200)
    assert len(j["exposures"]) == 100 and j["has_more"] is True
    j = fresh.exposures(limit=500).expect(200)
    assert len(j["exposures"]) == 500 and j["has_more"] is True
    fresh.exposures(limit=501).expect(422)
    last = j["exposures"][-1]
    j2 = fresh.exposures(limit=500, after=f"{last['deployment_id']}/{last['advisory_id']}").expect(200)
    assert [e["advisory_id"] for e in j2["exposures"]] == ["A0500"] and j2["has_more"] is False
    assert [e["advisory_id"] for e in j["exposures"]] == [f"A{i:04}" for i in range(500)]


def test_L36_empty_and_closed_not_listed(seeded):
    assert seeded.exposures().expect(200) == {"exposures": [], "has_more": False}
    seeded.scan("d1", {"libz": "1.0.0"}, 0).expect(200)
    assert len(seeded.exposures().expect(200)["exposures"]) == 1
    seeded.scan("d1", {"libz": "1.2.0"}, 1).expect(200)
    assert seeded.exposures().expect(200) == {"exposures": [], "has_more": False}


def test_L36_D4_unknown_query_parameter_ignored(seeded):
    seeded.scan("d1", {"libz": "1.0.0"}, 0).expect(200)
    j = seeded.exposures(foo="bar").expect(200)
    assert len(j["exposures"]) == 1


# ---- L37 plans -----------------------------------------------------------------------------

def test_L37_plan_response_shape_and_already_planned(seeded):
    """§10: 201 {"plan": {day, slots, upgrades:[...]}}; one plan per day."""
    seeded.scan("d1", {"libz": "1.0.0"}, 0).expect(200)
    j = seeded.plan(7, 12).expect(201)
    assert set(j) == {"plan"}
    p = j["plan"]
    assert p["day"] == 7 and p["slots"] == 12 and isinstance(p["upgrades"], list)
    for u in p["upgrades"]:
        assert isinstance(u["deployment_id"], str) and isinstance(u["package"], str)
        assert isinstance(u["version"], str)
    seeded.plan(7, 12).expect(409, "already_planned")
    seeded.plan(7, 3).expect(409, "already_planned")
    seeded.plan(8, 3).expect(201)


def test_L37_plan_ops_only(seeded):
    for t in (T1, "nope"):
        seeded.plan(1, 1, token=t).expect(401 if t == "nope" else 403)
    seeded.plan(1, 1).expect(201)


def test_L37_slots_zero_empty_plan(seeded):
    seeded.scan("d1", {"libz": "1.0.0"}, 0).expect(200)
    assert seeded.plan(0, 0).expect(201)["plan"]["upgrades"] == []


def test_L37_skipped_days_allowed(fresh):
    fresh.plan(50, 1).expect(201)
    fresh.plan(60, 1).expect(201)
    fresh.plan(55, 1).expect(409, "stale_time")


# ---- L3 / L4 / L38 -------------------------------------------------------------------------

def _world(fresh):
    """Three deployments exposed in different ways; returns my account of the world."""
    from helpers import fleet
    fresh.reset(fleet(deployments=[
        {"deployment_id": "da", "team_id": "t1", "criticality": 5, "windows": [0]},
        {"deployment_id": "db", "team_id": "t1", "criticality": 3, "windows": [0, 1, 2, 3, 4, 5, 6]},
        {"deployment_id": "dc", "team_id": "t2", "criticality": 1, "windows": [2, 3]},
        {"deployment_id": "dd", "team_id": "t2", "criticality": 2, "windows": [0, 1, 2, 3, 4, 5, 6]},
    ])).expect(204)
    rel = {"p1": ["1.0.0", "1.1.0", "1.2.0", "1.10.0", "2.0.0"], "p2": ["0.1.0", "0.9.0", "0.10.0"],
           "p3": ["1.0.0", "1.0.1"]}
    for p, vs in rel.items():
        for v in vs:
            fresh.release(p, v, 0).expect(201)
    adv = {"X1": ("p1", [rng("1.0.0", "1.2.0")]), "X2": ("p1", [rng(None, "1.10.0")]),
           "X3": ("p2", [rng("0.1.0", "0.10.0")]), "X4": ("p3", [rng(None, None)]),
           "X5": ("p1", [rng("1.0.0", "3.0.0")])}
    for a, (p, r) in adv.items():
        fresh.advisory(a, p, r, 60, 1, 0).expect(201)
    running = {"da": {"p1": "1.0.0", "p2": "0.1.0"}, "db": {"p1": "1.1.0", "p3": "1.0.0"},
               "dc": {"p1": "1.0.0", "p2": "0.9.0", "p3": "1.0.1"}, "dd": {}}
    for d, pk in running.items():
        fresh.scan(d, pk, 0).expect(200)
    windows = {"da": [0], "db": list(range(7)), "dc": [2, 3], "dd": list(range(7))}
    releases = {p: set(vs) for p, vs in rel.items()}
    return running, windows, releases, adv


def _open_exposures(running, adv):
    from helpers import inside
    return [(d, p, v, adv[a][1]) for d, pk in running.items() for p, v in pk.items()
            for a in adv if adv[a][0] == p and inside(v, adv[a][1])]


@pytest.mark.parametrize("day", [0, 1, 2, 3, 4, 7, 9, 10])
@pytest.mark.parametrize("slots", [0, 1, 2, 3, 5, 100])
def test_L3_L4_L12_L38_plan_rules(fresh, day, slots):
    """§1.3/§1.4/§10: windows incl. the plan's day, only running packages, only released newer
    versions, ≤ slots, ≤ 1 per deployment+package; fewer than slots only when nothing more closes."""
    running, windows, releases, adv = _world(fresh)
    plan = fresh.plan(day, slots).expect(201)["plan"]
    check_rules(plan, day, slots, windows, running, releases, _open_exposures(running, adv))
    # a plan changes nothing a deployment runs (§1.1)
    for d, pk in running.items():
        assert fresh.packages(d) == pk


def test_L4_fill_is_forced_when_something_closes(fresh):
    """§1.4: with room left and a closing upgrade available the plan must use it."""
    running, windows, releases, adv = _world(fresh)
    plan = fresh.plan(0, 100).expect(201)["plan"]            # day 0: da, db, dd are windowed
    ups = {(u["deployment_id"], u["package"]) for u in plan["upgrades"]}
    # p1 on da (1.0.0 inside X1/X2/X5): 2.0.0 closes X1, X2 (and not X5 range [1.0.0,3.0.0)),
    # X1 closes with 1.2.0; both da/p1 and db/p1, da/p2 (X3: 0.10.0 closes) and db/p3 (X4: nothing
    # can close it, all versions) -> db/p3 need not be present.
    assert ("da", "p1") in ups and ("db", "p1") in ups and ("da", "p2") in ups
    assert not any(d == "dc" for d, _ in ups)                  # dc windows [2, 3]
    assert not any(d == "dd" for d, _ in ups)                  # dd runs nothing


def test_L3_slots_cap_with_many_candidates(fresh):
    running, windows, releases, adv = _world(fresh)
    for slots in (1, 2):
        # a distinct day each time, all in da's window (0 mod 7)
        plan = fresh.plan(7 * slots, slots).expect(201)["plan"]
        assert len(plan["upgrades"]) == slots, plan
        check_rules(plan, 7 * slots, slots, windows, running, releases, _open_exposures(running, adv))


def test_L38_closing_means_outside_every_range(fresh):
    """§10: an upgrade closes an exposure when the advisory's ranges do not contain the version."""
    for v in ("1.0.0", "1.5.0", "2.0.0", "2.5.0", "3.0.0"):
        fresh.release("cl", v, 0).expect(201)
    fresh.advisory("C1", "cl", [rng("1.0.0", "2.0.0"), rng("2.0.0", "3.0.0")], 50, 1, 0).expect(201)
    fresh.scan("d2", {"cl": "1.0.0"}, 0).expect(200)
    # 1.5.0, 2.0.0, 2.5.0 are newer but still in a range; only 3.0.0 closes. With room to spare
    # (slots 5 > 1 candidate (d2, cl)) the plan has an upgrade for d2/cl; one upgrade per pair.
    plan = fresh.plan(0, 5).expect(201)["plan"]
    ups = [u for u in plan["upgrades"] if u["deployment_id"] == "d2"]
    assert len(ups) == 1 and ups[0]["package"] == "cl"
    assert ups[0]["version"] in ("1.5.0", "2.0.0", "2.5.0", "3.0.0")


def test_L4_no_filler_required_when_nothing_closes(fresh):
    """§1.4: fewer than slots is fine when no further upgrade would close an exposure."""
    for v in ("1.0.0", "1.5.0"):
        fresh.release("nc", v, 0).expect(201)
    fresh.advisory("N1", "nc", [rng("1.0.0", None)], 50, 1, 0).expect(201)        # nothing can close it
    fresh.scan("d2", {"nc": "1.0.0"}, 0).expect(200)
    plan = fresh.plan(0, 50).expect(201)["plan"]
    check_rules(plan, 0, 50, {"d1": [0, 3], "d2": list(range(7)), "d3": [4], "d10": list(range(7))},
                {"d1": {}, "d2": {"nc": "1.0.0"}, "d3": {}, "d10": {}},
                {"nc": {"1.0.0", "1.5.0"}}, [("d2", "nc", "1.0.0", [rng("1.0.0", None)])])


def test_L3_no_upgrade_target_when_nothing_newer_released(fresh):
    fresh.release("pp", "1.0.0", 0).expect(201)
    fresh.advisory("P1", "pp", [rng(None, None)], 50, 1, 0).expect(201)
    fresh.scan("d2", {"pp": "1.0.0"}, 0).expect(200)
    assert fresh.plan(0, 5).expect(201)["plan"]["upgrades"] == []


def test_L3_never_downgrade_never_unreleased(fresh):
    for v in ("1.5.0", "1.6.0"):
        fresh.release("dp", v, 0).expect(201)
    fresh.advisory("D1", "dp", [rng("1.6.0", None)], 50, 1, 0).expect(201)
    fresh.advisory("D2", "dp", [rng(None, "1.6.0")], 50, 1, 0).expect(201)
    fresh.scan("d2", {"dp": "1.6.0"}, 0).expect(200)
    fresh.scan("d10", {"dp": "1.5.0"}, 0).expect(200)
    plan = fresh.plan(0, 10).expect(201)["plan"]
    ups = {(u["deployment_id"], u["package"]): u["version"] for u in plan["upgrades"]}
    assert ups.get(("d10", "dp")) == "1.6.0"
    assert ("d2", "dp") not in ups


def test_L3_plan_uses_state_at_plan_time(fresh):
    """The plan looks at what the latest scans reported, advisories published so far, releases so far."""
    fresh.release("tp", "1.0.0", 0).expect(201)
    fresh.advisory("T1", "tp", [rng("1.0.0", "1.1.0")], 50, 1, 0).expect(201)
    fresh.scan("d2", {"tp": "1.0.0"}, 0).expect(200)
    assert fresh.plan(0, 5).expect(201)["plan"]["upgrades"] == []          # nothing newer yet
    fresh.release("tp", "1.1.0", 1).expect(201)
    p = fresh.plan(1, 5).expect(201)["plan"]
    assert p["upgrades"] == [{"deployment_id": "d2", "ecosystem": "plain", "package": "tp", "version": "1.1.0"}]
    fresh.scan("d2", {"tp": "1.1.0"}, 1).expect(200)                       # the team carried it out
    assert fresh.plan(2, 5).expect(201)["plan"]["upgrades"] == []
