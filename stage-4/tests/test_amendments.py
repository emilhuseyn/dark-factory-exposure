"""Stage 4 ledger M1-M5, L1-L2: amendments, withdrawals, exploits found late."""
from __future__ import annotations

import pytest

from helpers import FEED, OPS, SCAN, T1, rng


def seed(fresh):
    for v in ("1.0.0", "1.1.0", "1.2.0", "1.3.0"):
        fresh.release("libz", v, 0).expect(201)
    fresh.advisory("A1", "libz", [rng("1.0.0", "1.2.0")], 75, 120, 0).expect(201)


# ---- M1 / M5 record and validation ----------------------------------------------------------------

def test_M1_M5_amendment_answer_and_record(fresh):
    seed(fresh)
    j = fresh.amend("A1", 5, ranges=[rng("1.0.0", "1.3.0")], severity=45).expect(200)
    assert j == {"advisory": {"advisory_id": "A1", "ecosystem": "plain", "package": "libz",
                              "ranges": [rng("1.0.0", "1.3.0")], "severity": 45, "likelihood": 120,
                              "published_day": 0, "exploited_day": None, "amended_day": 5, "withdrawn_day": None}}
    assert fresh.get_advisory("A1").expect(200) == j
    j = fresh.amend("A1", 7, severity=90).expect(200)["advisory"]            # only the severity
    assert j["severity"] == 90 and j["ranges"] == [rng("1.0.0", "1.3.0")] and j["amended_day"] == 7
    j = fresh.amend("A1", 7, ranges=[rng(None, "1.1.0")]).expect(200)["advisory"]   # only the ranges, same day again
    assert j["ranges"] == [rng(None, "1.1.0")] and j["severity"] == 90 and j["amended_day"] == 7


def test_M5_record_carries_amended_and_withdrawn_day_from_the_start(fresh):
    seed(fresh)
    a = fresh.get_advisory("A1").expect(200)["advisory"]
    assert a["amended_day"] is None and a["withdrawn_day"] is None
    r = fresh.advisory("A2", "libz", [rng(None, None)], 1, 1, 0).expect(201)["advisory"]
    assert r["amended_day"] is None and r["withdrawn_day"] is None


AMEND_BAD = [
    ("empty", {}), ("only-day", {"day": 5}), ("no-day", {"severity": 5}),
    ("extra", {"day": 5, "severity": 5, "x": 1}), ("extra-likelihood", {"day": 5, "likelihood": 5}),
    ("sev-101", {"day": 5, "severity": 101}), ("sev-neg", {"day": 5, "severity": -1}),
    ("sev-float", {"day": 5, "severity": 5.5}), ("sev-str", {"day": 5, "severity": "5"}),
    ("sev-bool", {"day": 5, "severity": True}), ("sev-null", {"day": 5, "severity": None}),
    ("ranges-empty", {"day": 5, "ranges": []}), ("ranges-null", {"day": 5, "ranges": None}),
    ("ranges-11", {"day": 5, "ranges": [rng(f"1.{i}.0", f"1.{i}.5") for i in range(11)]}),
    ("range-equal", {"day": 5, "ranges": [rng("1.0.0", "1.0.0")]}),
    ("range-inverted", {"day": 5, "ranges": [rng("1.2.0", "1.0.0")]}),
    ("range-bad-version", {"day": 5, "ranges": [rng("1.0", None)]}),
    ("range-extra-key", {"day": 5, "ranges": [{"introduced": None, "fixed": None, "x": 1}]}),
    ("range-missing-key", {"day": 5, "ranges": [{"introduced": None}]}),
    ("day-neg", {"day": -1, "severity": 5}), ("day-str", {"day": "5", "severity": 5}),
    ("list", []),
]


@pytest.mark.parametrize("name,body", AMEND_BAD, ids=[n for n, _ in AMEND_BAD])
def test_M1_invalid_amendment_is_422_and_changes_nothing(fresh, name, body):
    seed(fresh)
    fresh.call("POST", "/advisories/A1/amendments", FEED, body).expect(422, "validation_failed")
    a = fresh.get_advisory("A1").expect(200)["advisory"]
    assert a["severity"] == 75 and a["amended_day"] is None and a["ranges"] == [rng("1.0.0", "1.2.0")]
    assert fresh.highest_day() == 0


