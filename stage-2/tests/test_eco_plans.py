"""Stage 2 ledger P1-P3, Y1-Y3, F1-F3, X1: slot cost, yanks, freezes, export/import widened."""
from __future__ import annotations

import pytest

import vers
from helpers import (DEFAULT_FLEET, FEED, OPS, SCAN, T1, T2, check_rules2, fleet, rng)

ALL_DAYS = list(range(7))


def many(fresh, n=8, teams=("t1", "t2")):
    """A fleet of n deployments x01.. open every day."""
    deps = [{"deployment_id": f"x{i + 1:02}", "team_id": teams[i % len(teams)], "criticality": 1 + i % 5,
             "windows": ALL_DAYS} for i in range(n)]
    fresh.reset(fleet(deployments=deps)).expect(204)
    return [d["deployment_id"] for d in deps]


def plan_ok(fresh, day, slots, windows, running, releases, ranges_by_pkg, frozen=None, yanked=None):
    """Ask for a plan and hold it to stage-2 rules 3/4 against my own account."""
    p = fresh.plan(day, slots).expect(201)["plan"]
    import vers as v
    exposures = []
    for d, pk in running.items():
        for (eco, name), ver in pk.items():
            for ranges in ranges_by_pkg.get((eco, name), ()):
                if v.inside(eco, ver, ranges):
                    exposures.append((d, (eco, name), ver, ranges))
    used = check_rules2(p, day, slots, windows, running, releases, exposures, frozen, yanked)
    return p, used


# ---- P1 / P2 / P3 slot cost ---------------------------------------------------------------------

def test_P1_P3_one_group_one_slot_forces_all_riders_in(fresh):
    """Plans: upgrades of one heron package to the same version take one slot together, on however
    many deployments; rule 4 counts slots, so with 2 slots and one closing version all five go in."""
    deps = many(fresh, 5)
    fresh.rel("heron", "libz", "1.0").expect(201)
    fresh.rel("heron", "libz", "2.0").expect(201)
    fresh.adv("A1", "heron", "libz", [rng(None, "2.0")], 80).expect(201)
    for d in deps:
        fresh.scan_items(d, [("heron", "libz", "1.0")]).expect(200)
    plan = fresh.plan(0, 2).expect(201)["plan"]
    ups = {(u["deployment_id"], u["ecosystem"], u["package"], u["version"]) for u in plan["upgrades"]}
    assert ups == {(d, "heron", "libz", "2.0") for d in deps}, plan


def test_P1_P3_spelling_of_the_same_version_shares_the_slot(fresh):
    deps = many(fresh, 4)
    fresh.rel("crane", "libz", "1.0").expect(201)
    fresh.rel("crane", "libz", "2.0-1").expect(201)
    fresh.adv("A1", "crane", "libz", [rng(None, "2.0-1")], 80).expect(201)
    for d in deps:
        fresh.scan_items(d, [("crane", "libz", "1.0")]).expect(200)
    plan = fresh.plan(0, 2).expect(201)["plan"]
    assert len(plan["upgrades"]) == 4
    assert all(vers.same("crane", u["version"], "2.0-1") for u in plan["upgrades"])


def test_P1_plain_upgrades_cost_a_slot_each(fresh):
    deps = many(fresh, 5)
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.release("libz", "2.0.0", 0).expect(201)
    fresh.advisory("A1", "libz", [rng(None, "2.0.0")], 80, 1, 0).expect(201)
    for d in deps:
        fresh.scan(d, {"libz": "1.0.0"}).expect(200)
    for slots, day in ((2, 0), (3, 1), (0, 2), (5, 3), (9, 4)):
        plan = fresh.plan(day, slots).expect(201)["plan"]
        want = min(slots, 5)
        assert len(plan["upgrades"]) == want, (slots, plan)


def test_P1_different_versions_of_one_package_are_different_groups(fresh):
    """Two closing versions: groups are per (package, version); slots bound the groups."""
    deps = many(fresh, 6)
    for v in ("1.0", "2.0", "2.1", "2.2"):
        fresh.rel("heron", "libz", v).expect(201)
    fresh.adv("A1", "heron", "libz", [rng(None, "2.0")], 80).expect(201)
    for d in deps:
        fresh.scan_items(d, [("heron", "libz", "1.0")]).expect(200)
    running = {d: {("heron", "libz"): "1.0"} for d in deps}
    windows = {d: ALL_DAYS for d in deps}
    releases = {("heron", "libz"): ["1.0", "2.0", "2.1", "2.2"]}
    for day, slots in enumerate((1, 2, 3, 4, 0)):
        plan_ok(fresh, day, slots, windows, running, releases, {("heron", "libz"): [[rng(None, "2.0")]]})


