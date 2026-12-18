"""Stage 4 ledger O1-O6, LS1-LS3, K1-K2: moments, late scans rewriting the past, reading what was known."""
from __future__ import annotations

import pytest

from helpers import FEED, OPS, SCAN, T1, T2, rng


def base(fresh):
    for v in ("1.0.0", "1.1.0", "1.2.0"):
        fresh.release("libz", v, 0).expect(201)
    fresh.advisory("A1", "libz", [rng("1.0.0", "1.2.0")], 75, 120, 0).expect(201)


def at(s, day, dep=None):
    """{deployment: exposure} as of `day`."""
    params = {"deployment_id": dep} if dep else {}
    return {e["deployment_id"]: e for e in s.exposures_at(day, **params)}


# ---- LS1 how late a scan may be ------------------------------------------------------------------------

def test_LS1_a_scan_may_be_up_to_14_days_late_older_is_stale_time(fresh):
    base(fresh)
    fresh.release("tick", "1.0.0", 20).expect(201)
    fresh.scan("d1", {"libz": "1.0.0"}, 5).expect(409, "stale_time")          # 15 days late
    fresh.scan("d1", {"libz": "1.0.0"}, 6).expect(200)                         # 14 days late
    fresh.scan("d2", {"libz": "1.0.0"}, 19).expect(200)
    fresh.scan("d3", {"libz": "1.0.0"}, 20).expect(200)
    assert fresh.packages("d1") == {"libz": "1.0.0"}
    fresh.scan("d1", {}, 0).expect(409, "stale_time")
    assert fresh.packages("d1") == {"libz": "1.0.0"}                           # the refusal changed nothing


def test_LS1_every_other_request_keeps_the_stale_rule_and_a_late_scan_does_not_raise_the_day(fresh):
    base(fresh)
    fresh.release("tick", "1.0.0", 20).expect(201)
    fresh.scan("d1", {"libz": "1.0.0"}, 10).expect(200)
    assert fresh.highest_day() == 20
    fresh.release("zz", "1.0.0", 19).expect(409, "stale_time")                 # not a scan: no grace
    fresh.advisory("A2", "libz", [rng(None, None)], 1, 1, 19).expect(409, "stale_time")
    fresh.change("d1", 19, criticality=1).expect(409, "stale_time")
    fresh.exploit("A1", 19).expect(409, "stale_time")
    fresh.plan(19, 1).expect(409, "stale_time")
    fresh.amend("A1", 19, severity=1).expect(409, "stale_time")
    fresh.yank("libz", "1.0.0", 19).expect(409, "stale_time")
    fresh.freeze("d1", 19, 20, 19).expect(409, "stale_time")
    assert fresh.highest_day() == 20 and fresh.summary().expect(200)["day"] == 20


def test_LS1_check_order_late_scan_validation_and_state(fresh):
    base(fresh)
    fresh.release("tick", "1.0.0", 20).expect(201)
    fresh.scan("d1", {"nope": "1.0.0"}, 10).expect(409, "unknown_release")      # a late scan reaches the state check
    fresh.scan("d1", {"nope": "1.0.0"}, 4).expect(409, "stale_time")            # too late: before the state check
    fresh.call("POST", "/deployments/d1/scans", SCAN, {"day": 4, "packages": "x"}).expect(422)   # body before stale
    fresh.scan("nope", {}, 4).expect(404, "not_found")                                         # path before stale
    first = fresh.call("POST", "/deployments/d1/scans", SCAN, {"day": 10, "packages": []}, key="late-1")
    first.expect(200)
    fresh.release("tick", "2.0.0", 30).expect(201)
    again = fresh.call("POST", "/deployments/d1/scans", SCAN, {"day": 10, "packages": []}, key="late-1")
    assert (again.status, again.json) == (first.status, first.json)           # a repeat is recognised before stale_time


def test_LS1_a_late_scan_with_an_unreleased_version_changes_nothing(fresh):
    base(fresh)
    fresh.release("tick", "1.0.0", 20).expect(201)
    fresh.scan("d1", {"libz": "1.0.0"}, 15).expect(200)
    fresh.scan("d1", {"libz": "9.9.9"}, 12).expect(409, "unknown_release")
    assert fresh.exposures_at(14) == []
    assert [e["version"] for e in fresh.exposures_at(16)] == ["1.0.0"]


# ---- LS2 / O2 what runs at a moment ------------------------------------------------------------------------

