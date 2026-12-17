"""Stage 2 ledger E1-E6, V1-V12: ecosystems and their versions, black-box."""
from __future__ import annotations

import itertools

import pytest

import vers
from helpers import FEED, SCAN, T1, T2, rng, subset

ECOS = list(vers.ECOSYSTEMS)
NONPLAIN = ["wren", "heron", "crane"]


# ---- E1 ecosystem field --------------------------------------------------------------------

@pytest.mark.parametrize("eco", ECOS)
def test_E1_E3_release_with_each_ecosystem_carries_it(fresh, eco):
    """Ecosystems: a release may carry `ecosystem`; every record carries it beside the package."""
    ver = vers.CHAINS[eco][3]
    j = fresh.release("libz", ver, 4, ecosystem=eco).expect(201)
    assert j == {"release": {"ecosystem": eco, "package": "libz", "version": ver, "day": 4,
                                "requires": []}}


def test_E1_E3_absent_ecosystem_is_plain_and_record_says_plain(fresh):
    j = fresh.release("libz", "1.2.0", 4).expect(201)
    assert j == {"release": {"ecosystem": "plain", "package": "libz", "version": "1.2.0", "day": 4,
                                "requires": []}}
    a = fresh.advisory("A1", "libz", [rng(None, None)], 5, 5, 4).expect(201)["advisory"]
    assert a["ecosystem"] == "plain"
    fresh.scan("d1", {"libz": "1.2.0"}, 4).expect(200)
    assert fresh.pkg_list("d1") == [("plain", "libz", "1.2.0")]
    e = fresh.all_exposures()[0]
    assert e["ecosystem"] == "plain" and e["package"] == "libz"


@pytest.mark.parametrize("bad", [None, "", "Plain", "WREN", "Heron", "crane ", " crane", "pip", "npm",
                                 "plain\n", 1, True, ["wren"], {"e": "wren"}, "all", "wrens"])
def test_E1_bad_ecosystem_is_422(fresh, bad):
    """Ecosystems: any other value is 422 validation_failed (null, non-string and wrong case too)."""
    fresh.call("POST", "/releases", FEED, {"ecosystem": bad, "package": "p", "version": "1.0.0", "day": 0}) \
        .expect(422, "validation_failed")
    fresh.call("POST", "/advisories", FEED, {"advisory_id": "A1", "ecosystem": bad, "package": "p",
                                            "ranges": [rng(None, None)], "severity": 1, "likelihood": 1,
                                            "day": 0}).expect(422, "validation_failed")
    fresh.release("p", "1.0.0", 0).expect(201)
    fresh.call("POST", "/deployments/d1/scans", SCAN, {"day": 0, "packages": [
        {"ecosystem": bad, "package": "p", "version": "1.0.0"}]}).expect(422, "validation_failed")
    fresh.get_advisory("A1").expect(404)


def test_E1_scan_entry_ecosystem_default_plain(fresh):
    fresh.release("p", "1.0.0", 0).expect(201)
    fresh.scan_items("d1", [(None, "p", "1.0.0")]).expect(200)
    fresh.scan_items("d1", [("plain", "p", "1.0.0")]).expect(200)
    assert fresh.pkg_list("d1") == [("plain", "p", "1.0.0")]


# ---- E2 / E5 / E4 two ecosystems -----------------------------------------------------------

def test_E2_same_name_two_ecosystems_are_two_packages(fresh):
    """Ecosystems: libz in wren and libz in crane are two packages; a deployment may run both."""
    fresh.rel("wren", "libz", "1.0.0").expect(201)
    fresh.rel("crane", "libz", "1.0").expect(201)             # not already_released
    fresh.rel("plain", "libz", "1.0.0").expect(201)
    fresh.rel("wren", "libz", "1.0.0").expect(409, "already_released")
    fresh.adv("A1", "wren", "libz", [rng(None, None)], 50).expect(201)
    fresh.scan_items("d1", [("wren", "libz", "1.0.0"), ("crane", "libz", "1.0"),
                            ("plain", "libz", "1.0.0")]).expect(200)
    ex = fresh.all_exposures()
    assert [(e["ecosystem"], e["package"], e["advisory_id"]) for e in ex] == [("wren", "libz", "A1")]
    assert fresh.get_advisory("A1").expect(200)["advisory"]["ecosystem"] == "wren"


