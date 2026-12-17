"""Checks added after the reviewer's challenge to the ledger (lines 48-59, D9)."""
from __future__ import annotations

import pytest

from helpers import FEED, OPS, SCAN, T1, fleet, rng


def test_L50_plan_at_higher_day_is_accepted_and_raises_highest(seeded):
    """§3: a plan at day 7 when the highest accepted day is 3 is accepted and raises it to 7."""
    seeded.release("zz", "1.0.0", 3).expect(201)
    assert seeded.highest_day() == 3
    seeded.scan("d1", {"libz": "1.0.0"}, 3).expect(200)
    seeded.plan(7, 1).expect(201)
    assert seeded.highest_day() == 7
    seeded.release("zz", "1.0.1", 6).expect(409, "stale_time")


def test_L50_overdue_follows_the_raised_day(seeded):
    seeded.advisory("A9", "libz", [rng(None, None)], 95, 1, 0).expect(201)        # fix_by 7
    seeded.scan("d1", {"libz": "1.0.0"}, 0).expect(200)
    seeded.plan(7, 1).expect(201)
    s = seeded.summary().expect(200)
    assert s["day"] == 7 and s["overdue"] == 0
    seeded.plan(8, 1).expect(201)
    s = seeded.summary().expect(200)
    assert s["day"] == 8 and s["overdue"] == 1


def test_L48_state_errors_come_after_stale_time(seeded):
    seeded.release("zz", "1.0.0", 10).expect(201)
    seeded.tokens(5, team_id="nope", token="nt").expect(409, "stale_time")      # not 404
    seeded.tokens(5, team_id="t1", token=OPS).expect(409, "stale_time")         # not token_taken
    seeded.scan("d1", {"ghost": "1.0.0"}, 5).expect(409, "unknown_release")   # stage 4: late scans reach the state checks


def test_L48_missing_key_is_422_with_valid_or_invalid_body(seeded):
    seeded.call("POST", "/releases", FEED, {"package": "kk", "version": "1.0.0", "day": 0},
                key=None).expect(422, "validation_failed")
    seeded.call("POST", "/releases", FEED, {"bad": 1}, key=None).expect(422, "validation_failed")
    seeded.call("POST", "/deployments/nope/scans", SCAN, {"bad": 1}, key=None).expect(404, "not_found")
    seeded.call("POST", "/deployments/d1/scans", T1, {"bad": 1}, key=None).expect(403, "forbidden")


def test_L49_tokens_replay_returns_first_200_not_token_taken(seeded):
    body = {"day": 1, "team_id": "t2", "token": "t2-n"}
    a = seeded.call("POST", "/tokens", OPS, body, key="tk-1")
    a.expect(200)
    b = seeded.call("POST", "/tokens", OPS, body, key="tk-1")
    assert (b.status, b.json) == (200, a.json)
    seeded.call("POST", "/tokens", OPS, body, key="tk-2").expect(409, "token_taken")


def test_L49_replays_never_raise_the_highest_day(seeded):
    first = seeded.call("POST", "/releases", FEED, {"package": "kk", "version": "1.0.0", "day": 2}, key="r1")
    first.expect(201)
    seeded.release("zz", "1.0.0", 3).expect(201)
    for _ in range(3):
        seeded.call("POST", "/releases", FEED, {"package": "kk", "version": "1.0.0", "day": 2}, key="r1").expect(201)
    assert seeded.highest_day() == 3
    # a refusal that was recorded at a higher day does not raise it either
    seeded.call("POST", "/releases", FEED, {"package": "kk", "version": "1.0.0", "day": 99}, key="r9").expect(409)
    seeded.call("POST", "/releases", FEED, {"package": "kk", "version": "1.0.0", "day": 99}, key="r9").expect(409)
    assert seeded.highest_day() == 3


def test_L51_range_keys_both_required_and_equal_bounds(fresh):
    fresh.advisory("R1", "p", [{"introduced": "1.0.0"}]).expect(422)
    fresh.advisory("R1", "p", [{"fixed": "1.0.0"}]).expect(422)
    fresh.advisory("R1", "p", [{}]).expect(422)
    fresh.advisory("R1", "p", [rng("1.0.0", "1.0.0")]).expect(422)
    fresh.advisory("R1", "p", [rng(None, None)]).expect(201)
    fresh.advisory("R2", "p", []).expect(422)
    fresh.advisory("R3", "p", [rng(f"1.{i}.0", f"1.{i}.1") for i in range(11)]).expect(422)
    fresh.advisory("R4", "p", [rng(f"1.{i}.0", f"1.{i}.1") for i in range(10)]).expect(201)