def test_P1_two_ecosystems_same_name_are_separate_groups(fresh):
    deps = many(fresh, 4)
    for eco in ("heron", "crane", "wren"):
        v1, v2 = {"heron": ("1.0", "2.0"), "crane": ("1.0", "2.0"), "wren": ("1.0.0", "2.0.0")}[eco]
        fresh.rel(eco, "libz", v1).expect(201)
        fresh.rel(eco, "libz", v2).expect(201)
        fresh.adv(f"A-{eco}", eco, "libz", [rng(None, v2)], 80).expect(201)
    for d in deps:
        fresh.scan_items(d, [("heron", "libz", "1.0"), ("crane", "libz", "1.0"),
                             ("wren", "libz", "1.0.0")]).expect(200)
    # 3 groups (heron, crane, wren) of 4 upgrades each: 4 slots are never used up, so rule 4 forces
    # everything in; with 2 slots the plan stays within 2 groups
    p3 = fresh.plan(0, 4).expect(201)["plan"]
    assert len(p3["upgrades"]) == 12
    p2 = fresh.plan(1, 2).expect(201)["plan"]
    groups = {(u["ecosystem"], u["package"]) for u in p2["upgrades"]}
    assert len(groups) <= 2 and len(p2["upgrades"]) >= 2


def test_P2_mixed_plain_and_grouped(fresh):
    deps = many(fresh, 4)
    fresh.release("pl", "1.0.0", 0).expect(201)
    fresh.release("pl", "2.0.0", 0).expect(201)
    fresh.rel("wren", "wr", "1.0.0").expect(201)
    fresh.rel("wren", "wr", "2.0.0").expect(201)
    fresh.advisory("AP", "pl", [rng(None, "2.0.0")], 80).expect(201)
    fresh.adv("AW", "wren", "wr", [rng(None, "2.0.0")], 80).expect(201)
    for d in deps:
        fresh.scan_items(d, [(None, "pl", "1.0.0"), ("wren", "wr", "1.0.0")]).expect(200)
    running = {d: {("plain", "pl"): "1.0.0", ("wren", "wr"): "1.0.0"} for d in deps}
    windows = {d: ALL_DAYS for d in deps}
    releases = {("plain", "pl"): ["1.0.0", "2.0.0"], ("wren", "wr"): ["1.0.0", "2.0.0"]}
    rb = {("plain", "pl"): [[rng(None, "2.0.0")]], ("wren", "wr"): [[rng(None, "2.0.0")]]}
    for day, slots in enumerate((1, 2, 3, 4, 5, 6, 0)):
        p, used = plan_ok(fresh, day, slots, windows, running, releases, rb)
        assert used <= slots


def test_P3_rule4_counts_slots_not_upgrades_mixed_fill(fresh):
    """With slots left over after the groups, plain exposures must be served too."""
    deps = many(fresh, 3)
    fresh.rel("heron", "h", "1.0").expect(201)
    fresh.rel("heron", "h", "2.0").expect(201)
    fresh.release("pl", "1.0.0", 0).expect(201)
    fresh.release("pl", "2.0.0", 0).expect(201)
    fresh.adv("AH", "heron", "h", [rng(None, "2.0")], 80).expect(201)
    fresh.advisory("AP", "pl", [rng(None, "2.0.0")], 80).expect(201)
    for d in deps:
        fresh.scan_items(d, [("heron", "h", "1.0"), (None, "pl", "1.0.0")]).expect(200)
    plan = fresh.plan(0, 5).expect(201)["plan"]          # 1 slot for the heron group + 3 plain = 4 < 5
    assert len([u for u in plan["upgrades"] if u["ecosystem"] == "heron"]) == 3
    assert len([u for u in plan["upgrades"] if u["ecosystem"] == "plain"]) == 3


