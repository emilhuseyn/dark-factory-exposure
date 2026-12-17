"""Stage 3 ledger Q1-Q6 and T1-T3: requirements on releases, and `via` on exposures."""
from __future__ import annotations

import pytest

import vers
from helpers import FEED, OPS, T1, T2, rng

ECOS = list(vers.ECOSYSTEMS)


def req(package, introduced=None, fixed=None):
    return {"package": package, "range": {"introduced": introduced, "fixed": fixed}}


def release(s, eco, package, version, requires=None, day=0, **kw):
    extra = dict(kw)
    if requires is not None:
        extra["requires"] = requires
    return s.release(package, version, day, ecosystem=eco, **extra)


# ---- Q5 the record ------------------------------------------------------------------------------

def test_Q5_release_record_always_shows_requires(fresh):
    j = release(fresh, "wren", "app", "1.0.0").expect(201)
    assert j == {"release": {"ecosystem": "wren", "package": "app", "version": "1.0.0", "day": 0, "requires": []}}
    reqs = [req("libz", "1.2.0", "2.0.0"), req("other", None, None)]
    j = release(fresh, "wren", "app", "2.0.0", reqs).expect(201)
    assert j["release"]["requires"] == reqs
    assert j["release"]["version"] == "2.0.0"
    j = release(fresh, "wren", "app", "3.0.0", []).expect(201)
    assert j["release"]["requires"] == []
    j = fresh.release("plainapp", "1.0.0", 0).expect(201)
    assert j["release"]["requires"] == [] and j["release"]["ecosystem"] == "plain"


def test_Q5_ranges_are_shown_as_published(fresh):
    reqs = [req("libz", "1.2.0+b1", "2.0.0")]
    j = release(fresh, "wren", "app", "1.0.0", reqs).expect(201)
    assert j["release"]["requires"] == reqs
    reqs = [req("libz", "0!1.0", "1.0.0.0.1")]
    j = release(fresh, "heron", "app", "1.0", reqs).expect(201)
    assert j["release"]["requires"] == reqs


# ---- Q1 / Q2 / Q3 validation ----------------------------------------------------------------------

BAD_REQUIRES = [
    ("null", None), ("object", {}), ("string", "libz"), ("number", 3), ("true", True),
    ("eleven", [req(f"lib{i}", None, None) for i in range(11)]),
    ("entry-string", ["libz"]), ("entry-null", [None]), ("entry-list", [["libz"]]),
    ("entry-empty", [{}]),
    ("no-range", [{"package": "libz"}]), ("no-package", [{"range": {"introduced": None, "fixed": None}}]),
    ("range-null", [{"package": "libz", "range": None}]),
    ("range-list", [{"package": "libz", "range": []}]),
    ("range-no-fixed", [{"package": "libz", "range": {"introduced": "1.0.0"}}]),
    ("range-no-introduced", [{"package": "libz", "range": {"fixed": "1.0.0"}}]),
    ("range-extra", [{"package": "libz", "range": {"introduced": None, "fixed": None, "x": 1}}]),
    ("entry-extra", [{"package": "libz", "range": {"introduced": None, "fixed": None}, "x": 1}]),
    ("entry-ecosystem", [{"ecosystem": "wren", "package": "libz", "range": {"introduced": None, "fixed": None}}]),
    ("entry-ecosystem-null", [{"ecosystem": None, "package": "libz", "range": {"introduced": None, "fixed": None}}]),
    ("package-upper", [req("LibZ")]), ("package-empty", [req("")]), ("package-int", [req(5)]),
    ("package-null", [req(None)]), ("package-long", [req("a" * 65)]), ("package-newline", [req("libz\n")]),
    ("package-space", [req("lib z")]),
    ("own-package", [req("app")]), ("duplicate", [req("libz"), req("libz", "1.0.0", None)]),
    ("duplicate-after-other", [req("libz"), req("other"), req("libz")]),
    ("bound-bad-version", [req("libz", "1.0", None)]), ("bound-int", [req("libz", 1, None)]),
    ("fixed-bad-version", [req("libz", None, "x")]), ("bound-list", [req("libz", ["1.0.0"], None)]),
    ("inverted", [req("libz", "2.0.0", "1.0.0")]), ("equal", [req("libz", "1.0.0", "1.0.0")]),
    ("one-bad-of-two", [req("libz", "1.0.0", "2.0.0"), req("other", "2.0.0", "2.0.0")]),
]