def test_L53_reset_empty_lists_are_valid_and_regexes_apply(svc):
    """Ledger 53 (band decision): empty teams/deployments lists are valid."""
    svc.reset({"teams": [], "deployments": [], "feed_token": "f", "scanner_token": "s",
               "ops_token": "o"}).expect(204)
    svc.call("GET", "/summary", "o").expect(200)
    svc.reset(fleet(deployments=[])).expect(204)
    svc.reset(fleet(teams=[{"team_id": "bad id", "token": "x"}], deployments=[])).expect(422)
    svc.reset(fleet(teams=[{"team_id": "t" * 65, "token": "x"}], deployments=[])).expect(422)
    svc.reset(fleet(teams=[{"team_id": "t" * 64, "token": "x"}], deployments=[])).expect(204)
    svc.reset(fleet(deployments=[{"deployment_id": "d1\n", "team_id": "t1", "criticality": 1,
                                  "windows": [0]}])).expect(422)


def test_L53_reset_with_nested_unknown_field_and_bool_values(svc):
    d = {"deployment_id": "d1", "team_id": "t1", "criticality": 1, "windows": [0]}
    svc.reset(fleet(deployments=[{**d, "extra": 1}])).expect(422)
    svc.reset(fleet(deployments=[{**d, "criticality": True}])).expect(422)
    svc.reset(fleet(deployments=[{**d, "windows": [True]}])).expect(422)
    svc.reset(fleet(deployments=[d])).expect(204)


def test_D9_unknown_deployment_filter_before_limit_validation(seeded):
    seeded.exposures(deployment_id="nope", limit=0).expect(404, "not_found")
    seeded.exposures(T1, deployment_id="d3", limit=0).expect(404, "not_found")


@pytest.mark.parametrize("raw", [b'{"package": "p", "version": "1.0.0", "day": NaN}',
                                 b'{"package": "p", "version": "1.0.0", "day": Infinity}',
                                 b'{"package": "p", "version": "1.0.0", "day": -Infinity}',
                                 b'{"package": "p", "version": "1.0.0", "day": 1e400}',
                                 b'[]', b'"x"', b'3', b'null', b'true'])
def test_D9_non_object_and_non_finite_bodies_are_422(fresh, raw):
    fresh.call("POST", "/releases", FEED, content=raw).expect(422, "validation_failed")


def test_L54_export_within_one_second_after_some_state(svc):
    """§2: only reset/import get 10 s; export is held to 1 s."""
    svc.reset().expect(204)
    for i in range(200):
        svc.release(f"ep{i:03}", "1.0.0", 0).expect(201)
    r = svc.export()
    r.expect(200)
    assert r.elapsed < 1.0, f"export took {r.elapsed:.2f} s"


def test_L54_import_replaces_does_not_merge(svc):
    svc.reset().expect(204)
    svc.release("old", "1.0.0", 0).expect(201)
    doc = svc.export().expect(200)
    svc.release("newer", "1.0.0", 0).expect(201)
    svc.import_(doc).expect(204)
    svc.scan("d1", {"old": "1.0.0"}, 0).expect(200)
    svc.scan("d1", {"newer": "1.0.0"}, 0).expect(409, "unknown_release")


def test_L58_scan_atomic_on_error_and_30_packages_accepted(fresh):
    names = [f"sp{i:02}" for i in range(30)]
    for n in names:
        fresh.release(n, "1.0.0", 0).expect(201)
    fresh.scan("d1", {n: "1.0.0" for n in names}, 0).expect(200)
    assert len(fresh.packages("d1")) == 30
    fresh.scan("d1", {names[0]: "1.0.0", "ghost": "1.0.0"}, 2).expect(409, "unknown_release")
    assert len(fresh.packages("d1")) == 30        # the refused scan changed nothing


def test_L48_permission_before_path_404_for_every_role(seeded):
    """Ledger 48: feed POSTing a scan for an unknown deployment is 403; the scanner gets 404."""
    seeded.call("POST", "/deployments/nope/scans", FEED, {"day": 0, "packages": []}).expect(403, "forbidden")
    seeded.call("POST", "/deployments/nope/scans", SCAN, {"day": 0, "packages": []}).expect(404, "not_found")
    seeded.call("POST", "/deployments/nope/changes", SCAN, {"day": 0, "criticality": 1}).expect(403)
    seeded.call("POST", "/deployments/nope/changes", OPS, {"day": 0, "criticality": 1}).expect(404)
    seeded.call("POST", "/advisories/nope/exploited", OPS, {"day": 0}).expect(403)