def test_LS2_a_late_scan_changes_what_runs_only_until_the_next_scan(fresh):
    base(fresh)
    fresh.scan("d1", {"libz": "1.0.0"}, 10).expect(200)
    fresh.scan("d1", {"libz": "1.2.0"}, 14).expect(200)
    fresh.scan("d1", {"libz": "1.1.0"}, 12).expect(200)                       # late by 2, between the two
    d = fresh.deployment("d1").expect(200)["deployment"]
    assert d["packages"] == [{"ecosystem": "plain", "package": "libz", "version": "1.2.0"}]    # the latest by moment
    assert d["last_scan_day"] == 14
    for day, version, last in ((9, None, None), (10, "1.0.0", 10), (11, "1.0.0", 10), (12, "1.1.0", 12),
                               (13, "1.1.0", 12), (14, "1.2.0", 14)):
        dep = fresh.call("GET", "/deployments/d1", OPS, params={"as_of": day}).expect(200)["deployment"]
        got = [p["version"] for p in dep["packages"]]
        assert got == ([version] if version else []), (day, got)
        assert dep["last_scan_day"] == last, (day, dep["last_scan_day"])
    # exposures: 1.0.0 and 1.1.0 are inside [1.0.0, 1.2.0), 1.2.0 closes it on day 14
    assert [e["version"] for e in fresh.exposures_at(11)] == ["1.0.0"]
    assert [(e["version"], e["opened_day"]) for e in fresh.exposures_at(12)] == [("1.1.0", 10)]
    assert [(e["version"], e["opened_day"]) for e in fresh.exposures_at(13)] == [("1.1.0", 10)]
    assert fresh.exposures_at(14) == [] and fresh.all_exposures() == []


def test_LS2_last_scan_day_is_the_highest_scan_day_not_the_latest_accepted(fresh):
    base(fresh)
    fresh.scan("d1", {"libz": "1.0.0"}, 10).expect(200)
    fresh.scan("d1", {"libz": "1.1.0"}, 8).expect(200)
    d = fresh.deployment("d1").expect(200)["deployment"]
    assert d["last_scan_day"] == 10
    assert d["packages"][0]["version"] == "1.0.0"
    assert fresh.deployment("d1", T1).expect(200)["deployment"] == d
    assert fresh.packages("d1") == {"libz": "1.0.0"}


def test_F_D6_scans_of_the_same_day_are_ordered_by_acceptance(fresh):
    base(fresh)
    fresh.scan("d1", {"libz": "1.0.0"}, 20).expect(200)
    fresh.scan("d1", {"libz": "1.2.0"}, 20).expect(200)
    assert fresh.packages("d1") == {"libz": "1.2.0"}
    fresh.scan("d1", {"libz": "1.0.0"}, 20).expect(200)
    assert fresh.packages("d1") == {"libz": "1.0.0"}
    assert [e["opened_day"] for e in fresh.exposures_at(20)] == [20]


def test_O4_an_exposure_opened_and_closed_within_one_day_is_not_listed(fresh):
    base(fresh)
    fresh.scan("d2", {"libz": "1.0.0"}, 3).expect(200)
    fresh.scan("d2", {"libz": "1.2.0"}, 3).expect(200)
    fresh.release("tick", "1.0.0", 6).expect(201)
    assert fresh.exposures_at(3) == [] and fresh.exposures_at(4) == []


# ---- LS3 / O6 rewriting the past -------------------------------------------------------------------------------

def test_LS3_a_late_scan_moves_opened_day_back_and_rewrites_fix_by(fresh):
    base(fresh)
    fresh.scan("d1", {"libz": "1.0.0"}, 8).expect(200)                       # opens on day 8
    assert fresh.all_exposures()[0]["opened_day"] == 8
    fresh.scan("d1", {"libz": "1.0.0"}, 3).expect(200)                       # but it already ran it on day 3
    e = fresh.all_exposures()[0]
    assert e["opened_day"] == 3 and e["fix_by"] == 3 + 30
    assert fresh.exposures_at(2) == []
    assert [x["opened_day"] for x in fresh.exposures_at(3)] == [3]
    assert [x["opened_day"] for x in fresh.exposures_at(8)] == [3]
    d = fresh.deployment("d1").expect(200)["deployment"]
    assert d["last_scan_day"] == 8
    assert fresh.summary_at(3).expect(200)["open_exposures"] == 1
    assert fresh.summary_at(2).expect(200)["open_exposures"] == 0