@pytest.mark.parametrize("name,value", BAD_REQUIRES, ids=[n for n, _ in BAD_REQUIRES])
def test_Q1_Q2_Q3_bad_requires_is_422_and_releases_nothing(fresh, name, value):
    """Requirements: a list of up to 10 entries {package, range}; anything else is 422."""
    fresh.call("POST", "/releases", FEED, {"ecosystem": "wren", "package": "app", "version": "1.0.0", "day": 0,
                                           "requires": value}).expect(422, "validation_failed")
    release(fresh, "wren", "app", "1.0.0").expect(201)        # not already_released: nothing was kept


def test_Q1_ten_entries_and_none_are_valid(fresh):
    ten = [req(f"lib{i}", "1.0.0", "2.0.0") for i in range(10)]
    j = release(fresh, "wren", "app", "1.0.0", ten).expect(201)
    assert j["release"]["requires"] == ten
    release(fresh, "wren", "app", "2.0.0", []).expect(201)
    release(fresh, "wren", "app", "3.0.0").expect(201)


@pytest.mark.parametrize("eco", ECOS)
def test_Q1_requires_in_every_ecosystem_and_default_plain(fresh, eco):
    first = vers.CHAINS[eco][2]
    second = vers.CHAINS[eco][5]
    j = release(fresh, eco, "app", vers.CHAINS[eco][1], [req("libz", first, second)]).expect(201)
    assert j["release"]["requires"] == [req("libz", first, second)]
    j = fresh.release("papp", "1.0.0", 0, requires=[req("libz", "1.0.0", "2.0.0")]).expect(201)     # plain by default
    assert j["release"]["ecosystem"] == "plain"


@pytest.mark.parametrize("eco", ECOS)
def test_Q3_bounds_are_validated_and_ordered_in_the_ecosystem(fresh, eco):
    chain = vers.CHAINS[eco]
    for i, j in ((1, 3), (2, 6), (0, len(chain) - 1)):
        release(fresh, eco, f"ok{i}", "1.0.0" if eco in ("plain", "wren") else "1.0",
                [req("libz", chain[i], chain[j])]).expect(201)
        release(fresh, eco, "bad", "1.0.0" if eco in ("plain", "wren") else "1.0",
                [req("libz", chain[j], chain[i])]).expect(422, "validation_failed")
    for t in vers.INVALID[eco][:6]:
        release(fresh, eco, "bad", "1.0.0" if eco in ("plain", "wren") else "1.0",
                [req("libz", t, None)]).expect(422, "validation_failed")
        release(fresh, eco, "bad", "1.0.0" if eco in ("plain", "wren") else "1.0",
                [req("libz", None, t)]).expect(422, "validation_failed")
    for a, b in vers.SAME[eco][:3]:
        release(fresh, eco, "bad", "1.0.0" if eco in ("plain", "wren") else "1.0",
                [req("libz", a, b)]).expect(422, "validation_failed")      # the same version twice
    release(fresh, eco, "bad", "1.0.0" if eco in ("plain", "wren") else "1.0", [req("libz")]).expect(201)


def test_Q2_same_package_name_in_another_ecosystem_is_not_the_own_package(fresh):
    """The own package is (ecosystem, name): requiring the same name in the release's ecosystem is the own."""
    release(fresh, "wren", "libz", "1.0.0", [req("libz")]).expect(422)
    release(fresh, "wren", "libz", "1.0.0", [req("other")]).expect(201)


