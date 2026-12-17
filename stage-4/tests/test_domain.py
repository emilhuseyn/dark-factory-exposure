"""Ledger 1-6, 11-15, 24-35, 39-40: releases, advisories, scans, changes, exposures, summary,
tokens, versions and days."""
from __future__ import annotations

import pytest

from helpers import (FEED, OPS, SCAN, T1, T2, exp, fix_by, rng, subset)


# ---- L13 / L14 versions -----------------------------------------------------------------

VALID_VERSIONS = ["0.0.0", "1.2.3", "10.20.30", "1.10.0", "123456789.123456789.123456789",
                  "0.0.1", "0.10.0", "999999999.0.0"]
INVALID_VERSIONS = ["1.2", "1", "1.2.3.4", "01.2.3", "1.02.3", "1.2.03", "00.0.0", "-1.2.3",
                    "1.-2.3", "1.2.-3", "1.2.3-beta", "1.2.3+build", "v1.2.3", " 1.2.3", "1.2.3 ",
                    "1.2.3\n", "\n1.2.3", "1..3", ".1.2", "1.2.", "", "1.2.x", "a.b.c",
                    "1234567890.0.0", "0.1234567890.0", "0.0.1234567890", "1_0.0.0", "1.2.3.",
                    "١.٢.٣", "1,2,3", "1.2.3e0", "0x1.2.3", "+1.2.3", "1.2.3 "]


@pytest.mark.parametrize("v", VALID_VERSIONS)
def test_L13_valid_version_accepted(fresh, v):
    """§3: MAJOR.MINOR.PATCH, ≤ 9 digits, no leading zero (0 itself allowed)."""
    fresh.release("vp", v, 0).expect(201)


@pytest.mark.parametrize("v", INVALID_VERSIONS)
def test_L13_invalid_version_rejected_everywhere(fresh, v):
    """§3: any other text where a version is expected is 422 validation_failed."""
    fresh.release("vp", v, 0).expect(422, "validation_failed")
    fresh.release("vp", "1.0.0", 0).expect(201)          # nothing was created by the refusals
    fresh.call("POST", "/deployments/d1/scans", SCAN,
               {"day": 0, "packages": [{"package": "vp", "version": v}]}).expect(422, "validation_failed")
    fresh.advisory("AX", "vp", [rng(v, None)], 1, 1, 0).expect(422, "validation_failed")
    fresh.advisory("AX", "vp", [rng(None, v)], 1, 1, 0).expect(422, "validation_failed")


def test_L13_non_string_versions_rejected(fresh):
    for v in (1, 1.5, True, None, ["1.0.0"], {"v": "1.0.0"}):
        fresh.call("POST", "/releases", FEED, {"package": "vp", "version": v, "day": 0}).expect(422)


def test_L14_numeric_order_in_ranges(fresh):
    """§3: versions compare as numbers per component: 1.10.0 is newer than 1.9.0."""
    for v in ("1.9.0", "1.10.0", "1.2.0", "9.0.0", "10.0.0", "2.0.0"):
        fresh.release("nv", v, 0).expect(201)
    fresh.scan("d1", {"nv": "1.10.0"}, 0).expect(200)
    fresh.scan("d2", {"nv": "1.9.0"}, 0).expect(200)
    fresh.scan("d3", {"nv": "10.0.0"}, 0).expect(200)
    fresh.scan("d10", {"nv": "9.0.0"}, 0).expect(200)
    # inside [1.9.0, 1.10.0): 1.9.0 only. (string order would put 1.10.0 below 1.9.0)
    fresh.advisory("N1", "nv", [rng("1.9.0", "1.10.0")], 50, 1, 0).expect(201)
    # inside [9.0.0, 10.0.0): 9.0.0 only (string order: "10.0.0" < "9.0.0")
    fresh.advisory("N2", "nv", [rng("9.0.0", "10.0.0")], 50, 1, 0).expect(201)
    # [1.2.0, null): everything from 1.2.0 up, incl. 1.10.0 and 10.0.0
    fresh.advisory("N3", "nv", [rng("1.2.0", None)], 50, 1, 0).expect(201)
    got = sorted((e["deployment_id"], e["advisory_id"]) for e in fresh.all_exposures())
    assert got == [("d1", "N3"), ("d10", "N2"), ("d10", "N3"), ("d2", "N1"), ("d2", "N3"),
                   ("d3", "N3")]


def test_L14_plan_targets_follow_numeric_order(fresh):
    """§10 + §3: a 1.10.0 is an upgrade from 1.9.0; 1.9.0 is no upgrade from 1.10.0."""
    for v in ("1.9.0", "1.10.0"):
        fresh.release("nv", v, 0).expect(201)
    fresh.scan("d2", {"nv": "1.9.0"}, 0).expect(200)
    fresh.scan("d10", {"nv": "1.10.0"}, 0).expect(200)
    fresh.advisory("N1", "nv", [rng(None, "1.10.0")], 50, 1, 0).expect(201)
    fresh.advisory("N2", "nv", [rng("1.10.0", None)], 50, 1, 0).expect(201)
    plan = fresh.plan(0, 10).expect(201)["plan"]
    ups = {(u["deployment_id"], u["package"]): u["version"] for u in plan["upgrades"]}
    assert ups.get(("d2", "nv")) == "1.10.0"        # d2 exposed to N1, only 1.10.0 is newer
    assert ("d10", "nv") not in ups                 # nothing newer than 1.10.0 exists