def test_M1_amendment_ranges_are_validated_in_the_ecosystem(fresh):
    fresh.rel("wren", "w", "1.0.0").expect(201)
    fresh.adv("W1", "wren", "w", [rng(None, "1.0.0")], 50).expect(201)
    fresh.amend("W1", 1, ranges=[rng("1.0.0-rc.1", "1.0.0")]).expect(200)
    fresh.amend("W1", 1, ranges=[rng("1.0.0", "1.0.0+b")]).expect(422)          # the same version in wren
    fresh.amend("W1", 1, ranges=[rng("1.0", "1.0.0")]).expect(422)               # not a wren version


def test_M1_permissions_path_idempotency_and_order(fresh):
    seed(fresh)
    for tok in (OPS, SCAN, T1):
        fresh.amend("A1", 5, token=tok, severity=5).expect(403, "forbidden")
    fresh.amend("A1", 5, token="nope", severity=5).expect(401)
    fresh.amend("nope", 5, severity=5).expect(404, "not_found")
    fresh.call("POST", "/advisories/nope/amendments", OPS, {}).expect(403)            # permission before path
    fresh.call("POST", "/advisories/nope/amendments", FEED, {"bad": 1}).expect(404)   # path before body
    body = {"day": 5, "severity": 20}
    fresh.call("POST", "/advisories/A1/amendments", FEED, body, key=None).expect(422)
    first = fresh.call("POST", "/advisories/A1/amendments", FEED, body, key="am1")
    first.expect(200)
    again = fresh.call("POST", "/advisories/A1/amendments", FEED, body, key="am1")
    assert (again.status, again.json) == (first.status, first.json)
    fresh.call("POST", "/advisories/A1/amendments", FEED, {**body, "severity": 21}, key="am1").expect(409, "idempotency_key_reuse")
    fresh.release("tick", "1.0.0", 9).expect(201)
    fresh.amend("A1", 6, severity=1).expect(409, "stale_time")
    assert fresh.get_advisory("A1").expect(200)["advisory"]["severity"] == 20


def test_M1_amendment_raises_the_highest_day_only_on_success(fresh):
    seed(fresh)
    fresh.amend("A1", 50, severity=500).expect(422)
    assert fresh.highest_day() == 0
    fresh.amend("A1", 8, severity=10).expect(200)
    assert fresh.highest_day() == 8


# ---- M2 / O3 / O4 / O5 effects --------------------------------------------------------------------------

def test_M2_O3_O5_amendment_changes_exposures_from_its_moment(fresh):
    seed(fresh)
    fresh.scan("d1", {"libz": "1.2.0"}, 1).expect(200)               # outside [1.0.0, 1.2.0)
    fresh.scan("d2", {"libz": "1.0.0"}, 1).expect(200)               # inside: exposure opens day 1
    fresh.amend("A1", 5, ranges=[rng("1.0.0", "1.3.0")], severity=45).expect(200)    # now d1 is inside too
    fresh.amend("A1", 8, ranges=[rng("1.0.0", "1.1.0")]).expect(200)                  # d1 (1.2.0) falls outside again
    fresh.release("tick", "1.0.0", 12).expect(201)
    # as it was before the amendment (rule 5 restated: fix_by follows the severity on the day read)
    e = {x["deployment_id"]: x for x in fresh.exposures_at(4)}
    assert set(e) == {"d2"} and e["d2"]["opened_day"] == 1 and e["d2"]["fix_by"] == 1 + 30
    e = {x["deployment_id"]: x for x in fresh.exposures_at(5)}
    assert set(e) == {"d1", "d2"}
    assert e["d1"]["opened_day"] == 5 and e["d1"]["fix_by"] == 5 + 90                  # opened by the amendment, severity 45
    assert e["d2"]["opened_day"] == 1 and e["d2"]["fix_by"] == 1 + 90                  # severity 45 on the day read
    e = {x["deployment_id"]: x for x in fresh.exposures_at(7)}
    assert set(e) == {"d1", "d2"}
    e = {x["deployment_id"]: x for x in fresh.exposures_at(8)}
    assert set(e) == {"d2"}                                                             # d1's exposure closed at day 8
    now = {x["deployment_id"]: x for x in fresh.all_exposures()}
    assert set(now) == {"d2"} and now["d2"]["fix_by"] == 1 + 90 and now["d2"]["opened_day"] == 1