@pytest.mark.parametrize("slots", [0, 1, 2, 3, 5, 8])
@pytest.mark.parametrize("day", [0, 3])
def test_P2_P3_P1_random_like_world_obeys_slot_rules(fresh, slots, day):
    """A fixed mixed world over several ecosystems, held to rules 3 and 4 by slots."""
    deps = many(fresh, 6)
    rel = {("plain", "p1"): ["1.0.0", "1.1.0", "2.0.0"], ("wren", "w1"): ["1.0.0", "1.0.1-rc.1", "1.0.1", "2.0.0"],
           ("heron", "h1"): ["1.0", "1.0.post1", "1.1", "2.0"], ("crane", "c1"): ["1.0-1", "1.0-2", "1.1", "2:0.1"],
           ("crane", "p1"): ["1.0", "1.5"], ("wren", "p1"): ["0.9.0", "1.0.0"]}
    for (eco, name), vs in rel.items():
        for v in vs:
            fresh.rel(eco, name, v).expect(201)
    ranges = {("plain", "p1"): [rng(None, "2.0.0")], ("wren", "w1"): [rng("1.0.0", "1.0.1")],
              ("heron", "h1"): [rng(None, "1.1")], ("crane", "c1"): [rng(None, "1.1")],
              ("crane", "p1"): [rng(None, "1.5")], ("wren", "p1"): [rng(None, "1.0.0")]}
    n = 0
    for (eco, name), rr in ranges.items():
        n += 1
        fresh.adv(f"X{n}", eco, name, rr, 10 * n).expect(201)
    start = {("plain", "p1"): "1.0.0", ("wren", "w1"): "1.0.0", ("heron", "h1"): "1.0",
             ("crane", "c1"): "1.0-1", ("crane", "p1"): "1.0", ("wren", "p1"): "0.9.0"}
    running = {}
    for i, d in enumerate(deps):
        items = [k for j, k in enumerate(start) if (i + j) % 3 != 0]
        running[d] = {k: start[k] for k in items}
        fresh.scan_items(d, [(e, p, start[(e, p)]) for e, p in items]).expect(200)
    windows = {d: ALL_DAYS for d in deps}
    plan_ok(fresh, day, slots, windows, running, rel, {k: [v] for k, v in ranges.items()})


# ---- Y yanks ----------------------------------------------------------------------------------

def test_Y1_yank_answer_names_the_release_as_released(fresh):
    fresh.rel("heron", "libz", "2.0", 3).expect(201)
    j = fresh.yank("libz", "2.0.0", 9, ecosystem="heron").expect(200)
    assert j == {"yank": {"ecosystem": "heron", "package": "libz", "version": "2.0", "day": 9}}
    fresh.yank("libz", "2.0", 9, ecosystem="heron").expect(409, "already_yanked")
    fresh.yank("libz", "0!2.0.0.0", 10, ecosystem="heron").expect(409, "already_yanked")


def test_Y1_plain_default_ecosystem_and_unknown_release(fresh):
    fresh.release("libz", "1.2.0", 0).expect(201)
    j = fresh.yank("libz", "1.2.0", 1).expect(200)
    assert j == {"yank": {"ecosystem": "plain", "package": "libz", "version": "1.2.0", "day": 1}}
    fresh.yank("libz", "9.9.9", 2).expect(409, "unknown_release")
    fresh.yank("nolib", "1.0.0", 2).expect(409, "unknown_release")
    fresh.yank("libz", "1.2.0", 2, ecosystem="wren").expect(409, "unknown_release")       # another package
    fresh.yank("libz", "1.2.0", 3, ecosystem="plain").expect(409, "already_yanked")


def test_Y1_each_ecosystem_has_its_own_yanks(fresh):
    fresh.rel("wren", "libz", "1.0.0").expect(201)
    fresh.rel("crane", "libz", "1.0").expect(201)
    fresh.yank("libz", "1.0.0", 1, ecosystem="wren").expect(200)
    fresh.yank("libz", "1.0", 1, ecosystem="crane").expect(200)


@pytest.mark.parametrize("bad", [None, "", "Plain", "pip", 1, True])
def test_Y1_bad_ecosystem_422(fresh, bad):
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.call("POST", "/yanks", FEED, {"ecosystem": bad, "package": "libz", "version": "1.0.0", "day": 1}) \
        .expect(422, "validation_failed")