# ---- L15 ranges ----------------------------------------------------------------------------

def test_L15_range_boundaries_introduced_inclusive_fixed_exclusive(fresh):
    """§3: v inside iff (introduced null or v ≥ introduced) and (fixed null or v < fixed)."""
    for v in ("1.0.0", "1.4.9", "1.5.0", "1.9.9", "2.0.0"):
        fresh.release("rp", v, 0).expect(201)
    fresh.advisory("R1", "rp", [rng("1.5.0", "2.0.0")], 50, 1, 0).expect(201)
    for dep, v in (("d1", "1.4.9"), ("d2", "1.5.0"), ("d3", "1.9.9"), ("d10", "2.0.0")):
        fresh.scan(dep, {"rp": v}, 0).expect(200)
    assert sorted(e["deployment_id"] for e in fresh.all_exposures()) == ["d2", "d3"]


def test_L15_null_bounds_and_both_null(fresh):
    for v in ("0.0.0", "1.0.0", "5.0.0"):
        fresh.release("rp", v, 0).expect(201)
    fresh.advisory("R1", "rp", [rng(None, "1.0.0")], 50, 1, 0).expect(201)      # < 1.0.0
    fresh.advisory("R2", "rp", [rng("5.0.0", None)], 50, 1, 0).expect(201)      # ≥ 5.0.0
    fresh.advisory("R3", "rp", [rng(None, None)], 50, 1, 0).expect(201)         # everything
    fresh.scan("d1", {"rp": "0.0.0"}, 0).expect(200)
    fresh.scan("d2", {"rp": "1.0.0"}, 0).expect(200)
    fresh.scan("d3", {"rp": "5.0.0"}, 0).expect(200)
    got = sorted((e["deployment_id"], e["advisory_id"]) for e in fresh.all_exposures())
    assert got == [("d1", "R1"), ("d1", "R3"), ("d2", "R3"), ("d3", "R2"), ("d3", "R3")]


def test_L15_multiple_ranges_any_matches_and_one_exposure(fresh):
    """§1.2: inside one of the advisory's ranges; one exposure per deployment+advisory."""
    for v in ("1.0.0", "1.5.0", "2.0.0", "2.5.0", "3.0.0"):
        fresh.release("rp", v, 0).expect(201)
    fresh.advisory("R1", "rp", [rng("1.0.0", "1.5.0"), rng("2.0.0", "2.5.0"),
                                rng("1.0.0", "3.0.0")], 50, 1, 0).expect(201)
    fresh.scan("d1", {"rp": "1.5.0"}, 0).expect(200)          # only the third range holds
    fresh.scan("d2", {"rp": "3.0.0"}, 0).expect(200)          # none
    fresh.scan("d3", {"rp": "2.0.0"}, 0).expect(200)          # second and third
    got = [(e["deployment_id"], e["advisory_id"]) for e in fresh.all_exposures()]
    assert got == [("d1", "R1"), ("d3", "R1")]


def test_L15_range_validation_accepts_ordered_pair(fresh):
    fresh.advisory("R1", "rp", [rng("0.0.0", "0.0.1")], 1, 1, 0).expect(201)
    fresh.advisory("R2", "rp", [rng("9.0.0", "10.0.0")], 1, 1, 0).expect(201)   # numeric, not string


# ---- L25 releases -------------------------------------------------------------------------

def test_L25_release_response_and_duplicates(fresh):
    """§6: 201 {"release": {...}}; same package+version again → 409 already_released."""
    j = fresh.release("libz", "1.2.0", 4).expect(201)
    assert j == {"release": {"ecosystem": "plain", "package": "libz", "version": "1.2.0", "day": 4,
                                "requires": []}}
    fresh.release("libz", "1.2.0", 4).expect(409, "already_released")
    fresh.release("libz", "1.2.0", 9).expect(409, "already_released")          # day does not matter
    fresh.release("libz", "1.2.1", 9).expect(201)
    fresh.release("libzz", "1.2.0", 9).expect(201)
    fresh.release("libz", "1.02.0", 9).expect(422)


def test_L25_package_exists_once_it_has_a_release(fresh):
    """§6: a package exists once it has a release: scans may list it."""
    fresh.scan("d1", {"newpkg": "1.0.0"}, 0).expect(409, "unknown_release")
    fresh.release("newpkg", "1.0.0", 0).expect(201)
    fresh.scan("d1", {"newpkg": "1.0.0"}, 0).expect(200)
    fresh.scan("d1", {"newpkg": "1.0.1"}, 0).expect(409, "unknown_release")     # version not released


# ---- L26 / L29 advisories ------------------------------------------------------------------

def test_L26_advisory_response_record(fresh):
    """§7: 201 with the full record; published_day = day; exploited_day null."""
    ranges = [rng("1.0.0", "1.2.0"), rng(None, "0.5.0")]
    r = fresh.advisory("A1", "libz", ranges, 75, 120, 3).expect(201)
    assert r == {"advisory": {"advisory_id": "A1", "ecosystem": "plain", "package": "libz", "ranges": ranges,
                              "severity": 75, "likelihood": 120, "published_day": 3,
                              "exploited_day": None, "amended_day": None, "withdrawn_day": None}}
    g = fresh.get_advisory("A1").expect(200)
    assert g == r