def test_O4_an_amendment_that_closes_and_reopens_makes_a_new_exposure(fresh):
    seed(fresh)
    fresh.scan("d2", {"libz": "1.0.0"}, 1).expect(200)
    fresh.amend("A1", 3, ranges=[rng("1.1.0", "1.2.0")]).expect(200)                 # 1.0.0 is outside now: closes
    fresh.amend("A1", 6, ranges=[rng("1.0.0", "1.2.0")]).expect(200)                 # covers it again: a new exposure
    fresh.release("tick", "1.0.0", 9).expect(201)
    assert [(e["opened_day"], e["fix_by"]) for e in fresh.all_exposures()] == [(6, 6 + 30)]
    assert fresh.exposures_at(4) == []
    assert [e["opened_day"] for e in fresh.exposures_at(2)] == [1]
    assert [e["opened_day"] for e in fresh.exposures_at(7)] == [6]


def test_O5_severity_amendment_moves_fix_by_and_overdue(fresh):
    seed(fresh)
    fresh.scan("d2", {"libz": "1.0.0"}, 1).expect(200)               # severity 75: fix_by 31
    fresh.amend("A1", 10, severity=95).expect(200)                    # severity 95: 7 days: fix_by 8
    fresh.release("tick", "1.0.0", 20).expect(201)
    e = fresh.all_exposures()[0]
    assert e["fix_by"] == 8 and e["overdue"] is True
    assert fresh.exposures_at(9)[0]["fix_by"] == 31 and fresh.exposures_at(9)[0]["overdue"] is False
    assert fresh.exposures_at(10)[0]["fix_by"] == 8 and fresh.exposures_at(10)[0]["overdue"] is True
    # weights use the severity of the day
    assert fresh.summary_at(9).expect(200)["risk"] == 2 * 75
    assert fresh.summary_at(10).expect(200)["risk"] == 2 * 95 * 5
    assert fresh.summary().expect(200)["risk"] == 2 * 95 * 5


# ---- M3 / M4 withdrawals ------------------------------------------------------------------------------------

def test_M3_withdrawal_answer_closes_exposures_and_shows_in_the_record(fresh):
    seed(fresh)
    fresh.scan("d1", {"libz": "1.0.0"}, 1).expect(200)
    fresh.scan("d2", {"libz": "1.1.0"}, 1).expect(200)
    j = fresh.withdraw("A1", 10).expect(200)
    assert j == {"advisory": {"advisory_id": "A1", "ecosystem": "plain", "package": "libz",
                              "ranges": [rng("1.0.0", "1.2.0")], "severity": 75, "likelihood": 120,
                              "published_day": 0, "exploited_day": None, "amended_day": None, "withdrawn_day": 10}}
    assert fresh.get_advisory("A1").expect(200) == j
    assert fresh.all_exposures() == []
    assert len(fresh.exposures_at(9)) == 2 and fresh.exposures_at(10) == []
    assert fresh.summary().expect(200)["open_exposures"] == 0
    assert fresh.summary_at(9).expect(200)["open_exposures"] == 2
    fresh.scan("d1", {"libz": "1.0.0"}, 11).expect(200)             # a scan after the withdrawal opens nothing
    assert fresh.all_exposures() == []


@pytest.mark.parametrize("body", [{}, {"day": 5, "x": 1}, {"day": -1}, {"day": "5"}, {"day": 5, "severity": 5}, []])
def test_M3_withdrawal_body_is_day_only(fresh, body):
    seed(fresh)
    fresh.call("POST", "/advisories/A1/withdrawal", FEED, body).expect(422, "validation_failed")
    assert fresh.get_advisory("A1").expect(200)["advisory"]["withdrawn_day"] is None