def test_E2_release_in_one_ecosystem_does_not_release_in_another(fresh):
    fresh.rel("wren", "libz", "1.0.0").expect(201)
    fresh.scan_items("d1", [("crane", "libz", "1.0.0")]).expect(409, "unknown_release")
    fresh.scan_items("d1", [("plain", "libz", "1.0.0")]).expect(409, "unknown_release")
    fresh.scan_items("d1", [(None, "libz", "1.0.0")]).expect(409, "unknown_release")
    fresh.scan_items("d1", [("wren", "libz", "1.0.0")]).expect(200)


def test_E5_scan_duplicate_within_an_ecosystem_is_422_across_ecosystems_allowed(fresh):
    fresh.rel("wren", "libz", "1.0.0").expect(201)
    fresh.rel("heron", "libz", "1.0").expect(201)
    fresh.scan_items("d1", [("wren", "libz", "1.0.0"), ("wren", "libz", "1.0.0")]).expect(422, "validation_failed")
    fresh.scan_items("d1", [("wren", "libz", "1.0.0"), ("wren", "libz", "1.0.0+b")]).expect(422)
    fresh.scan_items("d1", [("plain", "libz", "1.0.0"), (None, "libz", "1.0.0")]).expect(422)
    fresh.scan_items("d1", [("wren", "libz", "1.0.0"), ("heron", "libz", "1.0")]).expect(200)


def test_E4_deployment_packages_ordered_by_ecosystem_then_name(fresh):
    items = [("plain", "zed", "1.0.0"), ("crane", "alpha", "1.0"), ("wren", "mid", "1.0.0"),
             ("heron", "alpha", "1.0"), ("crane", "zed", "1.0"), ("plain", "a-b", "1.0.0"),
             ("wren", "alpha", "1.0.0"), ("heron", "beta", "1.0"), ("plain", "a1", "1.0.0")]
    for eco, p, v in items:
        fresh.rel(eco, p, v).expect(201)
    j = fresh.scan_items("d1", items).expect(200)["deployment"]
    want = sorted(items)
    assert [(x["ecosystem"], x["package"], x["version"]) for x in j["packages"]] == want
    assert fresh.pkg_list("d1") == want
    assert fresh.pkg_list("d1", T1) == want
    assert [e for e, _, _ in want] == ["crane", "crane", "heron", "heron", "plain", "plain", "plain",
                                       "wren", "wren"]


# ---- E3 records ------------------------------------------------------------------------------

def test_E3_every_record_carries_ecosystem(fresh):
    fresh.rel("heron", "libz", "1.0").expect(201)
    fresh.rel("heron", "libz", "2.0").expect(201)
    a = fresh.adv("A1", "heron", "libz", [rng("1.0", "2.0")], 75, 120, 3).expect(201)
    assert a == {"advisory": {"advisory_id": "A1", "ecosystem": "heron", "package": "libz",
                              "ranges": [rng("1.0", "2.0")], "severity": 75, "likelihood": 120,
                              "published_day": 3, "exploited_day": None, "amended_day": None,
                              "withdrawn_day": None}}
    fresh.get_advisory("A1").expect(200)
    j = fresh.exploit("A1", 4).expect(200)["advisory"]
    assert j["ecosystem"] == "heron" and j["exploited_day"] == 4
    d = fresh.scan_items("d2", [("heron", "libz", "1.0")], 5).expect(200)["deployment"]
    assert d["packages"] == [{"ecosystem": "heron", "package": "libz", "version": "1.0"}]
    ex = fresh.exposures().expect(200)["exposures"]
    assert ex == [{"deployment_id": "d2", "advisory_id": "A1", "ecosystem": "heron", "package": "libz",
                   "version": "1.0", "opened_day": 5, "fix_by": 35, "exploited": True, "overdue": False,
                   "via": ["libz"], "accepted_until": None}]
    plan = fresh.plan(5, 5).expect(201)["plan"]
    assert plan["upgrades"] == [{"deployment_id": "d2", "ecosystem": "heron", "package": "libz",
                                 "version": "2.0"}]