def test_L26_advisory_package_need_not_be_released_and_duplicates(fresh):
    fresh.advisory("A1", "ghost", [rng(None, None)], 0, 0, 0).expect(201)
    fresh.advisory("A1", "ghost", [rng(None, None)], 0, 0, 0).expect(409, "already_exists")
    fresh.advisory("A1", "other", [rng("1.0.0", None)], 99, 9, 1).expect(409, "already_exists")
    fresh.advisory("A2", "ghost", [rng(None, None)], 100, 1000, 0).expect(201)
    assert fresh.get_advisory("A1").expect(200)["advisory"]["package"] == "ghost"


def test_L26_ten_ranges_accepted(fresh):
    ranges = [rng(f"1.{i}.0", f"1.{i}.5") for i in range(10)]
    r = fresh.advisory("A1", "libz", ranges, 1, 1, 0).expect(201)
    assert r["advisory"]["ranges"] == ranges


def test_L26_severity_likelihood_boundaries_accepted(fresh):
    fresh.advisory("A1", "x", [rng(None, None)], 0, 0, 0).expect(201)
    fresh.advisory("A2", "x", [rng(None, None)], 100, 1000, 0).expect(201)


def test_L29_get_advisory_ops_only_and_unknown(seeded):
    """§7: GET /advisories/{id} (ops) returns {"advisory": {...}}."""
    j = seeded.get_advisory("A1").expect(200)
    subset(j["advisory"], {"advisory_id": "A1", "package": "libz", "severity": 75, "likelihood": 120,
                           "published_day": 0, "exploited_day": None})
    seeded.get_advisory("A1", T1).expect(403, "forbidden")
    seeded.get_advisory("A1", FEED).expect(403)
    seeded.get_advisory("nope").expect(404, "not_found")


# ---- L28 exploited -------------------------------------------------------------------------

def test_L28_exploited_flow(seeded):
    """§7: {"day": 9} → 200 with exploited_day 9; again → 409 already_exploited."""
    j = seeded.exploit("A1", 9).expect(200)
    assert j["advisory"]["exploited_day"] == 9 and j["advisory"]["advisory_id"] == "A1"
    assert j["advisory"]["published_day"] == 0
    seeded.exploit("A1", 12).expect(409, "already_exploited")
    assert seeded.get_advisory("A1").expect(200)["advisory"]["exploited_day"] == 9
    seeded.exploit("nope", 12).expect(404, "not_found")
    seeded.call("POST", "/advisories/A1/exploited", OPS, {"day": 13}).expect(403)
    seeded.call("POST", "/advisories/A1/exploited", SCAN, {"day": 13}).expect(403)


# ---- L1 / L30 / L31 scans and deployment record ---------------------------------------------

def test_L31_deployment_record_before_first_scan(fresh):
    """§8: record shape; last_scan_day null before the first scan; packages empty."""
    d = fresh.deployment("d1").expect(200)
    assert d == {"deployment": {"deployment_id": "d1", "team_id": "t1", "criticality": 3,
                                "windows": [0, 3], "packages": [], "last_scan_day": None}}


def test_L30_scan_replaces_everything(seeded):
    """§8: the list replaces everything the deployment runs; empty list means nothing."""
    seeded.release("zlib2", "2.0.0", 0).expect(201)
    seeded.release("aaa", "1.0.0", 0).expect(201)
    r = seeded.scan("d1", [{"package": "zlib2", "version": "2.0.0"}, {"package": "libz", "version": "1.0.0"}],
                    4).expect(200)
    d = r["deployment"]
    assert d["packages"] == [{"ecosystem": "plain", "package": "libz", "version": "1.0.0"},
                             {"ecosystem": "plain", "package": "zlib2", "version": "2.0.0"}]       # package order
    assert d["last_scan_day"] == 4 and d["deployment_id"] == "d1" and d["team_id"] == "t1"
    r = seeded.scan("d1", {"aaa": "1.0.0"}, 5).expect(200)["deployment"]
    assert r["packages"] == [{"ecosystem": "plain", "package": "aaa", "version": "1.0.0"}] and r["last_scan_day"] == 5
    assert seeded.deployment("d1").expect(200)["deployment"] == r
    r = seeded.scan("d1", [], 6).expect(200)["deployment"]
    assert r["packages"] == [] and r["last_scan_day"] == 6


def test_L31_package_order_is_string_order(fresh):
    names = ["a1", "a-b", "a", "b", "0z", "a-a", "a10", "a2"]
    for n in names:
        fresh.release(n, "1.0.0", 0).expect(201)
    d = fresh.scan("d1", {n: "1.0.0" for n in names}, 0).expect(200)["deployment"]
    assert [p["package"] for p in d["packages"]] == sorted(names)
    assert [p["package"] for p in fresh.deployment("d1").expect(200)["deployment"]["packages"]] == sorted(names)


def test_L30_scan_unknown_release_changes_nothing(seeded):
    """§8: a package and version not released → 409 unknown_release; nothing changes."""
    seeded.scan("d1", {"libz": "1.0.0"}, 1).expect(200)
    seeded.scan("d1", {"libz": "1.1.0", "ghost": "1.0.0"}, 2).expect(409, "unknown_release")
    seeded.scan("d1", {"libz": "9.9.9"}, 2).expect(409, "unknown_release")
    d = seeded.deployment("d1").expect(200)["deployment"]
    assert d["packages"] == [{"ecosystem": "plain", "package": "libz", "version": "1.0.0"}] and d["last_scan_day"] == 1
    assert seeded.highest_day() == 1                      # refusals do not raise the day


