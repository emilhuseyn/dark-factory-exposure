"""Stage 3 ledger A1-A6 (and X6): reading the past with `as_of`."""
from __future__ import annotations

import pytest

from helpers import FEED, OPS, SCAN, T1, T2, rng, subset


def req(package, introduced=None, fixed=None):
    return {"package": package, "range": {"introduced": introduced, "fixed": fixed}}


def exposures_at(s, day, **params):
    return s.all_exposures(as_of=day, **params)


def summary_at(s, day, token=OPS):
    return s.call("GET", "/summary", token, params={"as_of": day})


def deployment_at(s, dep, day, token=OPS):
    return s.call("GET", f"/deployments/{dep}", token, params={"as_of": day})


def history(s):
    """A timeline with known answers (plain libz, advisory A1 [1.0.0, 1.2.0) severity 75)."""
    s.reset().expect(204)
    for v in ("1.0.0", "1.1.0", "1.2.0"):
        s.release("libz", v, 0).expect(201)                              # day 0
    s.advisory("A1", "libz", [rng("1.0.0", "1.2.0")], 75, 120, 0).expect(201)
    s.scan("d1", {"libz": "1.0.0"}, 1).expect(200)                       # opens on day 1, fix_by 31
    s.change("d1", 3, criticality=5).expect(200)
    s.exploit("A1", 4).expect(200)
    s.change("d1", 5, windows=[2]).expect(200)
    s.scan("d1", {"libz": "1.1.0"}, 6).expect(200)                       # still inside the range
    s.scan("d1", {"libz": "1.2.0"}, 9).expect(200)                       # closes
    s.scan("d1", {"libz": "1.0.0"}, 12).expect(200)                      # reopens: a new exposure, fix_by 42
    s.scan("d1", {"libz": "1.2.0"}, 14).expect(200)                      # opened and closed within a day...
    s.scan("d1", {"libz": "1.0.0"}, 14).expect(200)                      # ...and open again at its end
    s.scan("d1", {"libz": "1.0.0"}, 16).expect(200)
    s.release("tick", "1.0.0", 45).expect(201)                           # highest accepted day 45


def test_A2_A3_exposures_as_of_each_day(fresh):
    history(fresh)
    assert exposures_at(fresh, 0) == []
    e = exposures_at(fresh, 1)
    assert len(e) == 1
    subset(e[0], {"deployment_id": "d1", "advisory_id": "A1", "ecosystem": "plain", "package": "libz",
                  "version": "1.0.0", "opened_day": 1, "fix_by": 31, "exploited": False, "overdue": False,
                  "via": ["libz"]})
    for day in (2, 3):
        assert [x["exploited"] for x in exposures_at(fresh, day)] == [False]      # exploited_day 4 is later
    for day in (4, 5):
        e = exposures_at(fresh, day)
        assert [(x["version"], x["exploited"], x["opened_day"]) for x in e] == [("1.0.0", True, 1)]
    for day in (6, 7, 8):
        assert [(x["version"], x["opened_day"]) for x in exposures_at(fresh, day)] == [("1.1.0", 1)]
    for day in (9, 10, 11):
        assert exposures_at(fresh, day) == []
    e = exposures_at(fresh, 12)
    assert [(x["version"], x["opened_day"], x["fix_by"], x["exploited"]) for x in e] == [("1.0.0", 12, 42, True)]
    assert [(x["opened_day"]) for x in exposures_at(fresh, 14)] == [14]              # the one open at the end of day 14
    assert [(x["opened_day"]) for x in exposures_at(fresh, 13)] == [12]
    assert [(x["opened_day"]) for x in exposures_at(fresh, 16)] == [14]


def test_A3_overdue_and_exploited_are_judged_at_as_of(fresh):
    history(fresh)
    e = exposures_at(fresh, 16)[0]
    assert e["fix_by"] == 44 and e["overdue"] is False                                # opened day 14, severity 75
    e = exposures_at(fresh, 44)[0]
    assert e["overdue"] is False                                                      # 44 > 44 is false
    e = exposures_at(fresh, 45)[0]
    assert e["overdue"] is True and e["exploited"] is True
    now = fresh.all_exposures()[0]
    assert now["overdue"] is True and now == exposures_at(fresh, 45)[0]


