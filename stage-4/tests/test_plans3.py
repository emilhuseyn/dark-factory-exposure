"""Stage 3 ledger PL1-PL4: rule 3 with requirements, rule 4 over sets of one deployment's upgrades."""
from __future__ import annotations

import random

import pytest

import vers
from helpers import fleet, rng
from oracle3 import check_plan3

ALL = [0, 1, 2, 3, 4, 5, 6]


def req(package, introduced=None, fixed=None):
    return {"package": package, "range": {"introduced": introduced, "fixed": fixed}}


def deps_fleet(s, n=2, windows=None):
    deps = [{"deployment_id": f"x{i + 1}", "team_id": "t1", "criticality": 1 + i, "windows": windows or ALL}
            for i in range(n)]
    s.reset(fleet(deployments=deps)).expect(204)
    return [d["deployment_id"] for d in deps]


def publish(s, rows):
    """rows: (eco, package, version, requires) -> the releases dict of the oracle."""
    out = {}
    for eco, p, v, rq in rows:
        s.release(p, v, 0, ecosystem=eco, requires=rq).expect(201)
        out.setdefault((eco, p), []).append((v, [(r["package"], r["range"]) for r in rq]))
    return out


def ups_of(plan):
    return sorted((u["deployment_id"], u["package"], u["version"]) for u in plan["upgrades"])


# ---- the spec's libz / api / worker example ---------------------------------------------------------

def bundle(s, deps=("x1",), extra_rows=()):
    rows = [("wren", "libz", "1.0.0", []), ("wren", "libz", "1.1.0", []), ("wren", "libz", "2.0.0", []),
            ("wren", "api", "1.0.0", [req("libz", None, "1.1.0")]), ("wren", "api", "2.0.0", [req("libz", "1.1.0", None)]),
            ("wren", "worker", "1.0.0", [req("libz", None, "1.1.0")]),
            ("wren", "worker", "2.0.0", [req("libz", "1.1.0", "2.0.0")]), *extra_rows]
    releases = publish(s, rows)
    s.adv("A1", "wren", "libz", [rng(None, "1.1.0")], 90, 900, 0).expect(201)
    for d in deps:
        s.scan_items(d, [("wren", "libz", "1.0.0"), ("wren", "api", "1.0.0"), ("wren", "worker", "1.0.0")], 0).expect(200)
    return releases


def test_PL2_spec_example_three_slots_closes_the_exposure_with_the_whole_set(fresh):
    """Plans: moving both clients to 2.0.0 and libz to 1.1.0 together closes the exposure; with 3 slots the
    plan takes fewer than 3 only if it closes it. libz 2.0.0 would break the worker's requirement."""
    deps_fleet(fresh, 1)
    bundle(fresh)
    plan = fresh.plan(0, 3).expect(201)["plan"]
    assert ups_of(plan) == [("x1", "api", "2.0.0"), ("x1", "libz", "1.1.0"), ("x1", "worker", "2.0.0")]


def test_PL2_spec_example_more_slots_same_plan(fresh):
    deps_fleet(fresh, 1)
    bundle(fresh)
    plan = fresh.plan(0, 12).expect(201)["plan"]
    assert ups_of(plan) == [("x1", "api", "2.0.0"), ("x1", "libz", "1.1.0"), ("x1", "worker", "2.0.0")]


@pytest.mark.parametrize("slots", [0, 1, 2])
def test_PL2_spec_example_two_slots_no_set_fits_so_the_exposure_may_stay_open(fresh, slots):
    """With two slots no set fits: every valid plan here is the empty one (any single upgrade breaks a requirement)."""
    deps_fleet(fresh, 1)
    bundle(fresh)
    plan = fresh.plan(0, slots).expect(201)["plan"]
    assert plan["upgrades"] == []


def test_PL1_PL3_a_single_upgrade_that_would_break_a_requirement_is_never_planned(fresh):
    deps_fleet(fresh, 1)
    rel = bundle(fresh)
    for slots in (1, 2, 4):
        plan = fresh.plan(slots, slots).expect(201)["plan"]
        for u in plan["upgrades"]:
            assert not (u["package"] == "libz" and u["version"] == "2.0.0")