def test_Q4_required_package_need_not_be_released(fresh):
    release(fresh, "crane", "app", "1.0", [req("ghost", "1.0", "2.0")]).expect(201)
    fresh.scan_items("d1", [("crane", "app", "1.0")]).expect(200)
    assert fresh.pkg_list("d1") == [("crane", "app", "1.0")]


def test_Q1_requires_validation_precedes_state_errors_and_stale_time(fresh):
    release(fresh, "wren", "app", "1.0.0").expect(201)
    release(fresh, "wren", "app", "1.0.0", [req("app")]).expect(422)       # body error beats already_released
    fresh.release("zz", "1.0.0", 10).expect(201)
    release(fresh, "wren", "app", "2.0.0", [req("lib")], day=3).expect(409, "stale_time")


def test_C_D3_same_version_other_spelling_is_already_released_whatever_requires(fresh):
    release(fresh, "wren", "app", "1.0.0", [req("libz", "1.0.0", "2.0.0")]).expect(201)
    release(fresh, "wren", "app", "1.0.0+b2", [req("other")]).expect(409, "already_released")
    release(fresh, "wren", "app", "1.0.0+b2", []).expect(409, "already_released")
    release(fresh, "wren", "app", "1.0.0", [req("libz", "1.0.0", "2.0.0")]).expect(409, "already_released")


def test_Q5_requires_replay_returns_the_same_record(fresh):
    body = {"ecosystem": "wren", "package": "app", "version": "1.0.0", "day": 0,
            "requires": [req("libz", "1.0.0", "2.0.0")]}
    a = fresh.call("POST", "/releases", FEED, body, key="rq")
    a.expect(201)
    b = fresh.call("POST", "/releases", FEED, body, key="rq")
    assert (b.status, b.json) == (a.status, a.json)
    other = {**body, "requires": []}
    fresh.call("POST", "/releases", FEED, other, key="rq").expect(409, "idempotency_key_reuse")


# ---- T1 / T2 via ---------------------------------------------------------------------------------------

def setup_dep(s, deployment, items, releases):
    """releases: [(eco, package, version, requires)]; items: [(eco, package, version)]."""
    for eco, p, v, rq in releases:
        release(s, eco, p, v, rq).expect(201)
    s.scan_items(deployment, items).expect(200)


def vias(s, advisory_ids=None, **params):
    return {(e["deployment_id"], e["advisory_id"]): e["via"] for e in s.all_exposures(**params)}


def advise_all(s, eco, packages, severity=50):
    for i, p in enumerate(packages):
        s.adv(f"V-{p}", eco, p, [rng(None, None)], severity).expect(201)


def test_T1_T2_top_level_package_is_its_own_via(fresh):
    setup_dep(fresh, "d1", [("wren", "solo", "1.0.0")], [("wren", "solo", "1.0.0", [])])
    advise_all(fresh, "wren", ["solo"])
    assert vias(fresh) == {("d1", "V-solo"): ["solo"]}


def test_T2_chain_and_diamond_names_in_package_order(fresh):
    """The spec's example: libz brought in by api and worker (both top-level)."""
    rel = [("wren", "libz", "1.0.0", []), ("wren", "api", "1.0.0", [req("libz", "1.0.0", "2.0.0")]),
           ("wren", "worker", "1.0.0", [req("libz", None, None)]), ("wren", "app", "1.0.0", [req("api"), req("worker")])]
    setup_dep(fresh, "d1", [("wren", "libz", "1.0.0"), ("wren", "api", "1.0.0"), ("wren", "worker", "1.0.0")], rel)
    advise_all(fresh, "wren", ["libz", "api", "worker"])
    got = vias(fresh)
    assert got[("d1", "V-libz")] == ["api", "worker"]
    assert got[("d1", "V-api")] == ["api"] and got[("d1", "V-worker")] == ["worker"]
    # app is not running, so it is no top-level package
    fresh.scan_items("d1", [("wren", "libz", "1.0.0"), ("wren", "api", "1.0.0"), ("wren", "worker", "1.0.0"),
                            ("wren", "app", "1.0.0")]).expect(200)
    advise_all_extra = fresh.adv("V-app", "wren", "app", [rng(None, None)], 50)
    advise_all_extra.expect(201)
    got = vias(fresh)
    assert got[("d1", "V-libz")] == ["app"] and got[("d1", "V-api")] == ["app"]
    assert got[("d1", "V-worker")] == ["app"] and got[("d1", "V-app")] == ["app"]