YANK_BAD = [("empty", {}), ("no-day", {"package": "libz", "version": "1.0.0"}),
            ("no-package", {"version": "1.0.0", "day": 1}), ("no-version", {"package": "libz", "day": 1}),
            ("extra", {"package": "libz", "version": "1.0.0", "day": 1, "x": 1}),
            ("bad-version", {"package": "libz", "version": "1.0", "day": 1}),
            ("bad-package", {"package": "LibZ", "version": "1.0.0", "day": 1}),
            ("day-neg", {"package": "libz", "version": "1.0.0", "day": -1}),
            ("day-str", {"package": "libz", "version": "1.0.0", "day": "1"}),
            ("version-int", {"package": "libz", "version": 1, "day": 1}), ("list", [])]


@pytest.mark.parametrize("name,body", YANK_BAD, ids=[n for n, _ in YANK_BAD])
def test_Y1_Y3_yank_validation(fresh, name, body):
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.call("POST", "/yanks", FEED, body).expect(422, "validation_failed")
    fresh.yank("libz", "1.0.0", 1).expect(200)                      # none of the above yanked it


def test_Y1_yank_version_text_in_ecosystem_grammar(fresh):
    fresh.rel("wren", "libz", "1.0.0").expect(201)
    fresh.yank("libz", "1.0", 1, ecosystem="wren").expect(422, "validation_failed")
    fresh.yank("libz", "1.0.0", 1, ecosystem="wren").expect(200)


def test_Y3_only_feed_may_yank(fresh):
    fresh.release("libz", "1.0.0", 0).expect(201)
    for tok in (OPS, SCAN, T1, T2):
        fresh.yank("libz", "1.0.0", 1, token=tok).expect(403, "forbidden")
    fresh.yank("libz", "1.0.0", 1, token="nope").expect(401, "unauthenticated")
    fresh.yank("libz", "1.0.0", 1, token=None).expect(401)
    fresh.yank("libz", "1.0.0", 1).expect(200)


def test_Y3_yank_idempotency_and_stale_time(fresh):
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.release("libz", "1.1.0", 0).expect(201)
    body = {"package": "libz", "version": "1.0.0", "day": 5}
    first = fresh.call("POST", "/yanks", FEED, body, key="y1")
    first.expect(200)
    again = fresh.call("POST", "/yanks", FEED, body, key="y1")
    assert (again.status, again.json) == (first.status, first.json)
    fresh.call("POST", "/yanks", FEED, {**body, "version": "1.1.0"}, key="y1").expect(409, "idempotency_key_reuse")
    fresh.call("POST", "/yanks", FEED, body, key=None).expect(422, "validation_failed")
    fresh.call("POST", "/yanks", FEED, body, key="y2").expect(409, "already_yanked")
    # refusals replay too: yank a never-released version, release it, replay
    ghost = {"package": "libz", "version": "3.0.0", "day": 6}
    r1 = fresh.call("POST", "/yanks", FEED, ghost, key="y3")
    r1.expect(409, "unknown_release")
    fresh.release("libz", "3.0.0", 6).expect(201)
    r2 = fresh.call("POST", "/yanks", FEED, ghost, key="y3")
    assert (r2.status, r2.json) == (r1.status, r1.json)
    # stale_time before the state error
    fresh.yank("libz", "9.9.9", 2).expect(409, "stale_time")
    fresh.yank("libz", "1.0.0", 2).expect(409, "stale_time")          # not already_yanked
    assert fresh.highest_day() == 6
    fresh.yank("libz", "1.0.0", 7).expect(409, "already_yanked")     # refusals do not raise the day
    assert fresh.highest_day() == 6
    fresh.yank("libz", "3.0.0", 8).expect(200)
    assert fresh.highest_day() == 8


def test_Y2_yanked_release_is_never_a_target_any_spelling(fresh):
    """Yanked releases: from the yank on, no plan upgrades to the yanked release; a scan may still report it."""
    deps = many(fresh, 3)
    for v in ("1.0", "2.0", "2.1"):
        fresh.rel("heron", "libz", v).expect(201)
    fresh.adv("A1", "heron", "libz", [rng(None, "2.0")], 80).expect(201)
    for d in deps:
        fresh.scan_items(d, [("heron", "libz", "1.0")]).expect(200)
    fresh.yank("libz", "2.0.0", 1, ecosystem="heron").expect(200)
    for day in (1, 2, 3):
        plan = fresh.plan(day, 5).expect(201)["plan"]
        assert {u["deployment_id"] for u in plan["upgrades"]} == set(deps)      # rule 4 forces 2.1
        assert all(vers.same("heron", u["version"], "2.1") for u in plan["upgrades"]), plan
    fresh.scan_items(deps[0], [("heron", "libz", "2.0")], 3).expect(200)         # scans may report it
    assert fresh.pkg_list(deps[0]) == [("heron", "libz", "2.0")]