def test_A4_summary_as_of(fresh):
    history(fresh)
    assert summary_at(fresh, 0).expect(200) == {"day": 0, "open_exposures": 0, "overdue": 0, "exploited_open": 0, "risk": 0}
    assert summary_at(fresh, 1).expect(200) == {"day": 1, "open_exposures": 1, "overdue": 0, "exploited_open": 0, "risk": 3 * 75}
    assert summary_at(fresh, 2).expect(200)["risk"] == 3 * 75
    assert summary_at(fresh, 3).expect(200)["risk"] == 5 * 75                         # criticality 5 from day 3
    s4 = summary_at(fresh, 4).expect(200)
    assert s4 == {"day": 4, "open_exposures": 1, "overdue": 0, "exploited_open": 1, "risk": 5 * 75 * 10}
    assert summary_at(fresh, 9).expect(200) == {"day": 9, "open_exposures": 0, "overdue": 0, "exploited_open": 0, "risk": 0}
    s12 = summary_at(fresh, 12).expect(200)
    assert s12["open_exposures"] == 1 and s12["exploited_open"] == 1 and s12["risk"] == 5 * 75 * 10
    s44 = summary_at(fresh, 44).expect(200)
    assert s44["overdue"] == 0 and s44["risk"] == 5 * 75 * 10
    s45 = summary_at(fresh, 45).expect(200)
    assert s45 == {"day": 45, "open_exposures": 1, "overdue": 1, "exploited_open": 1, "risk": 5 * 75 * 10 * 5}
    assert fresh.summary().expect(200) == s45                                         # as_of = highest equals none


def test_A5_deployment_as_of(fresh):
    history(fresh)
    d = deployment_at(fresh, "d1", 0).expect(200)["deployment"]
    assert d == {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3], "packages": [],
                 "last_scan_day": None}
    d = deployment_at(fresh, "d1", 1).expect(200)["deployment"]
    assert d["packages"] == [{"ecosystem": "plain", "package": "libz", "version": "1.0.0"}] and d["last_scan_day"] == 1
    assert d["criticality"] == 3 and d["windows"] == [0, 3]
    d = deployment_at(fresh, "d1", 3).expect(200)["deployment"]
    assert d["criticality"] == 5 and d["windows"] == [0, 3]
    d = deployment_at(fresh, "d1", 5).expect(200)["deployment"]
    assert d["criticality"] == 5 and d["windows"] == [2] and d["last_scan_day"] == 1
    d = deployment_at(fresh, "d1", 7).expect(200)["deployment"]
    assert [p["version"] for p in d["packages"]] == ["1.1.0"] and d["last_scan_day"] == 6
    d = deployment_at(fresh, "d1", 10).expect(200)["deployment"]
    assert [p["version"] for p in d["packages"]] == ["1.2.0"] and d["last_scan_day"] == 9
    d = deployment_at(fresh, "d1", 14).expect(200)["deployment"]
    assert [p["version"] for p in d["packages"]] == ["1.0.0"] and d["last_scan_day"] == 14      # the last scan of the day
    d = deployment_at(fresh, "d1", 45).expect(200)["deployment"]
    assert d == fresh.deployment("d1").expect(200)["deployment"] and d["last_scan_day"] == 16
    other = deployment_at(fresh, "d2", 20).expect(200)["deployment"]
    assert other["packages"] == [] and other["last_scan_day"] is None
    assert deployment_at(fresh, "d1", 16, T1).expect(200) == deployment_at(fresh, "d1", 16).expect(200)


def test_A2_via_then_follows_the_running_versions_then(fresh):
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.release("api", "1.0.0", 0, requires=[req("libz")]).expect(201)
    fresh.advisory("A1", "libz", [rng(None, None)], 50, 10, 0).expect(201)
    fresh.scan("d1", {"libz": "1.0.0"}, 1).expect(200)
    fresh.scan("d1", {"libz": "1.0.0", "api": "1.0.0"}, 30).expect(200)
    fresh.scan("d1", {"libz": "1.0.0"}, 40).expect(200)
    fresh.release("tick", "1.0.0", 50).expect(201)
    assert [e["via"] for e in exposures_at(fresh, 29)] == [["libz"]]
    assert [e["via"] for e in exposures_at(fresh, 30)] == [["api"]]
    assert [e["via"] for e in exposures_at(fresh, 39)] == [["api"]]
    assert [e["via"] for e in exposures_at(fresh, 40)] == [["libz"]]
    assert [e["via"] for e in fresh.all_exposures()] == [["libz"]]