def test_T2_deeper_chain_through_three_levels(fresh):
    rel = [("crane", "a", "1.0", []), ("crane", "b", "1.0", [req("a")]), ("crane", "c", "1.0", [req("b")]),
           ("crane", "d", "1.0", [req("b"), req("a")])]
    setup_dep(fresh, "d1", [("crane", n, "1.0") for n in "abcd"], rel)
    advise_all(fresh, "crane", list("abcd"))
    got = vias(fresh)
    assert got[("d1", "V-a")] == ["c", "d"] and got[("d1", "V-b")] == ["c", "d"]
    assert got[("d1", "V-c")] == ["c"] and got[("d1", "V-d")] == ["d"]


def test_T2_names_without_repeats_when_reached_through_two_paths(fresh):
    rel = [("heron", "base", "1.0", []), ("heron", "mid1", "1.0", [req("base")]), ("heron", "mid2", "1.0", [req("base")]),
           ("heron", "top", "1.0", [req("mid1"), req("mid2"), req("base")])]
    setup_dep(fresh, "d1", [("heron", n, "1.0") for n in ("base", "mid1", "mid2", "top")], rel)
    advise_all(fresh, "heron", ["base"])
    assert vias(fresh) == {("d1", "V-base"): ["top"]}


def test_T2_package_order_is_string_order(fresh):
    names = ["zeta", "a-b", "a1", "alpha", "0lib"]
    rel = [("plain", "shared", "1.0.0", [])] + [("plain", n, "1.0.0", [req("shared")]) for n in names]
    for eco, p, v, rq in rel:
        fresh.release(p, v, 0, requires=rq).expect(201)
    fresh.scan("d1", {p: "1.0.0" for p in ["shared", *names]}).expect(200)
    fresh.advisory("V1", "shared", [rng(None, None)], 5, 5, 0).expect(201)
    assert vias(fresh) == {("d1", "V1"): sorted(names)}


def test_T2_cycle_with_no_top_has_empty_via(fresh):
    rel = [("wren", "x", "1.0.0", [req("y")]), ("wren", "y", "1.0.0", [req("x")])]
    setup_dep(fresh, "d1", [("wren", "x", "1.0.0"), ("wren", "y", "1.0.0")], rel)
    advise_all(fresh, "wren", ["x", "y"])
    assert vias(fresh) == {("d1", "V-x"): [], ("d1", "V-y"): []}


def test_T2_cycle_reached_from_a_top_level_package(fresh):
    rel = [("wren", "x", "1.0.0", [req("y")]), ("wren", "y", "1.0.0", [req("x")]),
           ("wren", "top", "1.0.0", [req("x")])]
    setup_dep(fresh, "d1", [("wren", n, "1.0.0") for n in ("x", "y", "top")], rel)
    advise_all(fresh, "wren", ["x", "y", "top"])
    assert vias(fresh) == {("d1", "V-x"): ["top"], ("d1", "V-y"): ["top"], ("d1", "V-top"): ["top"]}


def test_T2_longer_cycle_and_two_node_cycle_with_a_tail(fresh):
    rel = [("wren", "a", "1.0.0", [req("b")]), ("wren", "b", "1.0.0", [req("c")]), ("wren", "c", "1.0.0", [req("a")]),
           ("wren", "z", "1.0.0", [req("c")])]
    setup_dep(fresh, "d1", [("wren", n, "1.0.0") for n in "abcz"], rel)
    advise_all(fresh, "wren", list("abcz"))
    assert vias(fresh) == {("d1", f"V-{n}"): ["z"] for n in "abcz"}