def test_LS3_a_late_scan_that_is_a_gap_in_the_run_makes_two_exposures(fresh):
    base(fresh)
    fresh.scan("d1", {"libz": "1.0.0"}, 2).expect(200)
    fresh.scan("d1", {"libz": "1.0.0"}, 10).expect(200)
    assert fresh.all_exposures()[0]["opened_day"] == 2
    fresh.scan("d1", {"libz": "1.2.0"}, 6).expect(200)                        # a late report: it ran 1.2.0 on day 6
    fresh.scan("d1", {"libz": "1.0.0"}, 9).expect(200)                        # and 1.0.0 again from day 9... a new exposure
    assert fresh.exposures_at(5)[0]["opened_day"] == 2
    assert fresh.exposures_at(7) == []
    assert [e["opened_day"] for e in fresh.exposures_at(9)] == [9]
    assert [e["opened_day"] for e in fresh.exposures_at(10)] == [9]
    assert fresh.all_exposures()[0]["opened_day"] == 9


def test_LS3_via_is_rewritten_for_the_days_a_late_scan_covers(fresh):
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.release("api", "1.0.0", 0, requires=[{"package": "libz", "range": rng(None, None)}]).expect(201)
    fresh.advisory("A1", "libz", [rng(None, None)], 50, 1, 0).expect(201)
    fresh.scan("d1", {"libz": "1.0.0"}, 2).expect(200)
    fresh.scan("d1", {"libz": "1.0.0"}, 8).expect(200)
    fresh.scan("d1", {"libz": "1.0.0", "api": "1.0.0"}, 4).expect(200)       # late: api ran from day 4 to day 8
    via = {d: fresh.exposures_at(d)[0]["via"] for d in (3, 4, 7, 8)}
    assert via == {3: ["libz"], 4: ["api"], 7: ["api"], 8: ["libz"]}
    assert fresh.all_exposures()[0]["via"] == ["libz"] and fresh.all_exposures()[0]["opened_day"] == 2


def test_LS3_a_late_scan_and_an_amendment_are_ordered_by_moment(fresh):
    base(fresh)
    fresh.amend("A1", 6, ranges=[rng("1.0.0", "1.1.0")]).expect(200)           # 1.1.0 no longer covered from day 6
    fresh.scan("d1", {"libz": "1.1.0"}, 8).expect(200)
    assert fresh.all_exposures() == []
    fresh.scan("d1", {"libz": "1.1.0"}, 3).expect(200)                         # it ran 1.1.0 from day 3: covered until day 6
    assert [(e["opened_day"], e["version"]) for e in fresh.exposures_at(3)] == [(3, "1.1.0")]
    assert [(e["opened_day"]) for e in fresh.exposures_at(5)] == [3]
    assert fresh.exposures_at(6) == [] and fresh.exposures_at(8) == []
    assert fresh.all_exposures() == []


def test_O6_exploited_and_overdue_of_a_rewritten_past_follow_the_rewrite(fresh):
    base(fresh)
    fresh.scan("d1", {"libz": "1.0.0"}, 20).expect(200)                       # fix_by 50
    fresh.release("tick", "1.0.0", 25).expect(201)
    assert fresh.exposures_at(24)[0]["opened_day"] == 20
    fresh.scan("d1", {"libz": "1.0.0"}, 11).expect(200)                       # late: running since day 11, fix_by 41
    e = fresh.exposures_at(24)[0]
    assert e["opened_day"] == 11 and e["fix_by"] == 41
    assert fresh.summary_at(25).expect(200)["risk"] == 3 * 75


# ---- K1 validation ---------------------------------------------------------------------------------------------

def history_for_known(fresh):
    """d1 scanned day 5; tick day 10; late scan d2 day 4 (after the tick); tick day 12; late scan d3 day 6;
    an amendment (severity 95) day 13; a late flag on day 14 (since 11)."""
    base(fresh)
    fresh.scan("d1", {"libz": "1.0.0"}, 5).expect(200)
    fresh.release("tick", "1.0.0", 10).expect(201)
    fresh.scan("d2", {"libz": "1.0.0"}, 4).expect(200)
    fresh.release("tick", "1.0.1", 12).expect(201)
    fresh.scan("d3", {"libz": "1.0.0"}, 6).expect(200)
    fresh.amend("A1", 13, severity=95).expect(200)
    fresh.exploit("A1", 14, since=11).expect(200)