def test_L30_scan_unknown_deployment_and_duplicate_package(seeded):
    seeded.scan("nope", {}, 0).expect(404, "not_found")
    seeded.call("POST", "/deployments/d1/scans", SCAN, {"day": 0, "packages": [
        {"package": "libz", "version": "1.0.0"}, {"package": "libz", "version": "1.1.0"}]}).expect(422)


def test_L1_plan_and_change_do_not_change_what_runs(seeded):
    """§1.1: what a deployment runs is its latest scan; nothing else changes it."""
    seeded.scan("d1", {"libz": "1.0.0"}, 0).expect(200)
    seeded.plan(0, 10).expect(201)
    assert seeded.packages("d1") == {"libz": "1.0.0"}
    seeded.change("d1", 1, criticality=1, windows=[1]).expect(200)
    seeded.tokens(1, role="feed", token="newfeed").expect(200)
    seeded.exploit("A1", 2, token="newfeed").expect(200)
    seeded.release("libz", "1.3.0", 2, token="newfeed").expect(201)
    seeded.advisory("A2", "libz", [rng(None, None)], 10, 1, 2, token="newfeed").expect(201)
    assert seeded.packages("d1") == {"libz": "1.0.0"}
    assert seeded.deployment("d1").expect(200)["deployment"]["last_scan_day"] == 0


def test_L1_latest_scan_wins_by_arrival_with_equal_day(seeded):
    seeded.scan("d1", {"libz": "1.0.0"}, 3).expect(200)
    seeded.scan("d1", {"libz": "1.1.0"}, 3).expect(200)
    assert seeded.packages("d1") == {"libz": "1.1.0"}
    seeded.scan("d1", {"libz": "1.0.0"}, 3).expect(200)
    assert seeded.packages("d1") == {"libz": "1.0.0"}


def test_L31_team_reads_own_deployment(seeded):
    seeded.scan("d1", {"libz": "1.0.0"}, 0).expect(200)
    assert seeded.deployment("d1", T1).expect(200) == seeded.deployment("d1", OPS).expect(200)


# ---- L11 days ------------------------------------------------------------------------------

def test_L11_stale_time_and_equal_day(fresh):
    """§3: a day lower than the highest accepted → 409 stale_time, changing nothing."""
    fresh.release("p", "1.0.0", 10).expect(201)
    fresh.release("p", "1.1.0", 10).expect(201)                   # equal day is fine
    fresh.release("p", "1.2.0", 9).expect(409, "stale_time")
    fresh.scan("d1", {"p": "1.2.0"}, 0).expect(409, "unknown_release")      # stage 4: 10 days late is a late scan
    fresh.release("p", "1.2.0", 11).expect(201)                   # the refused one was not applied
    assert fresh.highest_day() == 11


def test_L11_initial_highest_day_is_zero_and_day_zero_ok(fresh):
    assert fresh.summary().expect(200)["day"] == 0
    fresh.release("p", "1.0.0", 0).expect(201)


def test_L11_highest_day_rises_only_with_200_or_201(seeded):
    """§3: the highest accepted day rises only with a 200 or 201 response."""
    seeded.release("libz", "1.0.0", 50).expect(409, "already_released")
    assert seeded.highest_day() == 0
    seeded.release("zz", "bad", 51).expect(422)
    seeded.call("POST", "/deployments/nope/scans", SCAN, {"day": 52, "packages": []}).expect(404)
    seeded.scan("d1", {"ghost": "1.0.0"}, 53).expect(409, "unknown_release")
    seeded.release("zz", "1.0.0", 54, token="nope").expect(401)
    seeded.release("zz", "1.0.0", 55, token=SCAN).expect(403)
    seeded.advisory("A1", "libz", [rng(None, None)], 1, 1, 56).expect(409, "already_exists")
    seeded.exploit("nope", 57).expect(404)
    seeded.tokens(58, role="feed", token=FEED).expect(409, "token_taken")
    seeded.tokens(59, team_id="nope", token="zzz").expect(404)
    seeded.release("zz", "1.0.0", 3).expect(201)                  # still accepted: day 3 ≥ 0
    assert seeded.highest_day() == 3
    seeded.plan(3, 1).expect(201)
    seeded.plan(3, 1).expect(409, "already_planned")
    seeded.release("zz", "1.1.0", 70).expect(201)
    seeded.plan(70, 1).expect(201)
    seeded.plan(70, 5).expect(409, "already_planned")             # the day 70 was accepted before
    seeded.release("zz", "1.2.0", 69).expect(409, "stale_time")
    assert seeded.highest_day() == 70


def test_L11_every_changing_endpoint_takes_part(seeded):
    """§3: every request that changes state carries day and is held to the highest day."""
    seeded.release("zz", "1.0.0", 20).expect(201)
    seeded.advisory("AX", "zz", [rng(None, None)], 1, 1, 19).expect(409, "stale_time")
    seeded.exploit("A1", 19).expect(409, "stale_time")
    seeded.change("d1", 19, criticality=1).expect(409, "stale_time")
    seeded.tokens(19, role="feed", token="newfeed").expect(409, "stale_time")
    seeded.plan(19, 1).expect(409, "stale_time")
    seeded.scan("d1", {}, 4).expect(409, "stale_time")                 # 16 days behind: too late for a scan
    # nothing of the above happened
    seeded.get_advisory("AX").expect(404)
    assert seeded.get_advisory("A1").expect(200)["advisory"]["exploited_day"] is None
    assert seeded.deployment("d1").expect(200)["deployment"]["criticality"] == 3
    seeded.release("zz", "1.1.0", 20, token=FEED).expect(201)          # the old feed token still acts
    seeded.release("zz", "1.2.0", 20, token="newfeed").expect(401)
    seeded.plan(20, 1).expect(201)                                      # day 19 plan was not recorded