def test_M3_withdrawal_permissions_path_and_idempotency(fresh):
    seed(fresh)
    for tok in (OPS, SCAN, T1):
        fresh.withdraw("A1", 5, token=tok).expect(403)
    fresh.withdraw("A1", 5, token=None).expect(401)
    fresh.withdraw("nope", 5).expect(404)
    fresh.call("POST", "/advisories/A1/withdrawal", FEED, {"day": 5}, key=None).expect(422)
    first = fresh.call("POST", "/advisories/A1/withdrawal", FEED, {"day": 5}, key="wd1")
    first.expect(200)
    again = fresh.call("POST", "/advisories/A1/withdrawal", FEED, {"day": 5}, key="wd1")
    assert (again.status, again.json) == (first.status, first.json)       # not 409 withdrawn
    fresh.call("POST", "/advisories/A1/withdrawal", FEED, {"day": 6}, key="wd1").expect(409, "idempotency_key_reuse")


def test_M4_everything_on_a_withdrawn_advisory_is_409_withdrawn(fresh):
    seed(fresh)
    fresh.exploit("A1", 3).expect(200)
    fresh.withdraw("A1", 6).expect(200)
    fresh.withdraw("A1", 7).expect(409, "withdrawn")
    fresh.amend("A1", 7, severity=1).expect(409, "withdrawn")
    fresh.exploit("A1", 8).expect(409, "withdrawn")                      # before already_exploited (F-D1)
    fresh.exploit("A1", 8, since=7).expect(409, "withdrawn")
    a = fresh.get_advisory("A1").expect(200)["advisory"]
    assert a["withdrawn_day"] == 6 and a["amended_day"] is None and a["exploited_day"] == 3 and a["severity"] == 75


def test_M4_withdrawn_check_comes_after_stale_time(fresh):
    seed(fresh)
    fresh.withdraw("A1", 6).expect(200)
    fresh.amend("A1", 2, severity=1).expect(409, "stale_time")
    fresh.withdraw("A1", 2).expect(409, "stale_time")
    fresh.exploit("A1", 2).expect(409, "stale_time")


def test_M3_the_other_advisories_of_the_package_are_untouched(fresh):
    seed(fresh)
    fresh.advisory("A2", "libz", [rng(None, None)], 10, 1, 0).expect(201)
    fresh.scan("d1", {"libz": "1.0.0"}, 1).expect(200)
    fresh.withdraw("A1", 4).expect(200)
    assert [(e["advisory_id"]) for e in fresh.all_exposures()] == ["A2"]


# ---- L1 / L2 late flags ---------------------------------------------------------------------------------------

def test_L1_L2_late_flag_sets_exploited_day_to_since_and_the_past_follows(fresh):
    seed(fresh)
    fresh.scan("d1", {"libz": "1.0.0"}, 1).expect(200)                # crit 3, severity 75
    j = fresh.exploit("A1", 30, since=24).expect(200)["advisory"]
    assert j["exploited_day"] == 24 and j["published_day"] == 0
    assert fresh.get_advisory("A1").expect(200)["advisory"]["exploited_day"] == 24
    assert fresh.highest_day() == 30
    assert [e["exploited"] for e in fresh.exposures_at(23)] == [False]
    assert [e["exploited"] for e in fresh.exposures_at(24)] == [True]
    assert [e["exploited"] for e in fresh.exposures_at(30)] == [True]
    assert fresh.summary_at(23).expect(200)["risk"] == 3 * 75
    assert fresh.summary_at(24).expect(200)["risk"] == 3 * 75 * 10
    assert fresh.summary_at(24).expect(200)["exploited_open"] == 1
    assert fresh.summary_at(23).expect(200)["exploited_open"] == 0


def test_L1_flag_without_since_uses_its_day_and_since_equal_to_day_is_the_same(fresh):
    seed(fresh)
    fresh.advisory("A2", "libz", [rng(None, None)], 5, 5, 0).expect(201)
    fresh.advisory("A3", "libz", [rng(None, None)], 5, 5, 0).expect(201)
    assert fresh.exploit("A1", 9).expect(200)["advisory"]["exploited_day"] == 9
    assert fresh.exploit("A2", 12, since=12).expect(200)["advisory"]["exploited_day"] == 12
    assert fresh.exploit("A3", 14, since=0).expect(200)["advisory"]["exploited_day"] == 0      # published_day 0: allowed