BAD_KNOWN = [("without-as_of", None, "x"), ("below-as_of", 6, 5), ("above-highest", 6, 15), ("text", 6, "abc"),
             ("float", 6, "7.5"), ("negative", 6, -1), ("empty", 6, ""), ("plus", 6, "+7"), ("hex", 6, "0x7")]


@pytest.mark.parametrize("name,as_of,known", BAD_KNOWN, ids=[b[0] for b in BAD_KNOWN])
def test_K1_bad_known_is_422_on_exposures_and_summary(fresh, name, as_of, known):
    history_for_known(fresh)
    params = {"known": known}
    if as_of is not None:
        params["as_of"] = as_of
    fresh.call("GET", "/exposures", OPS, params=params).expect(422, "validation_failed")
    fresh.call("GET", "/summary", OPS, params=params).expect(422, "validation_failed")


def test_K1_known_boundaries_and_order_of_checks(fresh):
    history_for_known(fresh)
    top = fresh.highest_day()
    assert top == 14
    for path in ("/exposures", "/summary"):
        assert fresh.call("GET", path, OPS, params={"as_of": 6, "known": 6}).status == 200      # known = as_of
        assert fresh.call("GET", path, OPS, params={"as_of": 6, "known": top}).status == 200     # known = highest
        fresh.call("GET", path, OPS, params={"as_of": 6, "known": top + 1}).expect(422)
        fresh.call("GET", path, OPS, params={"as_of": 6, "known": 5}).expect(422)
        fresh.call("GET", path, OPS, params={"as_of": "bad", "known": 7}).expect(422)            # as_of first
    # known on exposures is checked after as_of, limit, after
    fresh.call("GET", "/exposures", OPS, params={"as_of": 6, "known": 99, "limit": 0}).expect(422)
    fresh.call("GET", "/exposures", OPS, params={"deployment_id": "nope", "as_of": 6, "known": 99}).expect(404)
    fresh.call("GET", "/summary", T1, params={"as_of": 6, "known": 99}).expect(403)


def test_F_D7_known_equal_to_the_highest_day_is_as_of_alone_and_deployments_ignore_known(fresh):
    history_for_known(fresh)
    for as_of in (4, 6, 9, 12, 14):
        assert fresh.exposures_at(as_of, 14) == fresh.exposures_at(as_of)
        assert fresh.summary_at(as_of, 14).json == fresh.summary_at(as_of).json
    plain = fresh.call("GET", "/deployments/d1", OPS, params={"as_of": 6}).expect(200)
    with_known = fresh.call("GET", "/deployments/d1", OPS, params={"as_of": 6, "known": 7}).expect(200)
    junk = fresh.call("GET", "/deployments/d1", OPS, params={"as_of": 6, "known": "x"}).expect(200)
    assert plain == with_known == junk


# ---- K2 what was known -------------------------------------------------------------------------------------

def test_K2_a_late_scan_accepted_after_the_cut_is_not_known_even_when_dated_before_it(fresh):
    history_for_known(fresh)
    # as of day 5: d1 (day 5), d2 (late scan day 4, accepted after the day-10 request), d3 opens on day 6
    assert set(at(fresh, 5)) == {"d1", "d2"}
    # known on day 5, 7 or 9: the first request with a day above that was the day-10 request: no late scan yet
    for known in (5, 7, 9):
        assert set(at(fresh, 5, None)) == {"d1", "d2"}
        got = {e["deployment_id"] for e in fresh.exposures_at(5, known)}
        assert got == {"d1"}, (known, got)
        assert fresh.summary_at(5, known).expect(200)["open_exposures"] == 1
    # known on day 10 or 11: the day-12 request came next, after the first late scan
    for known in (10, 11):
        assert {e["deployment_id"] for e in fresh.exposures_at(5, known)} == {"d1", "d2"}
        assert {e["deployment_id"] for e in fresh.exposures_at(6, known)} == {"d1", "d2"}      # d3's scan came later
        assert fresh.summary_at(6, known).expect(200)["open_exposures"] == 2
    # known on day 12 or 13: both late scans are in
    assert {e["deployment_id"] for e in fresh.exposures_at(6, 12)} == {"d1", "d2", "d3"}
    assert {e["deployment_id"] for e in fresh.exposures_at(6, 13)} == {"d1", "d2", "d3"}
    assert {e["deployment_id"] for e in fresh.exposures_at(6)} == {"d1", "d2", "d3"}
    assert fresh.summary_at(6, 12).expect(200)["open_exposures"] == 3
    assert fresh.summary_at(6, 12).expect(200)["day"] == 6