def test_PL2_set_not_windowed_or_frozen_or_yanked_is_not_planned(fresh):
    ids = deps_fleet(fresh, 2, windows=[1, 2])
    bundle(fresh, ids)
    assert fresh.plan(0, 9).expect(201)["plan"]["upgrades"] == []                # day 0 mod 7 = 0: outside windows
    fresh.freeze("x1", 1, 1, 1).expect(201)
    p = fresh.plan(1, 9).expect(201)["plan"]
    assert {u["deployment_id"] for u in p["upgrades"]} == {"x2"}                    # x1 frozen on day 1
    fresh.yank("worker", "2.0.0", 2, ecosystem="wren").expect(200)
    assert fresh.plan(2, 9).expect(201)["plan"]["upgrades"] == []                  # no set without worker 2.0.0


def test_PL4_PL2_two_deployments_share_slots_across_their_sets(fresh):
    """The same (package, version) groups on both deployments take slots once: with 4 slots both are fixed."""
    ids = deps_fleet(fresh, 2)
    bundle(fresh, ids)
    plan = fresh.plan(0, 4).expect(201)["plan"]
    assert ups_of(plan) == sorted((d, p, v) for d in ids for p, v in (("api", "2.0.0"), ("libz", "1.1.0"), ("worker", "2.0.0")))
    plan = fresh.plan(1, 3).expect(201)["plan"]          # three slots: the first set uses all three; the second shares them
    assert len(plan["upgrades"]) in (3, 6)
    plan = fresh.plan(2, 2).expect(201)["plan"]
    assert plan["upgrades"] == []


def test_PL4_plain_packages_in_a_set_cost_a_slot_each(fresh):
    """The same bundle in the plain ecosystem: three upgrades, three slots; shared groups do not exist."""
    deps_fleet(fresh, 2)
    rows = [("plain", "libz", "1.0.0", []), ("plain", "libz", "1.1.0", []), ("plain", "api", "1.0.0", [req("libz", None, "1.1.0")]),
            ("plain", "api", "2.0.0", [req("libz", "1.1.0", None)])]
    publish(fresh, rows)
    fresh.advisory("A1", "libz", [rng(None, "1.1.0")], 90, 900, 0).expect(201)
    for d in ("x1", "x2"):
        fresh.scan_items(d, [("plain", "libz", "1.0.0"), ("plain", "api", "1.0.0")]).expect(200)
    p = fresh.plan(0, 3).expect(201)["plan"]
    assert len(p["upgrades"]) <= 3 and len({u["deployment_id"] for u in p["upgrades"]}) <= 1
    p = fresh.plan(1, 4).expect(201)["plan"]
    assert len(p["upgrades"]) == 4 and {u["deployment_id"] for u in p["upgrades"]} == {"x1", "x2"}
    p = fresh.plan(2, 5).expect(201)["plan"]
    assert len(p["upgrades"]) == 4
    p = fresh.plan(3, 1).expect(201)["plan"]
    assert p["upgrades"] == []


# ---- rule 3 with requirements ---------------------------------------------------------------------------

def test_PL1_a_requirement_of_an_upgraded_package_must_hold_not_running_means_it_does_not_hold(fresh):
    """api 2.0.0 requires libz, which the deployment does not run: the requirement does not hold."""
    deps_fleet(fresh, 1)
    publish(fresh, [("wren", "libz", "1.0.0", []), ("wren", "api", "1.0.0", []), ("wren", "api", "2.0.0", [req("libz", "1.0.0", None)])])
    fresh.adv("A1", "wren", "api", [rng(None, "2.0.0")], 90, 900, 0).expect(201)
    fresh.scan_items("x1", [("wren", "api", "1.0.0")]).expect(200)
    assert fresh.plan(0, 5).expect(201)["plan"]["upgrades"] == []
    fresh.scan_items("x1", [("wren", "api", "1.0.0"), ("wren", "libz", "1.0.0")], 1).expect(200)
    p = fresh.plan(1, 5).expect(201)["plan"]
    assert ups_of(p) == [("x1", "api", "2.0.0")]                      # libz runs inside the range: it holds now