def test_Y2_only_closer_yanked_leaves_the_exposure_open_without_an_upgrade(fresh):
    many(fresh, 2)
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.release("libz", "2.0.0", 0).expect(201)
    fresh.advisory("A1", "libz", [rng(None, "2.0.0")], 80, 1, 0).expect(201)
    fresh.scan("x01", {"libz": "1.0.0"}).expect(200)
    p = fresh.plan(0, 5).expect(201)["plan"]
    assert [u["version"] for u in p["upgrades"]] == ["2.0.0"]
    fresh.yank("libz", "2.0.0", 1).expect(200)
    assert fresh.plan(1, 5).expect(201)["plan"]["upgrades"] == []
    fresh.release("libz", "2.1.0", 2).expect(201)
    assert [u["version"] for u in fresh.plan(2, 5).expect(201)["plan"]["upgrades"]] == ["2.1.0"]


def test_Y2_yanked_release_can_still_be_a_range_bound_and_run(fresh):
    fresh.rel("wren", "w", "1.0.0").expect(201)
    fresh.rel("wren", "w", "2.0.0").expect(201)
    fresh.yank("w", "2.0.0", 1, ecosystem="wren").expect(200)
    fresh.adv("A1", "wren", "w", [rng("1.0.0", "2.0.0")], 5, 5, 1).expect(201)
    fresh.scan_items("d1", [("wren", "w", "2.0.0")], 2).expect(200)
    assert fresh.all_exposures() == []
    fresh.scan_items("d1", [("wren", "w", "1.0.0")], 3).expect(200)
    assert len(fresh.all_exposures()) == 1


def test_E_D7_rerelease_after_yank_is_already_released(fresh):
    fresh.rel("crane", "libz", "1.2").expect(201)
    fresh.yank("libz", "1.2", 1, ecosystem="crane").expect(200)
    fresh.rel("crane", "libz", "1.2", 2).expect(409, "already_released")
    fresh.rel("crane", "libz", "1.02-0", 2).expect(409, "already_released")


# ---- F freezes ----------------------------------------------------------------------------------

def test_F1_freeze_shape_and_permissions(fresh):
    j = fresh.freeze("d1", 12, 15, 10, token=T1).expect(201)
    assert j == {"freeze": {"deployment_id": "d1", "from": 12, "until": 15, "day": 10}}
    fresh.freeze("d3", 12, 12, 10, token=T2).expect(201)
    fresh.freeze("d2", 12, 20, 10).expect(201)                 # ops
    fresh.freeze("d1", 10, 10, 10, token=OPS).expect(201)      # from == day, until == from
    for tok in (FEED, SCAN):
        fresh.freeze("d1", 12, 15, 10, token=tok).expect(403, "forbidden")
    fresh.freeze("d1", 12, 15, 10, token="nope").expect(401)
    fresh.freeze("d1", 12, 15, 10, token=None).expect(401)
    assert fresh.highest_day() == 10


def test_F1_foreign_and_unknown_deployment_is_404_for_team(fresh):
    fresh.freeze("d3", 1, 2, 0, token=T1).expect(404, "not_found")
    fresh.freeze("d1", 1, 2, 0, token=T2).expect(404, "not_found")
    fresh.freeze("nope", 1, 2, 0, token=T1).expect(404, "not_found")
    fresh.freeze("nope", 1, 2, 0, token=OPS).expect(404, "not_found")
    assert fresh.highest_day() == 0


FREEZE_BAD = [("from-before-day", {"deployment_id": "d1", "from": 3, "until": 9, "day": 4}),
              ("until-before-from", {"deployment_id": "d1", "from": 6, "until": 5, "day": 4}),
              ("no-from", {"deployment_id": "d1", "until": 9, "day": 4}),
              ("no-until", {"deployment_id": "d1", "from": 5, "day": 4}),
              ("no-day", {"deployment_id": "d1", "from": 5, "until": 6}),
              ("no-deployment", {"from": 5, "until": 6, "day": 4}),
              ("from-neg", {"deployment_id": "d1", "from": -1, "until": 6, "day": 0}),
              ("from-str", {"deployment_id": "d1", "from": "5", "until": 6, "day": 4}),
              ("until-float", {"deployment_id": "d1", "from": 5, "until": 6.5, "day": 4}),
              ("until-bool", {"deployment_id": "d1", "from": 5, "until": True, "day": 0}),
              ("extra", {"deployment_id": "d1", "from": 5, "until": 6, "day": 4, "x": 1}),
              ("deployment-int", {"deployment_id": 1, "from": 5, "until": 6, "day": 4}),
              ("list", [])]