def test_K2_amendments_and_late_flags_are_known_only_from_their_own_cut(fresh):
    history_for_known(fresh)
    # severity: 75 until the amendment of day 13 (+30 days -> fix_by 35 for d1, opened day 5)
    e = {x["deployment_id"]: x for x in fresh.exposures_at(12, 12)}
    assert e["d1"]["fix_by"] == 5 + 30 and e["d1"]["overdue"] is False
    e = {x["deployment_id"]: x for x in fresh.exposures_at(12, 13)}                    # S4-4: not for days before it
    assert e["d1"]["fix_by"] == 5 + 30 and e["d1"]["overdue"] is False
    e = {x["deployment_id"]: x for x in fresh.exposures_at(13, 13)}
    assert e["d1"]["fix_by"] == 5 + 7 and e["d1"]["overdue"] is True                           # severity 95
    # the late flag (day 14, since 11): known only from day 14
    assert [x["exploited"] for x in fresh.exposures_at(12, 12)][0] is False
    assert [x["exploited"] for x in fresh.exposures_at(12, 13)][0] is False
    assert [x["exploited"] for x in fresh.exposures_at(12, 14)][0] is True
    assert fresh.summary_at(12, 13).expect(200)["exploited_open"] == 0
    assert fresh.summary_at(12, 14).expect(200)["exploited_open"] == 3


def test_K2_weights_in_a_known_summary_use_what_was_known(fresh):
    history_for_known(fresh)
    # as of day 12 as known at the end of day 12: severity 75 (fix_by open + 30), nothing overdue
    s = fresh.summary_at(12, 12).expect(200)
    assert s["overdue"] == 0 and s["risk"] == 3 * 75 + 2 * 75 + 5 * 75
    # the same day known on day 13: the amendment of day 13 changes reads of days from 13, not day 12 (S4-4)
    s = fresh.summary_at(12, 13).expect(200)
    assert s["overdue"] == 0 and s["risk"] == 3 * 75 + 2 * 75 + 5 * 75
    # day 13 known on day 13: opened 5, 4, 6; fix_by 12, 11, 13: d1 and d2 overdue, d3 not (13 > 13 is false)
    s = fresh.summary_at(13, 13).expect(200)
    assert s["overdue"] == 2 and s["risk"] == 3 * 95 * 5 + 2 * 95 * 5 + 5 * 95


def test_K2_known_reads_are_stable_when_more_history_arrives(fresh):
    history_for_known(fresh)
    snap = {(a, k): (fresh.exposures_at(a, k), fresh.summary_at(a, k).json)
            for a, k in ((5, 5), (5, 10), (6, 10), (6, 12), (12, 12), (13, 13), (12, 14))}
    fresh.scan("d1", {"libz": "1.2.0"}, 15).expect(200)
    fresh.scan("d2", {"libz": "1.2.0"}, 9).expect(200)                          # another late scan, accepted now
    fresh.release("tick", "1.0.2", 20).expect(201)
    for (a, k), v in snap.items():
        if (a, k) in ((12, 14),):
            continue
        assert (fresh.exposures_at(a, k), fresh.summary_at(a, k).json) == v, (a, k)


def test_K2_teams_read_known_for_their_own_deployments_only(fresh):
    history_for_known(fresh)
    mine = {e["deployment_id"] for e in fresh.exposures_at(6, 12, token=T1)}
    assert mine == {"d1", "d2"}
    assert {e["deployment_id"] for e in fresh.exposures_at(6, 12, token=T2)} == {"d3"}
    assert {e["deployment_id"] for e in fresh.exposures_at(6, 10, token=T2)} == set()


def test_K2_known_with_ecosystem_and_paging_filters(fresh):
    history_for_known(fresh)
    j = fresh.exposures(as_of=6, known=12, limit=1).expect(200)
    assert len(j["exposures"]) == 1 and j["has_more"] is True
    rest = fresh.exposures(as_of=6, known=12, limit=5, after=f"{j['exposures'][0]['deployment_id']}/A1").expect(200)
    assert [e["deployment_id"] for e in rest["exposures"]] == ["d2", "d3"]
    assert fresh.exposures_at(6, 12, ecosystem="wren") == []
    assert len(fresh.exposures_at(6, 12, ecosystem="plain")) == 3