def test_L11_day_must_be_integer_non_negative(fresh):
    for bad in (-1, "1", 1.5, None, True, [1], {"d": 1}):
        fresh.call("POST", "/releases", FEED, {"package": "p", "version": "1.0.0", "day": bad}).expect(422)


def test_L11_huge_day_exact(fresh):
    big = 10 ** 12
    fresh.release("p", "1.0.0", big).expect(201)
    assert fresh.summary().expect(200)["day"] == big
    fresh.release("p", "1.1.0", big - 1).expect(409, "stale_time")


# ---- L24 tokens ----------------------------------------------------------------------------

def test_L24_team_token_rotation(fresh):
    """§5: the answer is {"token": {"team_id": ..., "day": ...}} and does not repeat the token."""
    r = fresh.tokens(12, team_id="t1", token="brand-new-token-1")
    assert r.status == 200
    assert r.json == {"token": {"team_id": "t1", "day": 12}}
    assert "brand-new-token-1" not in r.text
    fresh.call("GET", "/deployments/d1", T1).expect(401, "unauthenticated")         # old token gone
    fresh.call("GET", "/deployments/d1", "brand-new-token-1").expect(200)
    fresh.call("GET", "/deployments/d3", "brand-new-token-1").expect(404)           # still team t1
    fresh.call("GET", "/deployments/d3", T2).expect(200)                              # others untouched
    assert fresh.highest_day() == 12


@pytest.mark.parametrize("role", ["feed", "scanner"])
def test_L24_role_token_rotation(fresh, role):
    old = FEED if role == "feed" else SCAN
    r = fresh.tokens(0, role=role, token="role-new-token")
    assert r.status == 200
    j = r.json["token"]
    assert j["day"] == 0 and (j.get("role") == role) and "role-new-token" not in r.text
    if role == "feed":
        fresh.release("p", "1.0.0", 0, token=old).expect(401)
        fresh.release("p", "1.0.0", 0, token="role-new-token").expect(201)
        fresh.scan("d1", {}, 0).expect(200)                      # scanner untouched
    else:
        fresh.scan("d1", {}, 0, token=old).expect(401)
        fresh.scan("d1", {}, 0, token="role-new-token").expect(200)
        fresh.release("p", "1.0.0", 0).expect(201)               # feed untouched
    fresh.call("GET", "/summary", OPS).expect(200)


def test_L24_token_taken_by_any_caller_current_or_past(fresh):
    """§5: a token that any caller holds or has held is 409 token_taken."""
    for held in (T1, T2, FEED, SCAN, OPS):
        fresh.tokens(0, team_id="t1", token=held).expect(409, "token_taken")
        fresh.tokens(0, role="feed", token=held).expect(409, "token_taken")
    fresh.tokens(0, team_id="t1", token="gen-2").expect(200)
    fresh.tokens(0, team_id="t2", token=T1).expect(409, "token_taken")                # held in the past
    fresh.tokens(0, role="scanner", token=T1).expect(409, "token_taken")
    fresh.tokens(0, team_id="t1", token="gen-2").expect(409, "token_taken")           # its own current one
    fresh.tokens(0, team_id="t1", token="gen-3").expect(200)
    fresh.tokens(0, team_id="t2", token="gen-2").expect(409, "token_taken")           # held in the past
    # the refusals changed nothing
    fresh.call("GET", "/deployments/d1", "gen-3").expect(200)
    fresh.call("GET", "/deployments/d3", T2).expect(200)


def test_L24_unknown_team_404_and_ops_cannot_be_rotated(fresh):
    fresh.tokens(0, team_id="nope", token="zz-1").expect(404, "not_found")
    fresh.call("GET", "/summary", OPS).expect(200)
    fresh.tokens(0, team_id="nope", token="zz-1").expect(404)
    fresh.tokens(0, team_id="t1", token="zz-1").expect(200)      # the failed one did not burn zz-1


def test_L24_rotation_chain_keeps_only_latest(fresh):
    fresh.tokens(0, team_id="t1", token="g1").expect(200)
    fresh.tokens(1, team_id="t1", token="g2").expect(200)
    fresh.call("GET", "/deployments/d1", T1).expect(401)
    fresh.call("GET", "/deployments/d1", "g1").expect(401)
    fresh.call("GET", "/deployments/d1", "g2").expect(200)
    fresh.call("GET", "/exposures", "g2").expect(200)


# ---- L27 / L2 / L33 / L34 / L5 / L35 exposures -----------------------------------------------

def test_L2_L27_exposure_opens_on_publication_with_advisory_day(seeded):
    """§9: opens the day rule 2 starts to hold, through the advisory's publication."""
    seeded.scan("d1", {"libz": "1.0.0"}, 2).expect(200)
    seeded.scan("d2", {"libz": "1.2.0"}, 2).expect(200)        # outside the range
    seeded.advisory("A9", "libz", [rng("1.0.0", "1.1.0")], 95, 1, 5).expect(201)
    got = seeded.exposure_map()
    assert set(got) == {("d1", "A1"), ("d1", "A9")}
    subset(got[("d1", "A9")], exp("d1", "A9", "libz", "1.0.0", 5, 5 + 7))
    subset(got[("d1", "A1")], exp("d1", "A1", "libz", "1.0.0", 2, 2 + 30))