@pytest.mark.parametrize("name,body", FREEZE_BAD, ids=[n for n, _ in FREEZE_BAD])
def test_F1_freeze_validation_is_422(fresh, name, body):
    fresh.call("POST", "/freezes", OPS, body).expect(422, "validation_failed")
    assert fresh.highest_day() == 0


def test_F1_check_order_body_before_state_stale_before_404(fresh):
    fresh.release("zz", "1.0.0", 10).expect(201)
    # body (422) before the unknown deployment (404, a state check after stale_time: E-D1)
    fresh.freeze("nope", 3, 2, 10).expect(422)
    fresh.freeze("nope", 12, 13, 10).expect(404, "not_found")
    fresh.freeze("nope", 12, 13, 5).expect(409, "stale_time")
    fresh.freeze("d1", 12, 13, 5).expect(409, "stale_time")
    fresh.freeze("d1", 12, 13, 5, token=T2).expect(409, "stale_time")     # foreign + stale: stale first
    fresh.freeze("d1", 12, 13, 10, token=T2).expect(404, "not_found")


def test_F1_idempotency_key_required(fresh):
    fresh.call("POST", "/freezes", OPS, {"deployment_id": "d1", "from": 1, "until": 2, "day": 0},
               key=None).expect(422, "validation_failed")
    fresh.call("POST", "/freezes", OPS, {"deployment_id": "d1", "from": 1, "until": 2, "day": 0},
               key="k" * 201).expect(422)


@pytest.mark.parametrize("who", ["ops", "team"])
def test_F2_inclusive_frozen_range_excludes_the_deployment_from_plans(fresh, who):
    """Freezes: on every day from `from` to `until` the plan has no upgrade of the deployment."""
    many(fresh, 3, teams=("t1",))
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.release("libz", "2.0.0", 0).expect(201)
    fresh.advisory("A1", "libz", [rng(None, "2.0.0")], 80, 1, 0).expect(201)
    for d in ("x01", "x02", "x03"):
        fresh.scan(d, {"libz": "1.0.0"}).expect(200)
    fresh.freeze("x02", 7, 9, 5, token=OPS if who == "ops" else T1).expect(201)
    for day in range(5, 13):
        ups = {u["deployment_id"] for u in fresh.plan(day, 10).expect(201)["plan"]["upgrades"]}
        assert ups == ({"x01", "x03"} if 7 <= day <= 9 else {"x01", "x02", "x03"}), (day, ups)


def test_F2_freeze_is_in_absolute_days_not_mod_7_and_ignores_windows(fresh):
    deps = [{"deployment_id": "w1", "team_id": "t1", "criticality": 2, "windows": [0]},
            {"deployment_id": "w2", "team_id": "t1", "criticality": 2, "windows": [0, 1, 2, 3, 4, 5, 6]}]
    fresh.reset(fleet(deployments=deps)).expect(204)
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.release("libz", "2.0.0", 0).expect(201)
    fresh.advisory("A1", "libz", [rng(None, "2.0.0")], 80, 1, 0).expect(201)
    for d in ("w1", "w2"):
        fresh.scan(d, {"libz": "1.0.0"}).expect(200)
    fresh.freeze("w1", 14, 14, 0).expect(201)              # a day in w1's window (14 mod 7 = 0)
    fresh.freeze("w2", 8, 8, 0, token=T1).expect(201)
    assert {u["deployment_id"] for u in fresh.plan(7, 9).expect(201)["plan"]["upgrades"]} == {"w1", "w2"}
    assert {u["deployment_id"] for u in fresh.plan(8, 9).expect(201)["plan"]["upgrades"]} == set()
    assert {u["deployment_id"] for u in fresh.plan(14, 9).expect(201)["plan"]["upgrades"]} == {"w2"}
    assert {u["deployment_id"] for u in fresh.plan(21, 9).expect(201)["plan"]["upgrades"]} == {"w1", "w2"}