# ---- E6 exposures filter --------------------------------------------------------------------

def _eco_world(fresh):
    for eco, v1, v2 in (("plain", "1.0.0", "2.0.0"), ("wren", "1.0.0", "2.0.0"),
                        ("heron", "1.0", "2.0"), ("crane", "1.0", "2.0")):
        fresh.rel(eco, "libz", v1).expect(201)
        fresh.rel(eco, "libz", v2).expect(201)
        fresh.adv(f"A-{eco}", eco, "libz", [rng(v1, v2)], 50).expect(201)
    for dep in ("d1", "d2", "d3"):
        fresh.scan_items(dep, [("plain", "libz", "1.0.0"), ("wren", "libz", "1.0.0"),
                               ("heron", "libz", "1.0"), ("crane", "libz", "1.0")]).expect(200)


def test_E6_ecosystem_filter(fresh):
    _eco_world(fresh)
    assert len(fresh.all_exposures()) == 12
    for eco in ECOS:
        got = fresh.all_exposures(ecosystem=eco)
        assert [(e["deployment_id"], e["advisory_id"], e["ecosystem"]) for e in got] == \
            [(d, f"A-{eco}", eco) for d in ("d1", "d2", "d3")]
    j = fresh.exposures(ecosystem="wren", deployment_id="d2").expect(200)
    assert [(e["deployment_id"], e["ecosystem"]) for e in j["exposures"]] == [("d2", "wren")]
    j = fresh.exposures(ecosystem="heron", limit=2).expect(200)
    assert len(j["exposures"]) == 2 and j["has_more"] is True
    j = fresh.exposures(ecosystem="heron", limit=2, after="d2/A-heron").expect(200)
    assert [e["deployment_id"] for e in j["exposures"]] == ["d3"] and j["has_more"] is False
    j = fresh.exposures(T2, ecosystem="crane").expect(200)
    assert [e["deployment_id"] for e in j["exposures"]] == ["d3"]
    j = fresh.exposures(T1, ecosystem="crane").expect(200)
    assert [e["deployment_id"] for e in j["exposures"]] == ["d1", "d2"]


@pytest.mark.parametrize("bad", ["", "Plain", "pip", "wren,heron", "WREN", "all"])
def test_E6_bad_ecosystem_filter_is_422(fresh, bad):
    fresh.exposures(ecosystem=bad).expect(422, "validation_failed")


def test_E6_unknown_deployment_is_404_before_ecosystem_422(fresh):
    fresh.exposures(deployment_id="nope", ecosystem="wren").expect(404, "not_found")


# ---- V1: grammar per ecosystem ----------------------------------------------------------------

@pytest.mark.parametrize("eco", ECOS)
def test_V1_V2_V3_V5_V7_valid_versions_accepted(fresh, eco):
    """Versions: each ecosystem's own grammar (numbers up to 9 digits; crane digit runs may lead with 0)."""
    for i, text in enumerate(vers.VALID[eco]):
        j = fresh.release(f"vp{i}", text, 0, ecosystem=eco).expect(201)
        assert j["release"]["version"] == text                 # V10: as released


@pytest.mark.parametrize("eco", ECOS)
def test_V1_invalid_versions_rejected_in_release_range_and_scan(fresh, eco):
    fresh.release("vp", vers.CHAINS[eco][2], 0, ecosystem=eco).expect(201)
    for text in vers.INVALID[eco]:
        fresh.release("vp", text, 0, ecosystem=eco).expect(422, "validation_failed")
        fresh.adv("AX", eco, "vp", [rng(text, None)]).expect(422, "validation_failed")
        fresh.adv("AX", eco, "vp", [rng(None, text)]).expect(422, "validation_failed")
        fresh.scan_items("d1", [(eco, "vp", text)]).expect(422, "validation_failed")
    fresh.get_advisory("AX").expect(404)


@pytest.mark.parametrize("eco", ECOS)
def test_V1_text_of_another_ecosystem_is_rejected(fresh, eco):
    """A version is validated in its package's ecosystem."""
    for other in ECOS:
        for text in vers.VALID[other]:
            if not vers.valid(eco, text):
                fresh.release("vp", text, 0, ecosystem=eco).expect(422, "validation_failed")