def test_L2_L33_exposure_opens_on_scan_day_when_advisory_was_first(seeded):
    seeded.scan("d1", {"libz": "1.0.0"}, 6).expect(200)
    got = seeded.exposure_map()
    subset(got[("d1", "A1")], exp("d1", "A1", "libz", "1.0.0", 6, 36))
    j = seeded.exposures().expect(200)
    assert j["has_more"] is False and len(j["exposures"]) == 1


def test_L2_no_exposure_for_package_not_run_or_other_package(seeded):
    seeded.release("other", "1.0.0", 0).expect(201)
    seeded.scan("d1", {"other": "1.0.0"}, 0).expect(200)
    assert seeded.all_exposures() == []
    seeded.scan("d1", {}, 0).expect(200)
    assert seeded.all_exposures() == []


def test_L33_lifecycle_close_reopen_follow_version(seeded):
    """§9: closes the day it stops holding; reopening is a new exposure; while open the
    version follows the running version and opened_day stays."""
    seeded.release("libz", "0.9.0", 0).expect(201)
    seeded.scan("d1", {"libz": "1.0.0"}, 3).expect(200)
    e = seeded.exposure_map()[("d1", "A1")]
    subset(e, exp("d1", "A1", "libz", "1.0.0", 3, 33))
    seeded.scan("d1", {"libz": "1.1.0"}, 5).expect(200)          # still inside: same exposure
    e = seeded.exposure_map()[("d1", "A1")]
    subset(e, exp("d1", "A1", "libz", "1.1.0", 3, 33))
    seeded.scan("d1", {"libz": "1.1.0"}, 6).expect(200)          # unchanged rescan
    subset(seeded.exposure_map()[("d1", "A1")], exp("d1", "A1", "libz", "1.1.0", 3, 33))
    seeded.scan("d1", {"libz": "1.2.0"}, 8).expect(200)          # fixed: closes
    assert seeded.exposure_map() == {}
    seeded.scan("d1", {"libz": "1.0.0"}, 20).expect(200)         # holds again: a new exposure
    subset(seeded.exposure_map()[("d1", "A1")], exp("d1", "A1", "libz", "1.0.0", 20, 50))
    seeded.scan("d1", {"libz": "0.9.0"}, 21).expect(200)         # below introduced: closes
    assert seeded.exposure_map() == {}
    seeded.scan("d1", {"libz": "1.0.0"}, 30).expect(200)
    subset(seeded.exposure_map()[("d1", "A1")], exp("d1", "A1", "libz", "1.0.0", 30, 60))
    seeded.scan("d1", [], 31).expect(200)                         # runs nothing: closes
    assert seeded.exposure_map() == {}


def test_L33_moving_between_ranges_keeps_the_exposure(fresh):
    for v in ("1.1.0", "1.9.0", "2.0.0", "2.2.0", "3.0.0"):
        fresh.release("rp", v, 0).expect(201)
    fresh.advisory("R1", "rp", [rng("1.0.0", "1.5.0"), rng("2.0.0", "2.5.0")], 80, 1, 0).expect(201)
    fresh.scan("d1", {"rp": "1.1.0"}, 4).expect(200)
    fresh.scan("d1", {"rp": "2.2.0"}, 9).expect(200)          # from one range into the other
    subset(fresh.exposure_map()[("d1", "R1")], exp("d1", "R1", "rp", "2.2.0", 4, 34))
    fresh.scan("d1", {"rp": "1.9.0"}, 10).expect(200)         # between the ranges: closes
    assert fresh.exposure_map() == {}


def test_L33_one_exposure_per_deployment_and_advisory_two_packages_apart(seeded):
    seeded.release("libq", "1.0.0", 0).expect(201)
    seeded.advisory("A2", "libq", [rng(None, None)], 10, 1, 0).expect(201)
    seeded.scan("d1", {"libz": "1.0.0", "libq": "1.0.0"}, 1).expect(200)
    seeded.scan("d2", {"libq": "1.0.0"}, 2).expect(200)
    got = [(e["deployment_id"], e["advisory_id"], e["package"]) for e in seeded.all_exposures()]
    assert got == [("d1", "A1", "libz"), ("d1", "A2", "libq"), ("d2", "A2", "libq")]
    seeded.scan("d1", {"libq": "1.0.0"}, 3).expect(200)        # A1 closes, A2 stays opened on day 1
    got = seeded.exposure_map()
    assert set(got) == {("d1", "A2"), ("d2", "A2")}
    assert got[("d1", "A2")]["opened_day"] == 1


@pytest.mark.parametrize("sev,days", [(0, 180), (1, 180), (39, 180), (40, 90), (41, 90), (69, 90),
                                      (70, 30), (71, 30), (89, 30), (90, 7), (91, 7), (100, 7)])
def test_L34_fix_by_bands(fresh, sev, days):
    """§9: fix_by = opened_day + 7 (≥90) / 30 (70–89) / 90 (40–69) / 180 (<40)."""
    fresh.release("bp", "1.0.0", 0).expect(201)
    fresh.scan("d1", {"bp": "1.0.0"}, 11).expect(200)
    fresh.advisory("B1", "bp", [rng(None, None)], sev, 1, 13).expect(201)
    e = fresh.exposure_map()[("d1", "B1")]
    assert e["opened_day"] == 13 and e["fix_by"] == 13 + days, e
    assert fix_by(13, sev) == 13 + days


