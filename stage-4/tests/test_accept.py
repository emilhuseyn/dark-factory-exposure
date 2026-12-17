"""Stage 4 ledger AC1-AC3, PL8, F-D3-F-D5: accepted risk."""
from __future__ import annotations

import pytest

from helpers import FEED, OPS, SCAN, T1, T2, fleet, rng

ALL = [0, 1, 2, 3, 4, 5, 6]


def base(fresh, severity=95):
    for v in ("1.0.0", "1.1.0", "1.2.0"):
        fresh.release("libz", v, 0).expect(201)
    fresh.advisory("A1", "libz", [rng("1.0.0", "1.2.0")], severity, 120, 0).expect(201)
    fresh.scan("d1", {"libz": "1.0.0"}, 1).expect(200)          # t1, criticality 3
    fresh.scan("d3", {"libz": "1.0.0"}, 1).expect(200)          # t2, criticality 5


# ---- AC1 ------------------------------------------------------------------------------------------------------

def test_AC1_acceptance_answer_and_permissions(fresh):
    base(fresh)
    j = fresh.accept("d1", "A1", 40, 5, token=T1).expect(201)
    assert j == {"acceptance": {"deployment_id": "d1", "advisory_id": "A1", "from": 5, "until": 40}}
    assert fresh.highest_day() == 5
    j = fresh.accept("d3", "A1", 12, 6, token=OPS).expect(201)
    assert j == {"acceptance": {"deployment_id": "d3", "advisory_id": "A1", "from": 6, "until": 12}}
    for tok in (FEED, SCAN):
        fresh.accept("d1", "A1", 40, 7, token=tok).expect(403, "forbidden")
    fresh.accept("d1", "A1", 40, 7, token="nope").expect(401)
    fresh.accept("d1", "A1", 40, 7, token=None).expect(401)


def test_AC1_foreign_and_unknown_deployments_are_404(fresh):
    base(fresh)
    fresh.accept("d3", "A1", 40, 5, token=T1).expect(404, "not_found")             # another team's: 404, not 403
    fresh.accept("d1", "A1", 40, 5, token=T2).expect(404, "not_found")
    fresh.accept("nope", "A1", 40, 5, token=T1).expect(404, "not_found")
    fresh.accept("nope", "A1", 40, 5, token=OPS).expect(404, "not_found")
    assert fresh.highest_day() == 1
    assert all(e["accepted_until"] is None for e in fresh.all_exposures())


def test_AC1_F_D3_an_advisory_the_deployment_has_no_open_exposure_to_is_409_not_exposed(fresh):
    base(fresh)
    fresh.accept("d2", "A1", 40, 5).expect(409, "not_exposed")                      # d2 runs nothing
    fresh.accept("d1", "NOPE", 40, 5).expect(409, "not_exposed")                    # unknown advisory
    fresh.advisory("A2", "libz", [rng("1.1.0", "1.2.0")], 50, 1, 5).expect(201)     # d1 runs 1.0.0: outside
    fresh.accept("d1", "A2", 40, 5).expect(409, "not_exposed")
    fresh.scan("d1", {"libz": "1.2.0"}, 6).expect(200)                              # the exposure to A1 closed
    fresh.accept("d1", "A1", 40, 7).expect(409, "not_exposed")
    assert all(e["accepted_until"] is None for e in fresh.all_exposures())


def test_AC1_a_withdrawn_advisory_is_not_exposed(fresh):
    base(fresh)
    fresh.withdraw("A1", 3).expect(200)
    fresh.accept("d1", "A1", 40, 4).expect(409, "not_exposed")