@pytest.mark.parametrize("since", [-1, 31, 1000, "24", 24.5, True, None, [24], {"d": 24}])
def test_L1_bad_since_is_422_and_flags_nothing(fresh, since):
    seed(fresh)
    fresh.call("POST", "/advisories/A1/exploited", FEED, {"day": 30, "since": since}).expect(422, "validation_failed")
    assert fresh.get_advisory("A1").expect(200)["advisory"]["exploited_day"] is None
    assert fresh.highest_day() == 0
    fresh.exploit("A1", 30, since=30).expect(200)                                    # a valid flag is accepted after it


def test_L1_since_before_publication_is_409_before_publication(fresh):
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.advisory("A9", "libz", [rng(None, None)], 5, 5, 10).expect(201)
    fresh.exploit("A9", 20, since=9).expect(409, "before_publication")
    a = fresh.get_advisory("A9").expect(200)["advisory"]
    assert a["exploited_day"] is None
    assert fresh.highest_day() == 10                                                # the refused flag did not raise it
    fresh.exploit("A9", 20, since=10).expect(200)                                   # the publication day itself is fine
    fresh.advisory("A8", "libz", [rng(None, None)], 5, 5, 20).expect(201)
    fresh.amend("A8", 21, severity=1).expect(200)
    fresh.exploit("A8", 22, since=19).expect(409, "before_publication")             # published_day is what counts


def test_F_D2_since_is_validated_before_stale_time_and_before_publication_after_it(fresh):
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.advisory("A9", "libz", [rng(None, None)], 5, 5, 10).expect(201)
    fresh.release("tick", "1.0.0", 30).expect(201)
    fresh.call("POST", "/advisories/A9/exploited", FEED, {"day": 20, "since": 25}).expect(422)       # body first
    fresh.exploit("A9", 20, since=9).expect(409, "stale_time")                                       # then stale, then state
    fresh.exploit("A9", 30, since=9).expect(409, "before_publication")


def test_L1_flag_idempotency_replay_and_already_exploited(fresh):
    seed(fresh)
    body = {"day": 30, "since": 24}
    first = fresh.call("POST", "/advisories/A1/exploited", FEED, body, key="lf")
    first.expect(200)
    again = fresh.call("POST", "/advisories/A1/exploited", FEED, body, key="lf")
    assert (again.status, again.json) == (first.status, first.json)
    fresh.call("POST", "/advisories/A1/exploited", FEED, {"day": 31, "since": 25}).expect(409, "already_exploited")
    assert fresh.get_advisory("A1").expect(200)["advisory"]["exploited_day"] == 24


def test_L2_a_late_flag_changes_overdue_weights_through_the_whole_past(fresh):
    seed(fresh)
    fresh.scan("d1", {"libz": "1.0.0"}, 1).expect(200)               # fix_by 31
    fresh.release("tick", "1.0.0", 40).expect(201)
    before = [fresh.summary_at(d).expect(200)["risk"] for d in (10, 20, 35)]
    assert before == [3 * 75, 3 * 75, 3 * 75 * 5]
    fresh.exploit("A1", 40, since=15).expect(200)
    after = [fresh.summary_at(d).expect(200)["risk"] for d in (10, 20, 35)]
    assert after == [3 * 75, 3 * 75 * 10, 3 * 75 * 10 * 5]


def test_F_D9_order_of_the_flag_state_checks_and_a_second_flag_never_redates(fresh):
    fresh.release("libz", "1.0.0", 0).expect(201)
    fresh.advisory("A9", "libz", [rng(None, None)], 5, 5, 10).expect(201)
    fresh.exploit("A9", 20, since=12).expect(200)
    fresh.exploit("A9", 21, since=15).expect(409, "already_exploited")
    fresh.exploit("A9", 21, since=3).expect(409, "already_exploited")             # already_exploited before before_publication
    fresh.exploit("A9", 21).expect(409, "already_exploited")
    assert fresh.get_advisory("A9").expect(200)["advisory"]["exploited_day"] == 12
    fresh.withdraw("A9", 22).expect(200)
    fresh.exploit("A9", 23, since=3).expect(409, "withdrawn")                      # withdrawn first of all