def test_PL1_requirements_between_untouched_packages_are_not_judged(fresh):
    """libz 1.5.0 runs although api 1.0.0 requires libz below 1.1.0 (already broken): an upgrade of `other` is still fine."""
    deps_fleet(fresh, 1)
    publish(fresh, [("wren", "libz", "1.5.0", []), ("wren", "api", "1.0.0", [req("libz", None, "1.1.0")]),
                    ("wren", "other", "1.0.0", []), ("wren", "other", "1.1.0", [])])
    fresh.adv("A1", "wren", "other", [rng(None, "1.1.0")], 90, 900, 0).expect(201)
    fresh.scan_items("x1", [("wren", "libz", "1.5.0"), ("wren", "api", "1.0.0"), ("wren", "other", "1.0.0")]).expect(200)
    assert ups_of(fresh.plan(0, 5).expect(201)["plan"]) == [("x1", "other", "1.1.0")]


def test_PL1_requirement_on_an_upgraded_package_must_hold_for_running_clients(fresh):
    """Moving libz to 1.1.0 is allowed only while every running client accepts it."""
    deps_fleet(fresh, 1)
    publish(fresh, [("wren", "libz", "1.0.0", []), ("wren", "libz", "1.1.0", []), ("wren", "api", "1.0.0", [req("libz", None, "2.0.0")])])
    fresh.adv("A1", "wren", "libz", [rng(None, "1.1.0")], 90, 900, 0).expect(201)
    fresh.scan_items("x1", [("wren", "libz", "1.0.0"), ("wren", "api", "1.0.0")]).expect(200)
    assert ups_of(fresh.plan(0, 5).expect(201)["plan"]) == [("x1", "libz", "1.1.0")]


def test_PL1_clients_that_do_not_run_do_not_matter(fresh):
    deps_fleet(fresh, 1)
    publish(fresh, [("wren", "libz", "1.0.0", []), ("wren", "libz", "1.1.0", []),
                    ("wren", "api", "1.0.0", [req("libz", None, "1.1.0")])])
    fresh.adv("A1", "wren", "libz", [rng(None, "1.1.0")], 90, 900, 0).expect(201)
    fresh.scan_items("x1", [("wren", "libz", "1.0.0")]).expect(200)               # api 1.0.0 is not running
    assert ups_of(fresh.plan(0, 5).expect(201)["plan"]) == [("x1", "libz", "1.1.0")]


def test_PL1_a_client_that_requires_a_new_release_can_move_alone_when_the_requirement_already_holds(fresh):
    deps_fleet(fresh, 1)
    publish(fresh, [("heron", "lib", "2.0", []), ("heron", "app", "1.0", []), ("heron", "app", "2.0", [req("lib", "1.0", "3.0")])])
    fresh.adv("A1", "heron", "app", [rng(None, "2.0")], 90, 900, 0).expect(201)
    fresh.scan_items("x1", [("heron", "lib", "2.0"), ("heron", "app", "1.0")]).expect(200)
    assert ups_of(fresh.plan(0, 2).expect(201)["plan"]) == [("x1", "app", "2.0")]


def test_PL2_the_requiring_package_may_move_to_any_newer_release_not_only_the_closest(fresh):
    """The only set that closes libz needs api at 3.0.0 (2.0.0 would require too much)."""
    deps_fleet(fresh, 1)
    publish(fresh, [("crane", "libz", "1.0", []), ("crane", "libz", "1.1", []),
                    ("crane", "api", "1.0", [req("libz", None, "1.1")]),
                    ("crane", "api", "2.0", [req("libz", "1.0", "1.1")]),
                    ("crane", "api", "3.0", [req("libz", "1.1", None)])])
    fresh.adv("A1", "crane", "libz", [rng(None, "1.1")], 90, 900, 0).expect(201)
    fresh.scan_items("x1", [("crane", "libz", "1.0"), ("crane", "api", "1.0")]).expect(200)
    assert ups_of(fresh.plan(0, 2).expect(201)["plan"]) == [("x1", "api", "3.0"), ("x1", "libz", "1.1")]
    assert fresh.plan(1, 1).expect(201)["plan"]["upgrades"] == []                # two slots needed