AC_BAD = [
    ("until-before-day", {"deployment_id": "d1", "advisory_id": "A1", "until": 4, "day": 5}),
    ("no-until", {"deployment_id": "d1", "advisory_id": "A1", "day": 5}),
    ("no-day", {"deployment_id": "d1", "advisory_id": "A1", "until": 9}),
    ("no-deployment", {"advisory_id": "A1", "until": 9, "day": 5}),
    ("no-advisory", {"deployment_id": "d1", "until": 9, "day": 5}),
    ("extra", {"deployment_id": "d1", "advisory_id": "A1", "until": 9, "day": 5, "x": 1}),
    ("until-neg", {"deployment_id": "d1", "advisory_id": "A1", "until": -1, "day": 0}),
    ("until-str", {"deployment_id": "d1", "advisory_id": "A1", "until": "9", "day": 5}),
    ("until-float", {"deployment_id": "d1", "advisory_id": "A1", "until": 9.5, "day": 5}),
    ("until-bool", {"deployment_id": "d1", "advisory_id": "A1", "until": True, "day": 0}),
    ("deployment-int", {"deployment_id": 1, "advisory_id": "A1", "until": 9, "day": 5}),
    ("advisory-int", {"deployment_id": "d1", "advisory_id": 1, "until": 9, "day": 5}),
    ("list", []),
]


@pytest.mark.parametrize("name,body", AC_BAD, ids=[n for n, _ in AC_BAD])
def test_AC1_invalid_acceptance_is_422(fresh, name, body):
    base(fresh)
    fresh.call("POST", "/acceptances", OPS, body).expect(422, "validation_failed")
    assert fresh.highest_day() == 1


def test_AC1_until_equal_to_day_is_valid_and_covers_just_that_day(fresh):
    base(fresh)
    fresh.accept("d1", "A1", 5, 5).expect(201)
    fresh.release("tick", "1.0.0", 9).expect(201)
    assert {e["deployment_id"]: e["accepted_until"] for e in fresh.exposures_at(5)} == {"d1": 5, "d3": None}
    assert {e["deployment_id"]: e["accepted_until"] for e in fresh.exposures_at(6)} == {"d1": None, "d3": None}


def test_AC1_check_order_stale_time_before_404_and_not_exposed_and_idempotency(fresh):
    base(fresh)
    fresh.release("tick", "1.0.0", 10).expect(201)
    fresh.accept("d1", "A1", 40, 5).expect(409, "stale_time")                       # not 404/409 not_exposed
    fresh.accept("nope", "NOPE", 40, 5).expect(409, "stale_time")
    fresh.accept("nope", "A1", 40, 10).expect(404, "not_found")
    fresh.call("POST", "/acceptances", OPS, {"deployment_id": "d1", "advisory_id": "A1", "until": 40, "day": 10},
               key=None).expect(422)
    body = {"deployment_id": "d1", "advisory_id": "A1", "until": 40, "day": 11}
    first = fresh.call("POST", "/acceptances", T1, body, key="ac1")
    first.expect(201)
    again = fresh.call("POST", "/acceptances", T1, body, key="ac1")
    assert (again.status, again.json) == (first.status, first.json)
    fresh.call("POST", "/acceptances", T1, {**body, "until": 41}, key="ac1").expect(409, "idempotency_key_reuse")
    # the key of a refusal also replays
    r1 = fresh.call("POST", "/acceptances", T1, {**body, "advisory_id": "ZZZ"}, key="ac2")
    r1.expect(409, "not_exposed")
    r2 = fresh.call("POST", "/acceptances", T1, {**body, "advisory_id": "ZZZ"}, key="ac2")
    assert (r2.status, r2.json) == (r1.status, r1.json)
    # a team's keys are its own: another team may use the same key independently
    fresh.call("POST", "/acceptances", T2, {**body, "deployment_id": "d3"}, key="ac1").expect(201)


# ---- AC2 / AC3 effects -------------------------------------------------------------------------------------------