def test_F2_overlapping_freezes_union(fresh):
    many(fresh, 2)
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.release("libz", "2.0.0", 0).expect(201)
    fresh.advisory("A1", "libz", [rng(None, "2.0.0")], 80, 1, 0).expect(201)
    fresh.scan("x01", {"libz": "1.0.0"}).expect(200)
    fresh.freeze("x01", 3, 5, 0).expect(201)
    fresh.freeze("x01", 5, 8, 0).expect(201)
    fresh.freeze("x01", 4, 4, 0, token=T1).expect(201)
    for day in range(1, 12):
        ups = fresh.plan(day, 4).expect(201)["plan"]["upgrades"]
        assert bool(ups) == (day not in range(3, 9)), (day, ups)


def test_F2_freeze_does_not_change_exposures_or_what_runs(fresh):
    many(fresh, 1)
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.advisory("A1", "libz", [rng(None, None)], 80, 1, 0).expect(201)
    fresh.scan("x01", {"libz": "1.0.0"}, 1).expect(200)
    before = fresh.all_exposures()
    fresh.freeze("x01", 2, 30, 2).expect(201)
    assert fresh.all_exposures() == before
    assert fresh.packages("x01") == {"libz": "1.0.0"}


def test_F3_team_keys_scoped_to_the_team_and_survive_rotation(fresh):
    body = {"deployment_id": "d1", "from": 2, "until": 3, "day": 1}
    first = fresh.call("POST", "/freezes", T1, body, key="fk")
    first.expect(201)
    again = fresh.call("POST", "/freezes", T1, body, key="fk")
    assert (again.status, again.json) == (first.status, first.json)
    # another team using the same key is a different caller: its own first request (404: not its deployment)
    fresh.call("POST", "/freezes", T2, body, key="fk").expect(404, "not_found")
    # ops using the same key: also independent
    fresh.call("POST", "/freezes", OPS, {**body, "from": 9, "until": 9}, key="fk").expect(201)
    # same key, other body, same team: reuse
    fresh.call("POST", "/freezes", T1, {**body, "until": 4}, key="fk").expect(409, "idempotency_key_reuse")
    # the team's key survives a token rotation
    fresh.tokens(1, team_id="t1", token="t1-new").expect(200)
    again = fresh.call("POST", "/freezes", "t1-new", body, key="fk")
    assert (again.status, again.json) == (first.status, first.json)
    fresh.call("POST", "/freezes", T1, body, key="fk").expect(401)


def test_F3_freeze_idempotent_apply_once_and_refusals_replay(fresh):
    body = {"deployment_id": "d2", "from": 5, "until": 5, "day": 0}
    for _ in range(3):
        fresh.call("POST", "/freezes", OPS, body, key="once").expect(201)
    stale = {"deployment_id": "d2", "from": 5, "until": 5, "day": 0}
    fresh.release("zz", "1.0.0", 3).expect(201)
    r1 = fresh.call("POST", "/freezes", OPS, {**stale, "from": 6, "until": 6}, key="late")
    r1.expect(409, "stale_time")
    r2 = fresh.call("POST", "/freezes", OPS, {**stale, "from": 6, "until": 6}, key="late")
    assert (r2.status, r2.json) == (r1.status, r1.json)
    # a repeat of an earlier request is recognised before stale_time
    again = fresh.call("POST", "/freezes", OPS, body, key="once")
    again.expect(201)


# ---- X1 export / import carries the new state --------------------------------------------------

def _populate2(s):
    s.reset().expect(204)
    for eco, vs in (("wren", ["1.0.0", "2.0.0+x", "2.1.0"]), ("heron", ["1.0", "2.0", "2.1"]),
                    ("crane", ["1.0", "2.0-1", "3:1.0"]), ("plain", ["1.0.0", "2.0.0"])):
        for v in vs:
            s.rel(eco, "libz", v, 1).expect(201)
    s.adv("A1", "wren", "libz", [rng(None, "2.0.0")], 80, 100, 1).expect(201)
    s.adv("A2", "heron", "libz", [rng(None, "2.0")], 95, 100, 1).expect(201)
    s.adv("A3", "crane", "libz", [rng("1.0", "2.0-1")], 45, 100, 1).expect(201)
    s.adv("A4", "plain", "libz", [rng(None, "2.0.0")], 20, 100, 1).expect(201)
    for d in ("d1", "d2", "d3", "d10"):
        s.scan_items(d, [("wren", "libz", "1.0.0"), ("heron", "libz", "1.0.0"),
                         ("crane", "libz", "1.0-0"), ("plain", "libz", "1.0.0")], 2).expect(200)
    s.exploit("A2", 3).expect(200)
    s.yank("libz", "2.0", 3, ecosystem="heron").expect(200)
    s.freeze("d2", 4, 6, 3).expect(201)
    s.freeze("d10", 5, 5, 3, token=T2).expect(201)
    s.call("POST", "/yanks", FEED, {"ecosystem": "wren", "package": "libz", "version": "2.1.0", "day": 3},
           key="ykept").expect(200)
    s.call("POST", "/freezes", T1, {"deployment_id": "d1", "from": 9, "until": 10, "day": 3}, key="fkept").expect(201)
    s.plan(4, 3).expect(201)