def test_PL2_a_chain_of_three_clients(fresh):
    deps_fleet(fresh, 1)
    publish(fresh, [("wren", "a", "1.0.0", []), ("wren", "a", "2.0.0", []),
                    ("wren", "b", "1.0.0", [req("a", None, "2.0.0")]), ("wren", "b", "2.0.0", [req("a", "2.0.0", None)]),
                    ("wren", "c", "1.0.0", [req("b", None, "2.0.0")]), ("wren", "c", "2.0.0", [req("b", "2.0.0", None)])])
    fresh.adv("A1", "wren", "a", [rng(None, "2.0.0")], 90, 900, 0).expect(201)
    fresh.scan_items("x1", [("wren", n, "1.0.0") for n in "abc"]).expect(200)
    p = fresh.plan(0, 3).expect(201)["plan"]
    assert ups_of(p) == [("x1", "a", "2.0.0"), ("x1", "b", "2.0.0"), ("x1", "c", "2.0.0")]
    assert fresh.plan(1, 2).expect(201)["plan"]["upgrades"] == []


def test_PL3_each_deployment_is_judged_on_its_own_set(fresh):
    """x1 can be fixed by a set; x2 runs a client that blocks it: only x1 is planned."""
    deps_fleet(fresh, 2)
    publish(fresh, [("wren", "libz", "1.0.0", []), ("wren", "libz", "1.1.0", []),
                    ("wren", "api", "1.0.0", [req("libz", None, "1.1.0")]), ("wren", "api", "2.0.0", [req("libz", "1.1.0", None)]),
                    ("wren", "blocker", "1.0.0", [req("libz", None, "1.1.0")])])
    fresh.adv("A1", "wren", "libz", [rng(None, "1.1.0")], 90, 900, 0).expect(201)
    fresh.scan_items("x1", [("wren", "libz", "1.0.0"), ("wren", "api", "1.0.0")]).expect(200)
    fresh.scan_items("x2", [("wren", "libz", "1.0.0"), ("wren", "api", "1.0.0"), ("wren", "blocker", "1.0.0")]).expect(200)
    p = fresh.plan(0, 5).expect(201)["plan"]
    assert ups_of(p) == [("x1", "api", "2.0.0"), ("x1", "libz", "1.1.0")]


def test_PL2_set_may_close_only_when_it_fits_the_remaining_slots_after_other_deployments(fresh):
    ids = deps_fleet(fresh, 2)
    publish(fresh, [("plain", "p1", "1.0.0", []), ("plain", "p1", "1.1.0", []), ("plain", "p2", "1.0.0", []), ("plain", "p2", "1.1.0", [])])
    fresh.advisory("A1", "p1", [rng(None, "1.1.0")], 95, 900, 0).expect(201)
    fresh.advisory("A2", "p2", [rng(None, "1.1.0")], 20, 1, 0).expect(201)
    fresh.scan("x1", {"p1": "1.0.0"}).expect(200)
    fresh.scan("x2", {"p2": "1.0.0"}).expect(200)
    p = fresh.plan(0, 1).expect(201)["plan"]
    assert len(p["upgrades"]) == 1
    p = fresh.plan(1, 2).expect(201)["plan"]
    assert len(p["upgrades"]) == 2


# ---- randomized worlds against my brute-force oracle ----------------------------------------------------

WREN = ["w0", "w1", "w2", "w3"]
PLAIN = ["q0", "q1"]
V = {"wren": ["1.0.0", "1.1.0", "2.0.0", "3.0.0"], "plain": ["1.0.0", "1.1.0", "2.0.0", "3.0.0"]}


def random_world(seed):
    r = random.Random(seed)
    rows, releases = [], {}
    for eco, names in (("wren", WREN), ("plain", PLAIN)):
        for name in names:
            for v in V[eco][: r.randint(2, 4)]:
                others = [n for n in names if n != name]
                requires = []
                for dep in r.sample(others, r.randint(0, min(2, len(others)))):
                    a = r.randrange(len(V[eco]))
                    b = r.randrange(a + 1, len(V[eco]) + 1)
                    requires.append(req(dep, V[eco][a] if r.random() < 0.7 else None,
                                        V[eco][b] if b < len(V[eco]) and r.random() < 0.8 else None))
                rows.append((eco, name, v, requires))
                releases.setdefault((eco, name), []).append((v, [(q["package"], q["range"]) for q in requires]))
    deployments = {}
    for i in range(3):
        running = {}
        for eco, names in (("wren", WREN), ("plain", PLAIN)):
            for name in r.sample(names, r.randint(1, len(names))):
                running[(eco, name)] = r.choice([t for t, _ in releases[(eco, name)]])
        deployments[f"x{i + 1}"] = {"windows": ALL, "running": running}
    advisories = []
    for n in range(r.randint(2, 4)):
        eco, names = r.choice((("wren", WREN), ("plain", PLAIN)))
        name = r.choice(names)
        a = r.randrange(len(V[eco]))
        ranges = [rng(None if r.random() < 0.3 else V[eco][a], V[eco][min(len(V[eco]) - 1, a + r.randint(1, 2))])]
        if vers.key(eco, ranges[0]["introduced"] or "0.0.0") >= vers.key(eco, ranges[0]["fixed"]):
            ranges = [rng(None, ranges[0]["fixed"])]
        advisories.append((f"AD{n}", eco, name, ranges))
    return rows, releases, deployments, advisories, r