def test_AC2_accepted_until_in_every_exposure_record_and_over_time(fresh):
    base(fresh)                                                       # severity 95: fix_by 8
    fresh.accept("d1", "A1", 20, 5).expect(201)
    fresh.release("tick", "1.0.0", 25).expect(201)
    assert all("accepted_until" in e for e in fresh.all_exposures())
    for day, want in ((1, None), (4, None), (5, 20), (12, 20), (20, 20), (21, None), (25, None)):
        got = {e["deployment_id"]: e["accepted_until"] for e in fresh.exposures_at(day)}
        assert got == {"d1": want, "d3": None}, (day, got)
    now = {e["deployment_id"]: e["accepted_until"] for e in fresh.all_exposures()}
    assert now == {"d1": None, "d3": None}                                     # day 25 is past `until`
    # the team reads the same
    assert {e["deployment_id"]: e["accepted_until"] for e in fresh.exposures_at(12, token=T1)} == {"d1": 20}


def test_AC3_accepted_exposures_are_not_overdue_and_weigh_nothing_but_still_count(fresh):
    base(fresh)                                                       # severity 95: opened day 1, fix_by 8
    fresh.accept("d1", "A1", 20, 5).expect(201)
    fresh.release("tick", "1.0.0", 25).expect(201)
    # day 9: d3 (criticality 5) is overdue: 5 * 95 * 5; d1 is accepted: not overdue, weight 0
    e = {x["deployment_id"]: x for x in fresh.exposures_at(9)}
    assert e["d1"]["overdue"] is False and e["d3"]["overdue"] is True
    s = fresh.summary_at(9).expect(200)
    assert s == {"day": 9, "open_exposures": 2, "overdue": 1, "exploited_open": 0, "risk": 5 * 95 * 5}
    # day 7: nobody is overdue; d1 weighs nothing
    assert fresh.summary_at(7).expect(200) == {"day": 7, "open_exposures": 2, "overdue": 0, "exploited_open": 0,
                                               "risk": 5 * 95}
    # day 21: the acceptance ran out: overdue again, full weight
    s = fresh.summary_at(21).expect(200)
    assert s["overdue"] == 2 and s["risk"] == (3 + 5) * 95 * 5
    e = {x["deployment_id"]: x for x in fresh.exposures_at(21)}
    assert e["d1"]["overdue"] is True


def test_AC3_accepted_exploited_exposures_are_still_counted_as_exploited_open_with_weight_zero(fresh):
    base(fresh, severity=60)
    fresh.exploit("A1", 2).expect(200)
    fresh.accept("d1", "A1", 20, 3).expect(201)
    s = fresh.summary_at(3).expect(200)
    assert s["open_exposures"] == 2 and s["exploited_open"] == 2 and s["risk"] == 5 * 60 * 10
    e = {x["deployment_id"]: x for x in fresh.exposures_at(3)}
    assert e["d1"]["exploited"] is True and e["d1"]["accepted_until"] == 20


def test_AC2_F_D4_reaccepting_takes_the_highest_covering_until(fresh):
    base(fresh)
    fresh.accept("d1", "A1", 20, 5).expect(201)
    fresh.accept("d1", "A1", 30, 6).expect(201)                                   # allowed while accepted
    fresh.accept("d1", "A1", 25, 7).expect(201)                                   # a lower until: the max stands
    fresh.release("tick", "1.0.0", 27).expect(201)
    assert {e["deployment_id"]: e["accepted_until"] for e in fresh.exposures_at(5)}["d1"] == 20
    assert {e["deployment_id"]: e["accepted_until"] for e in fresh.exposures_at(6)}["d1"] == 30
    assert {e["deployment_id"]: e["accepted_until"] for e in fresh.exposures_at(7)}["d1"] == 30
    assert {e["deployment_id"]: e["accepted_until"] for e in fresh.exposures_at(26)}["d1"] == 30
    assert {e["deployment_id"]: e["accepted_until"] for e in fresh.all_exposures()}["d1"] == 30