def test_T1_a_requirement_that_does_not_hold_still_counts_as_requiring(fresh):
    """Requirements: a package requires another when the running release lists it (holds or not)."""
    rel = [("wren", "libz", "1.0.0", []), ("wren", "libz", "3.0.0", []),
           ("wren", "api", "1.0.0", [req("libz", None, "2.0.0")])]
    setup_dep(fresh, "d1", [("wren", "libz", "3.0.0"), ("wren", "api", "1.0.0")], rel)
    advise_all(fresh, "wren", ["libz"])
    assert vias(fresh) == {("d1", "V-libz"): ["api"]}


def test_T1_a_required_package_that_is_not_running_makes_no_edge(fresh):
    rel = [("wren", "api", "1.0.0", [req("libz"), req("worker")]), ("wren", "worker", "1.0.0", [])]
    setup_dep(fresh, "d1", [("wren", "api", "1.0.0"), ("wren", "worker", "1.0.0")], rel)
    advise_all(fresh, "wren", ["api", "worker"])
    assert vias(fresh) == {("d1", "V-api"): ["api"], ("d1", "V-worker"): ["api"]}


def test_T2_requirements_stay_inside_the_ecosystem(fresh):
    release(fresh, "wren", "libz", "1.0.0", []).expect(201)
    release(fresh, "crane", "libz", "1.0", []).expect(201)
    release(fresh, "wren", "app", "1.0.0", [req("libz")]).expect(201)
    fresh.scan_items("d1", [("wren", "libz", "1.0.0"), ("crane", "libz", "1.0"), ("wren", "app", "1.0.0")]).expect(200)
    fresh.adv("W", "wren", "libz", [rng(None, None)], 5).expect(201)
    fresh.adv("C", "crane", "libz", [rng(None, None)], 5).expect(201)
    assert vias(fresh) == {("d1", "W"): ["app"], ("d1", "C"): ["libz"]}


def test_T2_a_package_requiring_nothing_that_runs_is_top_level_even_if_not_required(fresh):
    rel = [("plain", "lone", "1.0.0", [req("ghost")])]
    for eco, p, v, rq in rel:
        fresh.release(p, v, 0, requires=rq).expect(201)
    fresh.scan("d1", {"lone": "1.0.0"}).expect(200)
    fresh.advisory("V1", "lone", [rng(None, None)], 5, 5, 0).expect(201)
    assert vias(fresh) == {("d1", "V1"): ["lone"]}


def test_T2_via_per_deployment_differs(fresh):
    rel = [("wren", "libz", "1.0.0", []), ("wren", "api", "1.0.0", [req("libz")])]
    for eco, p, v, rq in rel:
        release(fresh, eco, p, v, rq).expect(201)
    fresh.scan_items("d1", [("wren", "libz", "1.0.0"), ("wren", "api", "1.0.0")]).expect(200)
    fresh.scan_items("d2", [("wren", "libz", "1.0.0")]).expect(200)
    advise_all(fresh, "wren", ["libz"])
    assert vias(fresh) == {("d1", "V-libz"): ["api"], ("d2", "V-libz"): ["libz"]}
    assert vias(fresh, token=T1) == {("d1", "V-libz"): ["api"], ("d2", "V-libz"): ["libz"]}