@pytest.mark.parametrize("seed", range(60))
def test_PL1_PL2_PL4_random_worlds_obey_rule_3_and_rule_4_by_sets(fresh, seed):
    rows, releases, deployments, advisories, r = random_world(seed)
    deps_fleet(fresh, 3)
    for eco, p, v, rq in rows:
        fresh.release(p, v, 0, ecosystem=eco, requires=rq).expect(201)
    for aid, eco, pkg, ranges in advisories:
        fresh.adv(aid, eco, pkg, ranges, 10 + 20 * int(aid[2:]), 100, 0).expect(201)
    for dep, d in deployments.items():
        fresh.scan_items(dep, [(eco, p, v) for (eco, p), v in d["running"].items()]).expect(200)
    for day, slots in enumerate((r.choice((0, 1, 2, 3, 4, 6, 9)), r.choice((2, 3, 5, 12)))):
        plan = fresh.plan(day, slots).expect(201)["plan"]
        check_plan3(plan, day, slots, releases, deployments, advisories)


def test_S3_10_a_requirement_on_a_never_released_package_never_holds(fresh):
    deps_fleet(fresh, 1)
    publish(fresh, [("wren", "app", "1.0.0", []), ("wren", "app", "2.0.0", [req("ghost", "1.0.0", None)])])
    fresh.adv("A1", "wren", "app", [rng(None, "2.0.0")], 90, 900, 0).expect(201)
    fresh.scan_items("x1", [("wren", "app", "1.0.0")]).expect(200)
    assert fresh.plan(0, 9).expect(201)["plan"]["upgrades"] == []        # app 2.0.0 requires a package that cannot run


def test_S3_2_requirements_on_an_upgraded_package_come_from_new_releases_too(fresh):
    """`api` can only move to 2.0.0, whose release requires libz in [2.0.0, None): the NEW release's requirement
    binds libz's move, so libz 1.5.0 is no partner for api 2.0.0."""
    deps_fleet(fresh, 1)
    rel = publish(fresh, [("wren", "libz", "1.0.0", []), ("wren", "libz", "1.5.0", []), ("wren", "libz", "2.0.0", []),
                          ("wren", "api", "1.0.0", []), ("wren", "api", "2.0.0", [req("libz", "2.0.0", None)])])
    fresh.adv("A1", "wren", "libz", [rng(None, "1.5.0")], 90, 900, 0).expect(201)
    fresh.adv("A2", "wren", "api", [rng(None, "2.0.0")], 90, 900, 0).expect(201)
    fresh.scan_items("x1", [("wren", "libz", "1.0.0"), ("wren", "api", "1.0.0")]).expect(200)
    deployments = {"x1": {"windows": ALL, "running": {("wren", "libz"): "1.0.0", ("wren", "api"): "1.0.0"}}}
    advisories = [("A1", "wren", "libz", [rng(None, "1.5.0")]), ("A2", "wren", "api", [rng(None, "2.0.0")])]
    plan = fresh.plan(0, 9).expect(201)["plan"]
    check_plan3(plan, 0, 9, rel, deployments, advisories)
    ups = ups_of(plan)
    assert ("x1", "api", "2.0.0") not in ups or ("x1", "libz", "2.0.0") in ups
    assert ("x1", "libz", "1.5.0") not in ups or ("x1", "api", "2.0.0") not in ups