def test_A3_advisory_published_after_the_scan_opens_on_its_day_and_not_before(fresh):
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.scan("d1", {"libz": "1.0.0"}, 1).expect(200)
    fresh.advisory("A9", "libz", [rng(None, None)], 95, 10, 5).expect(201)
    fresh.release("tick", "1.0.0", 13).expect(201)
    for day in (1, 4):
        assert exposures_at(fresh, day) == []
        assert summary_at(fresh, day).expect(200)["open_exposures"] == 0
    e = exposures_at(fresh, 5)
    assert [(x["opened_day"], x["fix_by"]) for x in e] == [(5, 12)]
    assert [x["overdue"] for x in exposures_at(fresh, 12)] == [False]
    assert summary_at(fresh, 5).expect(200)["open_exposures"] == 1


def test_A3_other_parameters_apply_with_as_of(fresh):
    for eco, v1, v2 in (("plain", "1.0.0", "2.0.0"), ("wren", "1.0.0", "2.0.0"), ("heron", "1.0", "2.0")):
        fresh.rel(eco, "libz", v1).expect(201)
        fresh.rel(eco, "libz", v2).expect(201)
        fresh.adv(f"A-{eco}", eco, "libz", [rng(v1, v2)], 50, 1, 0).expect(201)
    for d in ("d1", "d2", "d3"):
        fresh.scan_items(d, [("plain", "libz", "1.0.0"), ("wren", "libz", "1.0.0"), ("heron", "libz", "1.0")], 2).expect(200)
    fresh.scan_items("d2", [], 4).expect(200)
    fresh.release("tick", "1.0.0", 6).expect(201)
    assert len(exposures_at(fresh, 3)) == 9
    assert len(exposures_at(fresh, 4)) == 6
    assert [e["deployment_id"] for e in exposures_at(fresh, 3, deployment_id="d2")] == ["d2", "d2", "d2"]
    assert exposures_at(fresh, 4, deployment_id="d2") == []
    assert [e["ecosystem"] for e in exposures_at(fresh, 3, ecosystem="wren")] == ["wren"] * 3
    j = fresh.exposures(as_of=3, limit=4).expect(200)
    assert len(j["exposures"]) == 4 and j["has_more"] is True
    last = j["exposures"][-1]
    j2 = fresh.exposures(as_of=3, limit=100, after=f"{last['deployment_id']}/{last['advisory_id']}").expect(200)
    assert len(j2["exposures"]) == 5 and j2["has_more"] is False
    assert [e["deployment_id"] for e in fresh.all_exposures(T1, as_of=3)] == ["d1"] * 3 + ["d2"] * 3
    assert [e["deployment_id"] for e in fresh.all_exposures(T2, as_of=3)] == ["d3"] * 3
    fresh.exposures(T1, as_of=3, deployment_id="d3").expect(404, "not_found")
    fresh.exposures(as_of=3, deployment_id="nope").expect(404, "not_found")


def test_A2_nothing_later_is_visible_in_the_past(fresh):
    """A request with a later day never changes an earlier read: re-reading after more history gives the same."""
    history(fresh)
    before = {d: (exposures_at(fresh, d), summary_at(fresh, d).json, deployment_at(fresh, "d1", d).json) for d in range(0, 46, 3)}
    fresh.scan("d1", {"libz": "1.2.0"}, 50).expect(200)
    fresh.advisory("A2", "libz", [rng(None, None)], 50, 1, 50).expect(201)
    fresh.change("d2", 60, criticality=1).expect(200)
    for d, snap in before.items():
        assert (exposures_at(fresh, d), summary_at(fresh, d).json, deployment_at(fresh, "d1", d).json) == snap, d
    assert deployment_at(fresh, "d2", 59).expect(200)["deployment"]["criticality"] == 2
    assert deployment_at(fresh, "d2", 60).expect(200)["deployment"]["criticality"] == 1


# ---- A1 validation -----------------------------------------------------------------------------------