def test_Q6_requirements_follow_the_release_of_the_running_version_any_spelling(fresh):
    rel = [("heron", "libz", "1.0", []), ("heron", "app", "2.0", [req("libz")])]
    for eco, p, v, rq in rel:
        release(fresh, eco, p, v, rq).expect(201)
    fresh.scan_items("d1", [("heron", "libz", "1.0"), ("heron", "app", "2.0.0")]).expect(200)     # another spelling
    advise_all(fresh, "heron", ["libz"])
    assert vias(fresh) == {("d1", "V-libz"): ["app"]}
    fresh.scan_items("d1", [("heron", "libz", "0!1.0.0"), ("heron", "app", "0!2.0")]).expect(200)
    assert vias(fresh) == {("d1", "V-libz"): ["app"]}


# ---- T3 via follows rescans -----------------------------------------------------------------------------

def test_T3_via_follows_rescans(fresh):
    rel = [("wren", "libz", "1.0.0", []), ("wren", "api", "1.0.0", [req("libz")]), ("wren", "api", "2.0.0", []),
           ("wren", "worker", "1.0.0", [req("libz")])]
    for eco, p, v, rq in rel:
        release(fresh, eco, p, v, rq).expect(201)
    fresh.adv("A1", "wren", "libz", [rng(None, None)], 50).expect(201)
    fresh.scan_items("d1", [("wren", "libz", "1.0.0")], 1).expect(200)
    assert vias(fresh) == {("d1", "A1"): ["libz"]}
    fresh.scan_items("d1", [("wren", "libz", "1.0.0"), ("wren", "api", "1.0.0")], 2).expect(200)
    assert vias(fresh) == {("d1", "A1"): ["api"]}
    fresh.scan_items("d1", [("wren", "libz", "1.0.0"), ("wren", "api", "1.0.0"), ("wren", "worker", "1.0.0")], 3).expect(200)
    assert vias(fresh) == {("d1", "A1"): ["api", "worker"]}
    e = fresh.all_exposures()[0]
    assert e["opened_day"] == 1                                  # the same exposure all along
    fresh.scan_items("d1", [("wren", "libz", "1.0.0"), ("wren", "api", "2.0.0"), ("wren", "worker", "1.0.0")], 4).expect(200)
    assert vias(fresh) == {("d1", "A1"): ["worker"]}              # api 2.0.0 requires nothing
    fresh.scan_items("d1", [("wren", "libz", "1.0.0"), ("wren", "api", "2.0.0")], 5).expect(200)
    assert vias(fresh) == {("d1", "A1"): ["libz"]}
    assert fresh.all_exposures()[0]["opened_day"] == 1


def test_T3_via_is_present_after_publication_and_in_every_read(fresh):
    rel = [("wren", "libz", "1.0.0", []), ("wren", "api", "1.0.0", [req("libz")])]
    for eco, p, v, rq in rel:
        release(fresh, eco, p, v, rq).expect(201)
    fresh.scan_items("d1", [("wren", "libz", "1.0.0"), ("wren", "api", "1.0.0")], 1).expect(200)
    fresh.adv("A9", "wren", "libz", [rng(None, None)], 95, 5, 2).expect(201)       # published after the scan
    j = fresh.exposures().expect(200)["exposures"]
    assert len(j) == 1 and j[0]["via"] == ["api"] and j[0]["opened_day"] == 2
    assert fresh.exposures(T1, ecosystem="wren", limit=1).expect(200)["exposures"][0]["via"] == ["api"]
    assert fresh.exposures(deployment_id="d1").expect(200)["exposures"][0]["via"] == ["api"]


def test_T3_a_release_cannot_change_via_releases_are_immutable(fresh):
    release(fresh, "wren", "libz", "1.0.0", []).expect(201)
    release(fresh, "wren", "api", "1.0.0", [req("libz")]).expect(201)
    fresh.scan_items("d1", [("wren", "libz", "1.0.0"), ("wren", "api", "1.0.0")], 1).expect(200)
    fresh.adv("A1", "wren", "libz", [rng(None, None)], 50, 10, 1).expect(201)
    release(fresh, "wren", "api", "1.0.0+x", [], day=1).expect(409, "already_released")    # cannot re-release without requires
    assert vias(fresh) == {("d1", "A1"): ["api"]}