def test_L5_fix_by_never_changes(seeded):
    """§1.5/§8: fix-by is set when the exposure opens and never changes."""
    seeded.scan("d1", {"libz": "1.0.0"}, 3).expect(200)
    before = seeded.exposure_map()[("d1", "A1")]
    assert before["fix_by"] == 33
    seeded.change("d1", 4, criticality=5, windows=[1, 2]).expect(200)
    seeded.exploit("A1", 5).expect(200)
    seeded.release("libz", "1.1.5", 6).expect(201)
    seeded.scan("d1", {"libz": "1.1.0"}, 7).expect(200)
    seeded.scan("d1", {"libz": "1.1.0"}, 40).expect(200)       # long after fix_by
    seeded.release("libz", "1.1.6", 100).expect(201)
    after = seeded.exposure_map()[("d1", "A1")]
    assert after["fix_by"] == 33 and after["opened_day"] == 3
    assert after["exploited"] is True and after["overdue"] is True


def test_L35_exploited_and_overdue_flags(seeded):
    """§9: exploited true once the advisory has an exploited_day; overdue iff highest day > fix_by."""
    seeded.advisory("A9", "libz", [rng(None, None)], 95, 1, 0).expect(201)        # fix_by 7
    seeded.scan("d1", {"libz": "1.0.0"}, 0).expect(200)
    got = seeded.exposure_map()
    assert got[("d1", "A9")]["fix_by"] == 7 and got[("d1", "A1")]["fix_by"] == 30
    assert not got[("d1", "A9")]["exploited"] and not got[("d1", "A9")]["overdue"]
    seeded.release("tick", "1.0.0", 7).expect(201)                                   # highest 7 == fix_by
    assert seeded.exposure_map()[("d1", "A9")]["overdue"] is False
    seeded.release("tick", "1.0.1", 8).expect(201)                                   # highest 8 > 7
    got = seeded.exposure_map()
    assert got[("d1", "A9")]["overdue"] is True and got[("d1", "A1")]["overdue"] is False
    seeded.exploit("A1", 9).expect(200)
    got = seeded.exposure_map()
    assert got[("d1", "A1")]["exploited"] is True and got[("d1", "A9")]["exploited"] is False
    seeded.release("tick", "1.0.2", 30).expect(201)
    assert seeded.exposure_map()[("d1", "A1")]["overdue"] is False                   # 30 == fix_by
    seeded.release("tick", "1.0.3", 31).expect(201)
    assert seeded.exposure_map()[("d1", "A1")]["overdue"] is True


def test_L35_exposure_opened_after_exploit_is_exploited(seeded):
    seeded.exploit("A1", 4).expect(200)
    seeded.scan("d1", {"libz": "1.0.0"}, 5).expect(200)
    e = seeded.exposure_map()[("d1", "A1")]
    assert e["exploited"] is True and e["opened_day"] == 5 and e["fix_by"] == 35


def test_L35_exposure_record_exact_fields(seeded):
    seeded.scan("d1", {"libz": "1.0.0"}, 4).expect(200)
    j = seeded.exposures().expect(200)
    assert j == {"exposures": [{"deployment_id": "d1", "advisory_id": "A1", "ecosystem": "plain", "package": "libz",
                                "version": "1.0.0", "opened_day": 4, "fix_by": 34,
                                "exploited": False, "overdue": False, "via": ["libz"],
                                "accepted_until": None}], "has_more": False}


# ---- L32 changes ---------------------------------------------------------------------------

def test_L32_change_record_and_partial(fresh):
    """§8: at least one of criticality and windows; the deployment has the new values from then on."""
    d = fresh.change("d1", 20, criticality=5, windows=[1, 4]).expect(200)["deployment"]
    assert d["criticality"] == 5 and sorted(d["windows"]) == [1, 4] and d["deployment_id"] == "d1"
    d = fresh.change("d1", 21, criticality=2).expect(200)["deployment"]
    assert d["criticality"] == 2 and sorted(d["windows"]) == [1, 4]
    d = fresh.change("d1", 22, windows=[6]).expect(200)["deployment"]
    assert d["criticality"] == 2 and d["windows"] == [6]
    rec = fresh.deployment("d1").expect(200)["deployment"]
    assert rec["criticality"] == 2 and rec["windows"] == [6]
    fresh.change("nope", 22, criticality=1).expect(404, "not_found")
    fresh.change("d1", 22, criticality=1, token=SCAN).expect(403)
    fresh.change("d1", 22, criticality=1, token=T1).expect(403)


def test_L32_L39_change_alters_weight_not_fix_by(seeded):
    """§8/§11: weights use the criticality of day d; an open exposure's fix-by does not move."""
    seeded.scan("d1", {"libz": "1.0.0"}, 0).expect(200)          # A1 severity 75, crit 3
    assert seeded.summary().expect(200)["risk"] == 3 * 75
    seeded.change("d1", 5, criticality=5).expect(200)
    assert seeded.summary().expect(200)["risk"] == 5 * 75
    seeded.change("d1", 6, windows=[2]).expect(200)
    assert seeded.exposure_map()[("d1", "A1")]["fix_by"] == 30
    assert seeded.summary().expect(200)["risk"] == 5 * 75