BAD_AS_OF = ["-1", "abc", "", "1.5", "1.0", "1e1", "+1", "+3", " 3", "3 ", "0x3", "null", "true", "99999", "٣"]


@pytest.mark.parametrize("value", BAD_AS_OF)
def test_A1_bad_as_of_is_422_on_all_three_reads(fresh, value):
    history(fresh)
    fresh.call("GET", "/exposures", OPS, params={"as_of": value}).expect(422, "validation_failed")
    fresh.call("GET", "/summary", OPS, params={"as_of": value}).expect(422, "validation_failed")
    fresh.call("GET", "/deployments/d1", OPS, params={"as_of": value}).expect(422, "validation_failed")


def test_A1_boundaries(fresh):
    history(fresh)
    top = fresh.highest_day()
    assert top == 45
    for path in ("/exposures", "/summary", "/deployments/d1"):
        assert fresh.call("GET", path, OPS, params={"as_of": 0}).status == 200
        assert fresh.call("GET", path, OPS, params={"as_of": top}).status == 200
        fresh.call("GET", path, OPS, params={"as_of": top + 1}).expect(422, "validation_failed")      # C-D5
    fresh.release("tick2", "1.0.0", 46).expect(201)
    assert fresh.call("GET", "/summary", OPS, params={"as_of": 46}).status == 200


def test_C_D5_as_of_equal_to_the_highest_day_equals_no_as_of(fresh):
    history(fresh)
    top = fresh.highest_day()
    assert fresh.all_exposures(as_of=top) == fresh.all_exposures()
    assert fresh.summary().json == summary_at(fresh, top).json
    assert fresh.deployment("d1").json == deployment_at(fresh, "d1", top).json
    assert fresh.deployment("d3").json == deployment_at(fresh, "d3", top).json


def test_A1_C_D6_validation_order(fresh):
    history(fresh)
    # exposures: deployment_id 404, ecosystem, limit, after, then as_of
    fresh.call("GET", "/exposures", OPS, params={"deployment_id": "nope", "as_of": "bad"}).expect(404, "not_found")
    fresh.call("GET", "/exposures", T2, params={"deployment_id": "d1", "as_of": "bad"}).expect(404, "not_found")
    fresh.call("GET", "/exposures", OPS, params={"ecosystem": "pip", "as_of": "bad"}).expect(422)
    fresh.call("GET", "/exposures", OPS, params={"limit": 0, "as_of": 3}).expect(422)
    fresh.call("GET", "/exposures", OPS, params={"limit": 5, "after": "x", "as_of": 3}).expect(422)
    fresh.call("GET", "/exposures", OPS, params={"limit": 5, "after": "d1/A1", "as_of": "bad"}).expect(422)
    # deployments: the path 404 before as_of; permission and token first
    fresh.call("GET", "/deployments/nope", OPS, params={"as_of": "bad"}).expect(404, "not_found")
    fresh.call("GET", "/deployments/d3", T1, params={"as_of": "bad"}).expect(404, "not_found")
    fresh.call("GET", "/deployments/d1", None, params={"as_of": "bad"}).expect(401)
    fresh.call("GET", "/summary", FEED, params={"as_of": "bad"}).expect(403)
    fresh.call("GET", "/summary", T1, params={"as_of": "bad"}).expect(403)
    fresh.call("GET", "/summary", None, params={"as_of": "bad"}).expect(401)
    fresh.call("GET", "/deployments/d1", SCAN, params={"as_of": 3}).expect(403)


def test_A1_unknown_parameters_still_ignored_with_as_of(fresh):
    history(fresh)
    assert fresh.all_exposures(as_of=4) == fresh.all_exposures(as_of=4, foo="bar")


def test_A5_team_reads_its_own_past_and_foreign_is_404(fresh):
    history(fresh)
    assert deployment_at(fresh, "d1", 5, T1).expect(200)["deployment"]["windows"] == [2]
    deployment_at(fresh, "d1", 5, T2).expect(404, "not_found")
    summary_at(fresh, 5, T1).expect(403)


# ---- A6 durable / export -------------------------------------------------------------------------------

def battery(s, days):
    out = {}
    for d in days:
        out[("ex", d)] = exposures_at(s, d)
        out[("sum", d)] = summary_at(s, d).json
        for dep in ("d1", "d2", "d3", "d10"):
            out[("dep", dep, d)] = deployment_at(s, dep, d).json
    return out