def test_F_D5_an_acceptance_covers_a_reopened_exposure_of_the_same_pair(fresh):
    base(fresh)
    fresh.accept("d1", "A1", 40, 5).expect(201)
    fresh.scan("d1", {"libz": "1.2.0"}, 10).expect(200)                           # closes
    assert [e["deployment_id"] for e in fresh.all_exposures()] == ["d3"]
    fresh.scan("d1", {"libz": "1.0.0"}, 12).expect(200)                           # a new exposure, opened day 12
    e = {x["deployment_id"]: x for x in fresh.all_exposures()}
    assert e["d1"]["opened_day"] == 12 and e["d1"]["accepted_until"] == 40 and e["d1"]["overdue"] is False


def test_AC2_acceptance_only_counts_from_its_day(fresh):
    base(fresh)
    fresh.release("tick", "1.0.0", 9).expect(201)
    fresh.accept("d1", "A1", 40, 10).expect(201)
    assert {e["deployment_id"]: e["accepted_until"] for e in fresh.exposures_at(9)} == {"d1": None, "d3": None}
    assert {e["deployment_id"]: e["accepted_until"] for e in fresh.exposures_at(10)}["d1"] == 40


def test_AC2_known_reads_show_acceptances_as_known_then(fresh):
    base(fresh)
    fresh.release("tick", "1.0.0", 9).expect(201)
    fresh.accept("d1", "A1", 40, 10).expect(201)                                   # accepted on day 10
    fresh.release("tick", "1.0.1", 12).expect(201)
    # as of day 10, known at the end of day 10 (the day-12 request came after the acceptance): accepted
    assert {e["deployment_id"]: e["accepted_until"] for e in fresh.exposures_at(10, 10)}["d1"] == 40
    # as of day 10, known at the end of day 9: the acceptance of day 10 was not known
    assert {e["deployment_id"]: e["accepted_until"] for e in fresh.exposures_at(9, 9)}["d1"] is None


# ---- PL8 rule 4 ---------------------------------------------------------------------------------------------------

def plan_world(fresh):
    deps = [{"deployment_id": f"x{i + 1}", "team_id": "t1", "criticality": 2, "windows": ALL} for i in range(2)]
    fresh.reset(fleet(deployments=deps)).expect(204)
    for v in ("1.0.0", "2.0.0"):
        fresh.release("libz", v, 0).expect(201)
    fresh.advisory("A1", "libz", [rng(None, "2.0.0")], 80, 120, 0).expect(201)
    for d in ("x1", "x2"):
        fresh.scan(d, {"libz": "1.0.0"}, 1).expect(200)


def test_PL8_rule_4_forces_the_upgrade_of_an_unaccepted_exposure_and_not_after_the_acceptance_ends(fresh):
    plan_world(fresh)
    fresh.accept("x1", "A1", 10, 2).expect(201)
    p = fresh.plan(3, 5).expect(201)["plan"]                      # x1 is accepted on day 3: only x2 is forced
    ups = {u["deployment_id"] for u in p["upgrades"]}
    assert "x2" in ups and len(p["upgrades"]) <= 2
    p = fresh.plan(10, 5).expect(201)["plan"]                     # still accepted on day 10 (until is inclusive)
    assert "x2" in {u["deployment_id"] for u in p["upgrades"]}
    p = fresh.plan(11, 5).expect(201)["plan"]                     # the acceptance has ended: both are forced
    assert {u["deployment_id"] for u in p["upgrades"]} == {"x1", "x2"}


def test_PL8_accepted_everywhere_leaves_nothing_to_force(fresh):
    plan_world(fresh)
    fresh.accept("x1", "A1", 10, 2).expect(201)
    fresh.accept("x2", "A1", 10, 2).expect(201)
    p = fresh.plan(3, 5).expect(201)["plan"]
    for u in p["upgrades"]:                                       # rule 3 still holds for whatever is planned
        assert u["version"] == "2.0.0" and u["deployment_id"] in ("x1", "x2")
    p = fresh.plan(11, 5).expect(201)["plan"]
    assert {u["deployment_id"] for u in p["upgrades"]} == {"x1", "x2"}