def test_L32_change_is_used_by_later_plans(seeded):
    """§8: the plans asked for after the change use the new windows."""
    seeded.scan("d1", {"libz": "1.0.0"}, 0).expect(200)
    seeded.change("d1", 1, windows=[1, 4]).expect(200)
    p = seeded.plan(7, 10).expect(201)["plan"]                   # 7 mod 7 = 0 not in [1,4]
    assert [u for u in p["upgrades"] if u["deployment_id"] == "d1"] == []
    p = seeded.plan(8, 10).expect(201)["plan"]                   # 8 mod 7 = 1
    assert [u["deployment_id"] for u in p["upgrades"] if u["deployment_id"] == "d1"] == ["d1"]


# ---- L39 / L40 / L6 summary ------------------------------------------------------------------

def test_L40_summary_empty_and_shape(fresh):
    s = fresh.summary().expect(200)
    assert s == {"day": 0, "open_exposures": 0, "overdue": 0, "exploited_open": 0, "risk": 0}
    for v in s.values():
        assert type(v) is int


def test_L39_L40_L6_weights_exact(fresh):
    """§11: weight = criticality × severity × (10 if exploited_day ≤ d) × (5 if d > fix_by)."""
    fresh.release("wp", "1.0.0", 0).expect(201)
    fresh.advisory("W1", "wp", [rng(None, None)], 80, 1, 0).expect(201)     # fix_by 30
    fresh.advisory("W2", "wp", [rng(None, None)], 45, 1, 0).expect(201)     # fix_by 90
    fresh.advisory("W3", "wp", [rng(None, None)], 100, 1, 0).expect(201)    # fix_by 7
    fresh.scan("d1", {"wp": "1.0.0"}, 0).expect(200)                         # crit 3
    fresh.scan("d3", {"wp": "1.0.0"}, 0).expect(200)                         # crit 5
    base = (3 + 5) * (80 + 45 + 100)
    s = fresh.summary().expect(200)
    assert s == {"day": 0, "open_exposures": 6, "overdue": 0, "exploited_open": 0, "risk": base}
    fresh.exploit("W1", 2).expect(200)
    s = fresh.summary().expect(200)
    assert s["risk"] == base + (3 + 5) * 80 * 9 and s["exploited_open"] == 2 and s["overdue"] == 0
    fresh.release("wp", "1.0.1", 7).expect(201)                              # day 7 == W3 fix_by
    s = fresh.summary().expect(200)
    assert s["overdue"] == 0 and s["day"] == 7
    fresh.release("wp", "1.0.2", 8).expect(201)                              # W3 now overdue
    s = fresh.summary().expect(200)
    exp_risk = (3 + 5) * (80 * 10 + 45 + 100 * 5)
    assert s == {"day": 8, "open_exposures": 6, "overdue": 2, "exploited_open": 2, "risk": exp_risk}
    fresh.release("wp", "1.0.3", 31).expect(201)                             # W1 overdue (fix_by 30)
    s = fresh.summary().expect(200)
    assert s["overdue"] == 4 and s["risk"] == (3 + 5) * (80 * 10 * 5 + 45 + 100 * 5)
    fresh.release("wp", "1.0.4", 91).expect(201)                             # W2 overdue (fix_by 90)
    s = fresh.summary().expect(200)
    assert s["overdue"] == 6 and s["risk"] == (3 + 5) * (80 * 10 * 5 + 45 * 5 + 100 * 5)
    for v in s.values():
        assert type(v) is int


def test_L39_summary_counts_only_open_exposures(seeded):
    seeded.scan("d1", {"libz": "1.0.0"}, 0).expect(200)
    seeded.scan("d2", {"libz": "1.0.0"}, 0).expect(200)
    assert seeded.summary().expect(200)["open_exposures"] == 2
    seeded.scan("d1", {"libz": "1.2.0"}, 1).expect(200)
    s = seeded.summary().expect(200)
    assert s["open_exposures"] == 1 and s["risk"] == 2 * 75 and s["day"] == 1


def test_L39_summary_ops_only(seeded):
    for t in (T1, FEED, SCAN):
        seeded.summary(t).expect(403)
    seeded.summary("nope").expect(401)


# ---- L12 windows ---------------------------------------------------------------------------

def test_L12_day_mod_7_windows(seeded):
    """§3: a day d is in a deployment's windows when d mod 7 is one of its windows."""
    seeded.scan("d1", {"libz": "1.0.0"}, 0).expect(200)       # windows [0, 3]
    seeded.scan("d3", {"libz": "1.0.0"}, 0).expect(200)       # windows [4]
    in_windows = {}
    for day in (3, 4, 7, 10, 11, 14, 17, 18, 21):
        p = seeded.plan(day, 10).expect(201)["plan"]
        ups = {u["deployment_id"] for u in p["upgrades"]}
        in_windows[day] = ups
        # plans change nothing a deployment runs, so both stay exposed with a closing upgrade
        # (libz 1.2.0) available: rule 4 forces an upgrade exactly for the windowed ones
        assert ("d1" in ups) == (day % 7 in (0, 3)), (day, ups)
        assert ("d3" in ups) == (day % 7 == 4), (day, ups)
    assert "d1" in in_windows[3] and "d3" not in in_windows[3]
    assert "d3" in in_windows[4] and "d1" not in in_windows[4]
    assert "d1" in in_windows[7] and "d1" in in_windows[10]
    assert "d3" in in_windows[11] and "d1" not in in_windows[11]
    assert in_windows[14] >= {"d1"} and "d3" not in in_windows[14]