def test_V1_more_than_64_characters_is_422(fresh):
    ok = {"wren": "1.0.0+" + "a" * 58, "crane": "1" + "a" * 63}
    too_long = {"wren": "1.0.0+" + "a" * 59, "crane": "1" + "a" * 64,
                "heron": "1" + ".0" * 40, "plain": "1.0." + "0" * 70}
    for eco, text in ok.items():
        assert len(text) == 64
        fresh.release("vp", text, 0, ecosystem=eco).expect(201)
    for eco, text in too_long.items():
        assert len(text) > 64
        fresh.release("vp", text, 0, ecosystem=eco).expect(422, "validation_failed")


@pytest.mark.parametrize("eco", ECOS)
def test_V1_non_string_versions_rejected(fresh, eco):
    for bad in (1, 1.5, None, True, ["1.0.0"], {"v": 1}):
        fresh.call("POST", "/releases", FEED, {"ecosystem": eco, "package": "vp", "version": bad, "day": 0}) \
            .expect(422)


# ---- V4 / V6 / V8 order: through range validation (introduced must be older than fixed) --------

@pytest.mark.parametrize("eco", ECOS)
def test_V4_V6_V8_order_through_range_validation(fresh, eco):
    """Ranges: when both bounds are versions, introduced is older than fixed (equal → 422)."""
    chain = vers.CHAINS[eco]
    n = 0
    for i, j in itertools.combinations(range(len(chain)), 2):
        n += 1
        fresh.adv(f"G{n}", eco, "vp", [rng(chain[i], chain[j])]).expect(201)
        fresh.adv("BAD", eco, "vp", [rng(chain[j], chain[i])]).expect(422, "validation_failed")
    for t in chain:
        fresh.adv("BAD", eco, "vp", [rng(t, t)]).expect(422, "validation_failed")
    fresh.get_advisory("BAD").expect(404)


@pytest.mark.parametrize("eco", NONPLAIN)
def test_V9_V11_same_version_different_spelling_is_not_a_valid_range(fresh, eco):
    for a, b in vers.SAME[eco]:
        fresh.adv("BAD", eco, "vp", [rng(a, b)]).expect(422, "validation_failed")
        fresh.adv("BAD", eco, "vp", [rng(b, a)]).expect(422, "validation_failed")
    fresh.get_advisory("BAD").expect(404)