def test_S4_3_any_accepted_request_cuts_a_plan_a_refusal_does_not(fresh):
    base(fresh)
    fresh.scan("d1", {"libz": "1.0.0"}, 5).expect(200)
    fresh.release("zz", "1.0.0", 7).expect(201)
    fresh.release("zz", "1.0.0", 10).expect(409, "already_released")               # a refusal: not a cut
    fresh.scan("d2", {"libz": "1.0.0"}, 4).expect(200)                              # late, accepted after the refusal
    assert {e["deployment_id"] for e in fresh.exposures_at(5, 5)} == {"d1"}         # the day-7 request cut known=5
    assert {e["deployment_id"] for e in fresh.exposures_at(5, 7)} == {"d1", "d2"}  # the day-10 refusal cut nothing
    fresh.plan(10, 3).expect(201)                                                   # a plan IS a cut for known < 10
    fresh.scan("d3", {"libz": "1.0.0"}, 6).expect(200)                              # late, accepted after the plan
    assert {e["deployment_id"] for e in fresh.exposures_at(6, 9)} == {"d1", "d2"}
    assert {e["deployment_id"] for e in fresh.exposures_at(6, 10)} == {"d1", "d2", "d3"}
    fresh.tokens(11, role="feed", token="feed-2").expect(200)                       # a token request is a cut as well
    fresh.scan("d1", {"libz": "1.0.0"}, 9).expect(200)
    fresh.freeze("d3", 12, 13, 12).expect(201)                                      # and so is a freeze
    fresh.scan("d2", {"libz": "1.2.0"}, 11).expect(200)                             # late: closes d2 from day 11
    assert "d2" in {e["deployment_id"] for e in fresh.exposures_at(11, 11)}
    assert "d2" not in {e["deployment_id"] for e in fresh.exposures_at(11, 12)}


def test_S4_5_the_late_scan_answer_shows_the_deployment_now_and_its_repeat_is_the_same(fresh):
    base(fresh)
    fresh.scan("d1", {"libz": "1.0.0"}, 10).expect(200)
    fresh.scan("d1", {"libz": "1.2.0"}, 14).expect(200)
    body = {"day": 12, "packages": [{"package": "libz", "version": "1.1.0"}]}
    first = fresh.call("POST", "/deployments/d1/scans", SCAN, body, key="late-now")
    first.expect(200)
    now = fresh.deployment("d1").expect(200)
    assert first.json == now and now["deployment"]["last_scan_day"] == 14
    assert now["deployment"]["packages"][0]["version"] == "1.2.0"
    fresh.release("tick", "1.0.0", 30).expect(201)
    again = fresh.call("POST", "/deployments/d1/scans", SCAN, body, key="late-now")
    assert (again.status, again.json) == (first.status, first.json)               # also after the day moved on


def test_S4_1_a_late_scan_changes_the_exposure_intervals_up_to_the_present(fresh):
    base(fresh)
    fresh.amend("A1", 1, severity=95).expect(200)                                    # fix_by = opened + 7
    fresh.scan("d1", {"libz": "1.0.0"}, 5).expect(200)
    fresh.scan("d1", {"libz": "1.0.0"}, 12).expect(200)
    fresh.release("tick", "1.0.0", 19).expect(201)
    e = fresh.all_exposures()[0]
    assert (e["opened_day"], e["fix_by"], e["overdue"]) == (5, 12, True)
    assert fresh.summary().expect(200)["risk"] == 3 * 95 * 5
    fresh.scan("d1", {"libz": "1.2.0"}, 8).expect(200)                               # late: it ran 1.2.0 on day 8
    e = fresh.all_exposures()[0]                                                     # closed at 8, a new one from 12
    assert (e["opened_day"], e["fix_by"], e["overdue"]) == (12, 19, False)
    assert fresh.summary().expect(200)["risk"] == 3 * 95
    assert [x["opened_day"] for x in fresh.exposures_at(7)] == [5]
    assert fresh.exposures_at(9) == [] and fresh.exposures_at(11) == []
    assert [x["opened_day"] for x in fresh.exposures_at(12)] == [12]
    assert fresh.summary_at(19).expect(200)["risk"] == 3 * 95