def test_A6_X6_export_import_keeps_every_past_read(svc):
    history(svc)
    days = list(range(0, 46, 1))
    before = battery(svc, days)
    doc = svc.export().expect(200)
    svc.reset().expect(204)
    assert exposures_at(svc, 0) == [] and svc.call("GET", "/summary", OPS, params={"as_of": 5}).status == 422
    svc.import_(doc).expect(204)
    assert battery(svc, days) == before
    assert svc.highest_day() == 45
    svc.import_(svc.export().expect(200)).expect(204)                 # an import of an import
    assert battery(svc, days) == before


def test_A6_the_past_stays_after_more_history_and_a_second_transfer(svc):
    history(svc)
    doc = svc.export().expect(200)
    svc.reset().expect(204)
    svc.import_(doc).expect(204)
    svc.scan("d1", {"libz": "1.2.0"}, 50).expect(200)
    assert [e["opened_day"] for e in exposures_at(svc, 49)] == [14]
    assert exposures_at(svc, 50) == []
    doc2 = svc.export().expect(200)
    svc.reset().expect(204)
    svc.import_(doc2).expect(204)
    assert [e["opened_day"] for e in exposures_at(svc, 49)] == [14] and exposures_at(svc, 50) == []
    assert deployment_at(svc, "d1", 49).expect(200)["deployment"]["last_scan_day"] == 16
    assert deployment_at(svc, "d1", 50).expect(200)["deployment"]["last_scan_day"] == 50


def test_A6_past_reads_do_not_change_state_or_the_day(svc):
    history(svc)
    before = (svc.export().expect(200), svc.highest_day())
    for d in range(0, 46, 5):
        battery(svc, [d])
    assert (svc.export().expect(200), svc.highest_day()) == before


def test_S3_6_an_exposure_opened_and_closed_on_the_same_day_is_not_listed(fresh):
    for v in ("1.0.0", "1.2.0"):
        fresh.release("libz", v, 0).expect(201)
    fresh.advisory("A1", "libz", [rng("1.0.0", "1.2.0")], 75, 120, 0).expect(201)
    fresh.scan("d1", {"libz": "1.0.0"}, 3).expect(200)                  # opens on day 3 ...
    fresh.scan("d1", {"libz": "1.2.0"}, 3).expect(200)                  # ... and closes the same day
    fresh.release("tick", "1.0.0", 6).expect(201)
    assert exposures_at(fresh, 3) == []
    assert summary_at(fresh, 3).expect(200)["open_exposures"] == 0
    assert deployment_at(fresh, "d1", 3).expect(200)["deployment"]["packages"][0]["version"] == "1.2.0"


def test_S3_6_a_flag_sent_on_the_day_counts_and_refused_requests_leave_no_trace(fresh):
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.advisory("A1", "libz", [rng(None, None)], 50, 120, 0).expect(201)
    fresh.scan("d1", {"libz": "1.0.0"}, 1).expect(200)
    fresh.exploit("A1", 5).expect(200)
    fresh.exploit("A1", 7).expect(409)                                   # refused: no trace
    fresh.scan("d1", {"ghost": "1.0.0"}, 8).expect(409)                  # refused: no trace
    fresh.release("tick", "1.0.0", 9).expect(201)
    assert [e["exploited"] for e in exposures_at(fresh, 4)] == [False]
    assert [e["exploited"] for e in exposures_at(fresh, 5)] == [True]
    assert deployment_at(fresh, "d1", 8).expect(200)["deployment"]["last_scan_day"] == 1


def test_S3_5_a_team_may_read_the_past_of_exposures_and_own_deployments_not_the_summary(fresh):
    history(fresh)
    assert len(fresh.all_exposures(T1, as_of=12)) == 1
    assert fresh.all_exposures(T2, as_of=12) == []
    assert deployment_at(fresh, "d1", 12, T1).status == 200
    deployment_at(fresh, "d1", 12, T2).expect(404, "not_found")
    summary_at(fresh, 12, T1).expect(403, "forbidden")
    summary_at(fresh, "bad", T1).expect(403, "forbidden")                 # 403 first