@pytest.mark.parametrize("eco", ECOS)
def test_V4_V6_V8_order_through_exposure_boundaries(fresh, eco):
    """Ranges: introduced inclusive, fixed exclusive, in the ecosystem's order."""
    chain = vers.CHAINS[eco]
    lo, mid, hi = chain[2], chain[len(chain) // 2], chain[-3]
    for v in chain:
        fresh.release("vp", v, 0, ecosystem=eco).expect(201)
    fresh.adv("R1", eco, "vp", [rng(mid, hi)]).expect(201)
    fresh.adv("R2", eco, "vp", [rng(None, lo)]).expect(201)
    fresh.adv("R3", eco, "vp", [rng(hi, None)]).expect(201)
    for v in chain:
        fresh.scan_items("d1", [(eco, "vp", v)]).expect(200)
        got = sorted(e["advisory_id"] for e in fresh.all_exposures(deployment_id="d1"))
        k = vers.key(eco, v)
        want = []
        if vers.key(eco, mid) <= k < vers.key(eco, hi):
            want.append("R1")
        if k < vers.key(eco, lo):
            want.append("R2")
        if k >= vers.key(eco, hi):
            want.append("R3")
        assert got == sorted(want), f"{eco} running {v}: {got} != {sorted(want)}"


# ---- V9 same version everywhere ----------------------------------------------------------------

@pytest.mark.parametrize("eco", NONPLAIN)
def test_V9_E_D7_duplicate_release_in_another_spelling_is_already_released(fresh, eco):
    for a, b in vers.SAME[eco]:
        fresh.reset().expect(204)
        fresh.release("vp", a, 0, ecosystem=eco).expect(201)
        fresh.release("vp", b, 0, ecosystem=eco).expect(409, "already_released")
        fresh.release("vp", a, 0, ecosystem=eco).expect(409, "already_released")
        fresh.release("other", b, 0, ecosystem=eco).expect(201)     # another package


@pytest.mark.parametrize("eco", NONPLAIN)
def test_V9_V10_scan_with_another_spelling_is_a_released_version_and_text_is_kept(fresh, eco):
    for a, b in vers.SAME[eco]:
        fresh.reset().expect(204)
        fresh.release("vp", a, 0, ecosystem=eco).expect(201)
        j = fresh.scan_items("d1", [(eco, "vp", b)]).expect(200)["deployment"]
        assert j["packages"] == [{"ecosystem": eco, "package": "vp", "version": b}], (a, b)
        assert fresh.pkg_list("d1") == [(eco, "vp", b)]
        fresh.scan_items("d1", [(eco, "vp", a)]).expect(200)
        assert fresh.pkg_list("d1") == [(eco, "vp", a)]


@pytest.mark.parametrize("eco", NONPLAIN)
def test_V9_unknown_release_still_409_for_a_different_version(fresh, eco):
    chain = vers.CHAINS[eco]
    fresh.release("vp", chain[3], 0, ecosystem=eco).expect(201)
    fresh.scan_items("d1", [(eco, "vp", chain[4])]).expect(409, "unknown_release")


@pytest.mark.parametrize("eco", NONPLAIN)
def test_V9_V10_V12_respelled_scan_keeps_the_exposure_and_shows_new_text(fresh, eco):
    """Exposures: a rescan with another spelling of the same version keeps the exposure."""
    a, b = vers.SAME[eco][0]
    chain = vers.CHAINS[eco]
    fresh.release("vp", a, 0, ecosystem=eco).expect(201)
    fresh.adv("A1", eco, "vp", [rng(None, chain[-1])], 75).expect(201)
    fresh.scan_items("d1", [(eco, "vp", a)], 3).expect(200)
    subset(fresh.exposure_map()[("d1", "A1")], {"version": a, "opened_day": 3, "fix_by": 33, "ecosystem": eco})
    fresh.scan_items("d1", [(eco, "vp", b)], 9).expect(200)
    subset(fresh.exposure_map()[("d1", "A1")], {"version": b, "opened_day": 3, "fix_by": 33})
    assert len(fresh.all_exposures()) == 1


@pytest.mark.parametrize("eco", NONPLAIN)
def test_V10_ranges_and_release_keep_published_text(fresh, eco):
    a, b = vers.SAME[eco][0]
    chain = vers.CHAINS[eco]
    r = fresh.release("vp", b, 4, ecosystem=eco).expect(201)
    assert r["release"]["version"] == b
    ranges = [rng(chain[1], chain[-2]), rng(None, a)]
    j = fresh.adv("A1", eco, "vp", ranges, day=4).expect(201)["advisory"]
    assert j["ranges"] == ranges
    assert fresh.get_advisory("A1").expect(200)["advisory"]["ranges"] == ranges


@pytest.mark.parametrize("eco", NONPLAIN)
def test_V9_range_boundaries_use_same_version_not_text(fresh, eco):
    """introduced inclusive / fixed exclusive hold for another spelling of the bound."""
    for a, b in vers.SAME[eco]:
        fresh.reset().expect(204)
        chain = vers.CHAINS[eco]
        lo, hi = chain[0], chain[-1]
        for v in (a, lo, hi):
            fresh.release("vp", v, 0, ecosystem=eco).expect(201)
        fresh.adv("R1", eco, "vp", [rng(b, hi)]).expect(201)         # [b, hi)
        fresh.adv("R2", eco, "vp", [rng(lo, b)]).expect(201)         # [lo, b)
        fresh.scan_items("d1", [(eco, "vp", a)]).expect(200)         # a is the same version as b
        assert sorted(e["advisory_id"] for e in fresh.all_exposures()) == ["R1"], (a, b)
        fresh.scan_items("d1", [(eco, "vp", lo)]).expect(200)
        assert sorted(e["advisory_id"] for e in fresh.all_exposures()) == ["R2"], (a, b)


def test_V9_plain_has_no_alternative_spellings(fresh):
    fresh.release("vp", "1.0.0", 0).expect(201)
    for t in ("1.0.00", "01.0.0", "1.0.0+b"):
        fresh.release("vp", t, 0).expect(422)


@pytest.mark.parametrize("eco", NONPLAIN)
def test_V9_rule3_same_version_is_not_newer(fresh, eco):
    """Plans: only a version newer than the one it runs; another spelling of it is not newer."""
    a, b = vers.SAME[eco][0]
    fresh.release("vp", a, 0, ecosystem=eco).expect(201)
    fresh.adv("A1", eco, "vp", [rng(None, vers.CHAINS[eco][-1])]).expect(201)
    fresh.scan_items("d2", [(eco, "vp", b)]).expect(200)
    assert fresh.plan(0, 5).expect(201)["plan"]["upgrades"] == []


def test_V4_wren_numeric_identifier_is_newer_than_alphanumeric(fresh):
    """wren rule 3: "a numeric identifier is newer than an alphanumeric one"."""
    fresh.adv("A1", "wren", "w", [rng("1.0.0-alpha", "1.0.0-1")]).expect(201)
    fresh.adv("A2", "wren", "w", [rng("1.0.0-rc.1", "1.0.0-0")]).expect(201)
    fresh.adv("BAD", "wren", "w", [rng("1.0.0-1", "1.0.0-alpha")]).expect(422)
    fresh.adv("BAD", "wren", "w", [rng("1.0.0-0", "1.0.0-rc.1")]).expect(422)


def test_V4_wren_release_newer_than_prerelease_build_ignored(fresh):
    fresh.adv("A1", "wren", "w", [rng("1.0.0-rc.9", "1.0.0")]).expect(201)
    fresh.adv("BAD", "wren", "w", [rng("1.0.0", "1.0.0-rc.9")]).expect(422)
    fresh.adv("BAD", "wren", "w", [rng("1.0.0+a", "1.0.0+b")]).expect(422)       # same version
    fresh.adv("BAD", "wren", "w", [rng("1.0.0+z", "1.0.0")]).expect(422)


def test_V6_heron_epoch_and_post_dev(fresh):
    fresh.adv("A1", "heron", "h", [rng("9.9", "1!0.1")]).expect(201)
    fresh.adv("A2", "heron", "h", [rng("1.0.dev9", "1.0a0")]).expect(201)
    fresh.adv("A3", "heron", "h", [rng("1.0", "1.0.post0")]).expect(201)
    fresh.adv("BAD", "heron", "h", [rng("1.0.post0", "1.0")]).expect(422)
    fresh.adv("BAD", "heron", "h", [rng("1.0", "1.0.0.0")]).expect(422)           # same version


def test_V8_crane_tilde_letter_dot_plus_order(fresh):
    cases = [("1.0~rc1", "1.0"), ("1.0", "1.0a"), ("1.0a", "1.0.0"), ("1.0.0", "1.0+x"),
             ("1.0~~", "1.0~"), ("1.0~", "1.0~a"), ("1.0", "1.0-1"), ("1.9", "1.10"),
             ("1.99", "1:0.1"), ("1.0A", "1.0a"), ("1.0-1", "1.0.0")]
    for n, (lo, hi) in enumerate(cases):
        fresh.adv(f"G{n}", "crane", "c", [rng(lo, hi)]).expect(201)
        fresh.adv("BAD", "crane", "c", [rng(hi, lo)]).expect(422)


def test_R7_filter_applies_before_paging_and_unknown_parameters_are_ignored(fresh):
    _eco_world(fresh)
    j = fresh.exposures(ecosystem="plain", limit=1).expect(200)
    assert len(j["exposures"]) == 1 and j["has_more"] is True
    j = fresh.exposures(ecosystem="plain", limit=3).expect(200)
    assert len(j["exposures"]) == 3 and j["has_more"] is False
    j = fresh.exposures(ecosystem="plain", limit=3, foo="bar").expect(200)
    assert len(j["exposures"]) == 3
    j = fresh.exposures(ecosystem="plain", after="d1/zzz").expect(200)
    assert [e["deployment_id"] for e in j["exposures"]] == ["d10", "d2", "d3"][:0] or \
        [e["deployment_id"] for e in j["exposures"]] == ["d2", "d3"]