def _observe2(s):
    out = {"deps": [s.deployment(d).json for d in ("d1", "d2", "d3", "d10")], "ex": s.all_exposures(),
           "summary": s.summary().json, "advs": [s.get_advisory(a).json for a in ("A1", "A2", "A3", "A4")]}
    out["probes"] = [
        s.yank("libz", "2.0.0", 9, ecosystem="heron").json, s.yank("libz", "2.1.0", 9, ecosystem="wren").json,
        s.rel("heron", "libz", "2.0.0", 9).json, s.plan(4, 3).json,
        s.call("POST", "/yanks", FEED, {"ecosystem": "wren", "package": "libz", "version": "2.1.0", "day": 3},
               key="ykept").json,
        s.call("POST", "/freezes", T1, {"deployment_id": "d1", "from": 9, "until": 10, "day": 3},
               key="fkept").json,
        s.call("POST", "/freezes", T1, {"deployment_id": "d1", "from": 9, "until": 10, "day": 3},
               key="fkept").status,
    ]
    return out


def test_X1_roundtrip_with_ecosystems_yanks_freezes(svc):
    _populate2(svc)
    doc = svc.export().expect(200)
    before = _observe2(svc)
    svc.reset({"teams": [{"team_id": "z", "token": "zt"}], "deployments": [], "feed_token": "zf",
               "scanner_token": "zs", "ops_token": "zo"}).expect(204)
    svc.import_(doc).expect(204)
    assert _observe2(svc) == before


def test_X1_import_keeps_yank_and_freeze_effects_on_later_plans(svc):
    _populate2(svc)
    doc = svc.export().expect(200)
    svc.reset().expect(204)
    svc.import_(doc).expect(204)
    plan = svc.plan(5, 20).expect(201)["plan"]            # d2 frozen 4..6, d10 frozen on 5
    deps = {u["deployment_id"] for u in plan["upgrades"]}
    assert "d2" not in deps and "d10" not in deps
    assert all(not (u["ecosystem"] == "heron" and vers.same("heron", u["version"], "2.0")) for u in plan["upgrades"])
    assert all(not (u["ecosystem"] == "wren" and vers.same("wren", u["version"], "2.1.0")) for u in plan["upgrades"])
    plan = svc.plan(7, 20).expect(201)["plan"]
    assert {"d2", "d10"} <= {u["deployment_id"] for u in plan["upgrades"]}


@pytest.mark.parametrize("doc", [{}, [], "x", 3, None, {"teams": []}, [1, 2]])
def test_X3_foreign_document_is_422(svc, doc):
    _populate2(svc)
    before = svc.summary().json
    svc.import_(doc).expect(422, "validation_failed")
    assert svc.summary().json == before


def test_X3_tampered_document_is_422(svc):
    import copy
    _populate2(svc)
    doc = svc.export().expect(200)
    before = (svc.summary().json, svc.all_exposures())

    def leaves(node, path=()):
        if isinstance(node, dict):
            for k, v in node.items():
                yield from leaves(v, path + (k,))
        elif isinstance(node, list):
            for i, v in enumerate(node):
                yield from leaves(v, path + (i,))
        else:
            yield path, node
    ls = list(leaves(doc))
    for path, value in ls[:: max(1, len(ls) // 10)][:10]:
        bad = copy.deepcopy(doc)
        cur = bad
        for p in path[:-1]:
            cur = cur[p]
        cur[path[-1]] = (not value) if isinstance(value, bool) else value + 1 if isinstance(value, int) \
            else (value + "x") if isinstance(value, str) else "tampered"
        svc.import_(bad).expect(422)
    assert (svc.summary().json, svc.all_exposures()) == before
