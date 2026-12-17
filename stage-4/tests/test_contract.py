"""Ledger 8, 16, 18-23: health, names, error envelope, validation matrix, check order, reset,
authentication, roles, team isolation."""
from __future__ import annotations

import pytest

from helpers import (DEFAULT_FLEET, FEED, OPS, SCAN, T1, T2, fleet, rng)


# ---- L8 --------------------------------------------------------------------------------

def test_L8_health_200(svc):
    """§4: GET /health returns 200 once the service is ready (no token needed)."""
    r = svc.call("GET", "/health")
    assert r.status == 200


# ---- L18 envelope -----------------------------------------------------------------------

def test_L18_D7_unknown_route_has_envelope(fresh):
    """§4 error shape; D7: an unknown route answers 404 with the envelope."""
    r = fresh.call("GET", "/no/such/route", OPS)
    r.expect(404)


def test_L18_error_envelope_shape_every_family(fresh):
    """§4: errors are {"error": {"code", "message"}} with the status of this document."""
    fresh.call("GET", "/summary").expect(401, "unauthenticated")
    fresh.call("GET", "/summary", FEED).expect(403, "forbidden")
    fresh.deployment("nope").expect(404, "not_found")
    fresh.release("p", "bad", 0).expect(422, "validation_failed")
    fresh.release("p", "1.0.0", 0).expect(201)
    fresh.release("p", "1.0.0", 0).expect(409, "already_released")


# ---- L18 validation matrix --------------------------------------------------------------

GOOD_RELEASE = {"package": "vp", "version": "1.0.0", "day": 0}
GOOD_ADV = {"advisory_id": "VA", "package": "vp", "ranges": [{"introduced": None, "fixed": None}],
            "severity": 10, "likelihood": 10, "day": 0}


def _without(body, key):
    return {k: v for k, v in body.items() if k != key}


def _with(body, **kw):
    return {**body, **kw}


RELEASE_BAD = [
    ("empty-object", {}), ("list-body", []), ("null-body", None), ("string-body", "x"),
    ("no-day", _without(GOOD_RELEASE, "day")), ("no-package", _without(GOOD_RELEASE, "package")),
    ("no-version", _without(GOOD_RELEASE, "version")),
    ("day-negative", _with(GOOD_RELEASE, day=-1)), ("day-string", _with(GOOD_RELEASE, day="0")),
    ("day-float", _with(GOOD_RELEASE, day=1.5)), ("day-bool", _with(GOOD_RELEASE, day=True)),
    ("day-null", _with(GOOD_RELEASE, day=None)), ("day-list", _with(GOOD_RELEASE, day=[0])),
    ("package-int", _with(GOOD_RELEASE, package=7)), ("package-null", _with(GOOD_RELEASE, package=None)),
    ("package-empty", _with(GOOD_RELEASE, package="")),
    ("version-int", _with(GOOD_RELEASE, version=1)), ("version-null", _with(GOOD_RELEASE, version=None)),
    ("extra-field", _with(GOOD_RELEASE, extra=1)),
]

ADV_BAD = [
    ("empty-object", {}), ("extra-field", _with(GOOD_ADV, extra=1)),
    ("no-id", _without(GOOD_ADV, "advisory_id")), ("no-package", _without(GOOD_ADV, "package")),
    ("no-ranges", _without(GOOD_ADV, "ranges")), ("no-severity", _without(GOOD_ADV, "severity")),
    ("no-likelihood", _without(GOOD_ADV, "likelihood")), ("no-day", _without(GOOD_ADV, "day")),
    ("ranges-empty", _with(GOOD_ADV, ranges=[])),
    ("ranges-11", _with(GOOD_ADV, ranges=[rng(f"1.{i}.0", f"1.{i}.5") for i in range(11)])),
    ("ranges-not-list", _with(GOOD_ADV, ranges={"introduced": None, "fixed": None})),
    ("range-not-object", _with(GOOD_ADV, ranges=["1.0.0"])),
    ("range-extra-field", _with(GOOD_ADV, ranges=[{"introduced": None, "fixed": None, "x": 1}])),
    ("range-no-fixed", _with(GOOD_ADV, ranges=[{"introduced": "1.0.0"}])),
    ("range-no-introduced", _with(GOOD_ADV, ranges=[{"fixed": "1.0.0"}])),
    ("range-introduced-int", _with(GOOD_ADV, ranges=[rng(1, None)])),
    ("range-fixed-bad-text", _with(GOOD_ADV, ranges=[rng(None, "1.0")])),
    ("range-equal", _with(GOOD_ADV, ranges=[rng("1.0.0", "1.0.0")])),
    ("range-inverted", _with(GOOD_ADV, ranges=[rng("2.0.0", "1.0.0")])),
    ("range-numeric-inverted", _with(GOOD_ADV, ranges=[rng("1.10.0", "1.9.0")])),
    ("one-bad-range-of-two", _with(GOOD_ADV, ranges=[rng("1.0.0", "2.0.0"), rng("3.0.0", "3.0.0")])),
    ("severity-101", _with(GOOD_ADV, severity=101)), ("severity-neg", _with(GOOD_ADV, severity=-1)),
    ("severity-float", _with(GOOD_ADV, severity=50.5)), ("severity-str", _with(GOOD_ADV, severity="5")),
    ("severity-bool", _with(GOOD_ADV, severity=True)), ("severity-null", _with(GOOD_ADV, severity=None)),
    ("likelihood-1001", _with(GOOD_ADV, likelihood=1001)),
    ("likelihood-neg", _with(GOOD_ADV, likelihood=-1)),
    ("likelihood-float", _with(GOOD_ADV, likelihood=1.5)),
    ("likelihood-str", _with(GOOD_ADV, likelihood="1")),
    ("id-empty", _with(GOOD_ADV, advisory_id="")), ("id-space", _with(GOOD_ADV, advisory_id="A 1")),
    ("id-slash", _with(GOOD_ADV, advisory_id="A/1")), ("id-65", _with(GOOD_ADV, advisory_id="A" * 65)),
    ("id-newline", _with(GOOD_ADV, advisory_id="A1\n")), ("id-int", _with(GOOD_ADV, advisory_id=1)),
    ("id-unicode", _with(GOOD_ADV, advisory_id="Ä1")),
    ("package-upper", _with(GOOD_ADV, package="Vp")), ("package-lead-dash", _with(GOOD_ADV, package="-vp")),
    ("day-neg", _with(GOOD_ADV, day=-1)),
]


@pytest.mark.parametrize("name,body", RELEASE_BAD, ids=[n for n, _ in RELEASE_BAD])
def test_L18_validation_release(fresh, name, body):
    """§4: malformed body, missing field, wrong type, out-of-range or unknown field → 422."""
    fresh.call("POST", "/releases", FEED, body).expect(422, "validation_failed")


@pytest.mark.parametrize("name,body", ADV_BAD, ids=[n for n, _ in ADV_BAD])
def test_L18_L15_validation_advisory(fresh, name, body):
    """§4, §7, §3: advisory validation → 422, and nothing is created."""
    fresh.call("POST", "/advisories", FEED, body).expect(422, "validation_failed")
    fresh.get_advisory("VA").expect(404)
    fresh.get_advisory("A1").expect(404)


def test_L18_malformed_json_bodies_are_422(fresh):
    """§4: a malformed body is 422 validation_failed (not 400/500)."""
    for raw in (b"{", b"", b"not json", b'{"package": "p",', b"\xff\xfe", b"[1,2"):
        r = fresh.call("POST", "/releases", FEED, content=raw)
        r.expect(422, "validation_failed")
    r = fresh.call("POST", "/_test/reset", content=b"{")
    r.expect(422, "validation_failed")


SCAN_GOOD = {"day": 0, "packages": [{"package": "libz", "version": "1.0.0"}]}
SCAN_BAD = [
    ("empty", {}), ("no-day", {"packages": []}), ("no-packages", {"day": 0}),
    ("packages-null", {"day": 0, "packages": None}), ("packages-object", {"day": 0, "packages": {}}),
    ("extra-top", {**SCAN_GOOD, "x": 1}),
    ("extra-nested", {"day": 0, "packages": [{"package": "libz", "version": "1.0.0", "x": 1}]}),
    ("nested-no-version", {"day": 0, "packages": [{"package": "libz"}]}),
    ("nested-no-package", {"day": 0, "packages": [{"version": "1.0.0"}]}),
    ("nested-not-object", {"day": 0, "packages": ["libz"]}),
    ("dup-package", {"day": 0, "packages": [{"package": "libz", "version": "1.0.0"},
                                           {"package": "libz", "version": "1.0.0"}]}),
    ("dup-package-other-version", {"day": 0, "packages": [{"package": "libz", "version": "1.0.0"},
                                                          {"package": "libz", "version": "1.1.0"}]}),
    ("bad-version", {"day": 0, "packages": [{"package": "libz", "version": "1.0"}]}),
    ("bad-name", {"day": 0, "packages": [{"package": "LibZ", "version": "1.0.0"}]}),
    ("day-neg", {**SCAN_GOOD, "day": -1}), ("day-str", {**SCAN_GOOD, "day": "0"}),
]


@pytest.mark.parametrize("name,body", SCAN_BAD, ids=[n for n, _ in SCAN_BAD])
def test_L18_L30_validation_scan(seeded, name, body):
    """§4, §8: invalid scan body → 422 validation_failed (never 409 unknown_release) and no change."""
    seeded.scan("d1", {"libz": "1.1.0"}, 0).expect(200)
    seeded.call("POST", "/deployments/d1/scans", SCAN, body).expect(422, "validation_failed")
    assert seeded.packages("d1") == {"libz": "1.1.0"}


CHANGE_BAD = [
    ("only-day", {"day": 0}), ("no-day", {"criticality": 3}), ("extra", {"day": 0, "criticality": 3, "x": 1}),
    ("crit-0", {"day": 0, "criticality": 0}), ("crit-6", {"day": 0, "criticality": 6}),
    ("crit-float", {"day": 0, "criticality": 2.5}), ("crit-str", {"day": 0, "criticality": "2"}),
    ("crit-bool", {"day": 0, "criticality": True}), ("crit-null", {"day": 0, "criticality": None}),
    ("win-empty", {"day": 0, "windows": []}), ("win-7", {"day": 0, "windows": [7]}),
    ("win-neg", {"day": 0, "windows": [-1]}), ("win-dup", {"day": 0, "windows": [1, 1]}),
    ("win-str", {"day": 0, "windows": ["1"]}), ("win-not-list", {"day": 0, "windows": 1}),
    ("win-null", {"day": 0, "windows": None}), ("win-float", {"day": 0, "windows": [1.5]}),
    ("good-crit-bad-win", {"day": 0, "criticality": 2, "windows": []}),
    ("bad-crit-good-win", {"day": 0, "criticality": 9, "windows": [1]}),
]


@pytest.mark.parametrize("name,body", CHANGE_BAD, ids=[n for n, _ in CHANGE_BAD])
def test_L18_L32_validation_change(fresh, name, body):
    """§8, §4: change body validation → 422; the record is unchanged."""
    fresh.call("POST", "/deployments/d1/changes", OPS, body).expect(422, "validation_failed")
    d = fresh.deployment("d1").expect(200)["deployment"]
    assert d["criticality"] == 3 and d["windows"] == [0, 3]


PLAN_BAD = [
    ("empty", {}), ("no-slots", {"day": 0}), ("no-day", {"slots": 1}),
    ("slots-neg", {"day": 0, "slots": -1}), ("slots-1001", {"day": 0, "slots": 1001}),
    ("slots-str", {"day": 0, "slots": "1"}), ("slots-float", {"day": 0, "slots": 1.5}),
    ("slots-bool", {"day": 0, "slots": True}), ("slots-null", {"day": 0, "slots": None}),
    ("day-neg", {"day": -1, "slots": 1}), ("day-str", {"day": "0", "slots": 1}),
    ("extra", {"day": 0, "slots": 1, "x": 1}),
]


@pytest.mark.parametrize("name,body", PLAN_BAD, ids=[n for n, _ in PLAN_BAD])
def test_L18_L37_validation_plan(fresh, name, body):
    """§10: slots integer 0..1000, day integer ≥ 0, no extra fields → else 422."""
    fresh.call("POST", "/plans", OPS, body).expect(422, "validation_failed")
    # nothing recorded: a valid plan for day 0 still works
    fresh.plan(0, 1).expect(201)


def test_L18_L37_plan_slots_boundaries_accepted(fresh):
    fresh.plan(0, 0).expect(201)
    fresh.plan(1, 1000).expect(201)


EXPLOIT_BAD = [("empty", {}), ("day-neg", {"day": -1}), ("day-str", {"day": "1"}),
               ("extra", {"day": 1, "x": 1}), ("day-float", {"day": 1.5})]


@pytest.mark.parametrize("name,body", EXPLOIT_BAD, ids=[n for n, _ in EXPLOIT_BAD])
def test_L18_L28_validation_exploited(seeded, name, body):
    seeded.call("POST", "/advisories/A1/exploited", FEED, body).expect(422, "validation_failed")
    assert seeded.get_advisory("A1").expect(200)["advisory"]["exploited_day"] is None


TOKEN_BAD = [
    ("none", {"token": "n1", "day": 0}), ("both", {"token": "n1", "day": 0, "role": "feed", "team_id": "t1"}),
    ("role-ops", {"token": "n1", "day": 0, "role": "ops"}),
    ("role-team", {"token": "n1", "day": 0, "role": "team"}),
    ("role-bad", {"token": "n1", "day": 0, "role": "admin"}),
    ("role-int", {"token": "n1", "day": 0, "role": 1}),
    ("extra", {"token": "n1", "day": 0, "role": "feed", "x": 1}),
    ("no-token", {"day": 0, "role": "feed"}), ("token-empty", {"token": "", "day": 0, "role": "feed"}),
    ("token-int", {"token": 5, "day": 0, "role": "feed"}), ("no-day", {"token": "n1", "role": "feed"}),
    ("day-neg", {"token": "n1", "day": -1, "role": "feed"}),
    ("team-int", {"token": "n1", "day": 0, "team_id": 1}),
    ("feed-key-form", {"token": "n1", "day": 0, "feed": True}),
]


@pytest.mark.parametrize("name,body", TOKEN_BAD, ids=[n for n, _ in TOKEN_BAD])
def test_L18_L24_validation_tokens(fresh, name, body):
    """§5/D1: body names exactly one of role|team_id → else 422; nothing is rotated."""
    fresh.call("POST", "/tokens", OPS, body).expect(422, "validation_failed")
    fresh.release("tk", "1.0.0", 0).expect(201)        # feed token unchanged
    fresh.call("GET", "/deployments/d1", T1).expect(200)


# ---- L16 names and ids ------------------------------------------------------------------

@pytest.mark.parametrize("name,ok", [
    ("a", True), ("0", True), ("a-b", True), ("a" * 64, True), ("9lives", True), ("a--", True),
    ("", False), ("A", False), ("-a", False), ("a_b", False), ("a.b", False), ("a" * 65, False),
    ("a b", False), ("ä", False), ("a\n", False), ("a/b", False), ("a:b", False),
])
def test_L16_package_name_grammar(fresh, name, ok):
    """§3: package name matches ^[a-z0-9][a-z0-9-]{0,63}$."""
    r = fresh.release(name, "1.0.0", 0)
    if ok:
        r.expect(201)
    else:
        r.expect(422, "validation_failed")


@pytest.mark.parametrize("name,ok", [
    ("A", True), ("a_b", True), ("a.b", True), ("a:b", True), ("a-b", True), ("0", True),
    ("_", True), (".", True), ("-", True), ("A" * 64, True), ("é", False), ("", False),
    ("A" * 65, False), ("a b", False), ("a/b", False), ("a\n", False), ("a@b", False),
    ("a+b", False), ("a٠", False),
])
def test_L16_advisory_id_grammar(fresh, name, ok):
    """§3: ids match ^[A-Za-z0-9_.:-]{1,64}$ (in a body)."""
    r = fresh.advisory(name, "p", [rng(None, None)], 10, 10, 0)
    if ok:
        r.expect(201)
    else:
        r.expect(422, "validation_failed")


@pytest.mark.parametrize("path", ["/advisories/a%20b", "/advisories/%C3%A9", "/advisories/" + "A" * 65,
                                  "/deployments/a%20b", "/deployments/" + "d" * 65,
                                  "/deployments/a%2Fb"])
def test_L16_path_ids_that_cannot_exist_are_404(fresh, path):
    """§4: an unknown id in a path is 404 not_found (an id outside the grammar cannot exist)."""
    fresh.call("GET", path, OPS).expect(404, "not_found")


# ---- L19 order ---------------------------------------------------------------------------

def test_L19_token_before_permission_path_body(fresh):
    """§4 order: the token is checked first."""
    fresh.call("POST", "/deployments/nope/scans", None, {}).expect(401, "unauthenticated")
    fresh.call("POST", "/deployments/nope/scans", "bogus", {}).expect(401, "unauthenticated")
    fresh.call("POST", "/releases", None, {"bad": 1}, key=None).expect(401, "unauthenticated")


def test_L19_permission_before_path_ids_and_body(fresh):
    """§4 order: what the caller may do comes before ids in the path and the body."""
    fresh.call("POST", "/deployments/nope/scans", T1, {}).expect(403, "forbidden")
    fresh.call("POST", "/deployments/nope/scans", OPS, {}).expect(403, "forbidden")
    fresh.call("POST", "/advisories/nope/exploited", OPS, {}).expect(403, "forbidden")
    fresh.call("GET", "/advisories/nope", T1).expect(403, "forbidden")
    fresh.call("POST", "/releases", SCAN, {"bad": 1}).expect(403, "forbidden")
    fresh.call("POST", "/releases", FEED + "x", {"bad": 1}).expect(401)


def test_L19_path_ids_before_body(fresh):
    """§4 order: ids in the path come before the body."""
    fresh.call("POST", "/deployments/nope/scans", SCAN, {"bad": 1}).expect(404, "not_found")
    fresh.call("POST", "/deployments/nope/changes", OPS, {"bad": 1}).expect(404, "not_found")
    fresh.call("POST", "/advisories/nope/exploited", FEED, {"bad": 1}).expect(404, "not_found")


def test_L19_body_before_stale_time_and_state(fresh):
    """§4 order: body (422) before stale_time (409) before state."""
    fresh.release("p", "1.0.0", 10).expect(201)
    fresh.call("POST", "/releases", FEED, {"version": "1.0.0", "day": 5}).expect(422)
    fresh.release("p", "1.0.0", 5).expect(409, "stale_time")


def test_L19_stale_time_before_state_errors(seeded):
    """§4 order: stale_time comes before the state the request needs."""
    seeded.release("zz", "1.0.0", 10).expect(201)
    seeded.release("libz", "1.0.0", 5).expect(409, "stale_time")          # not already_released
    seeded.scan("d1", {"nope": "9.9.9"}, 5).expect(409, "unknown_release")  # stage 4: a scan may be up to 14 days late
    seeded.advisory("A1", "libz", [rng(None, None)], 1, 1, 5).expect(409, "stale_time")
    seeded.exploit("A1", 10).expect(200)
    seeded.exploit("A1", 5).expect(409, "stale_time")                      # not already_exploited
    seeded.plan(10, 1).expect(201)
    seeded.plan(5, 1).expect(409, "stale_time")
    seeded.plan(9, 1).expect(409, "stale_time")                            # not already_planned
    seeded.tokens(5, team_id="t1", token=T1).expect(409, "stale_time")     # not token_taken


def test_L19_path_ids_before_stale_time(seeded):
    seeded.release("zz", "1.0.0", 10).expect(201)
    seeded.exploit("nope", 5).expect(404, "not_found")
    seeded.scan("nope", {}, 5).expect(404, "not_found")


def test_L19_repeated_key_before_stale_time(seeded):
    """§4 order: a repeated key is checked before stale_time (key reuse beats stale)."""
    seeded.call("POST", "/releases", FEED, {"package": "kk", "version": "1.0.0", "day": 10},
                key="k-order").expect(201)
    seeded.release("zz", "1.0.0", 20).expect(201)
    seeded.call("POST", "/releases", FEED, {"package": "kk", "version": "2.0.0", "day": 5},
                key="k-order").expect(409, "idempotency_key_reuse")


def test_L19_body_before_repeated_key(seeded):
    """§4 order: the body is checked before the repeated key."""
    seeded.call("POST", "/releases", FEED, {"package": "kk", "version": "1.0.0", "day": 1},
                key="k-body").expect(201)
    seeded.call("POST", "/releases", FEED, {"package": "kk", "version": "bad", "day": 1},
                key="k-body").expect(422, "validation_failed")


# ---- L20 reset ---------------------------------------------------------------------------

def test_L20_reset_204_no_body_and_replaces_everything(seeded):
    """§4: reset replaces all state, 204; day 0, no releases/advisories/scans/plans."""
    seeded.scan("d1", {"libz": "1.0.0"}, 3).expect(200)
    seeded.plan(3, 5).expect(201)
    seeded.exploit("A1", 4).expect(200)
    r = seeded.reset()
    assert r.status == 204 and r.text == ""
    s = seeded.summary().expect(200)
    assert s == {"day": 0, "open_exposures": 0, "overdue": 0, "exploited_open": 0, "risk": 0}
    seeded.get_advisory("A1").expect(404)
    seeded.scan("d1", {"libz": "1.0.0"}, 0).expect(409, "unknown_release")
    d = seeded.deployment("d1").expect(200)["deployment"]
    assert d["packages"] == [] and d["last_scan_day"] is None
    seeded.plan(3, 5).expect(201)                  # no plan for day 3 exists any more


def test_L20_reset_replaces_fleet_and_tokens(fresh):
    new = {"teams": [{"team_id": "x1", "token": "nx1"}],
           "deployments": [{"deployment_id": "dx", "team_id": "x1", "criticality": 1, "windows": [6]}],
           "feed_token": "nf", "scanner_token": "ns", "ops_token": "no"}
    fresh.reset(new).expect(204)
    fresh.deployment("d1", "no").expect(404)
    fresh.deployment("dx", "no").expect(200)
    fresh.deployment("dx", OPS).expect(401)            # old ops token is unknown now
    fresh.release("p", "1.0.0", 0, token=FEED).expect(401)
    fresh.release("p", "1.0.0", 0, token="nf").expect(201)
    fresh.deployment("dx", "nx1").expect(200)


def test_L20_reset_forgets_idempotency_keys_and_rotated_tokens(fresh):
    fresh.call("POST", "/releases", FEED, {"package": "kk", "version": "1.0.0", "day": 0},
               key="same").expect(201)
    fresh.tokens(0, team_id="t1", token="rotated-1").expect(200)
    fresh.reset().expect(204)
    fresh.call("GET", "/deployments/d1", "rotated-1").expect(401)
    fresh.call("GET", "/deployments/d1", T1).expect(200)
    # all state replaced: the key is new again, a different body is no reuse
    fresh.call("POST", "/releases", FEED, {"package": "other", "version": "1.0.0", "day": 0},
               key="same").expect(201)
    fresh.tokens(0, team_id="t1", token="rotated-1").expect(200)    # not token_taken any more


def _bad_resets():
    base = fleet
    yield "no-teams-key", {k: v for k, v in base().items() if k != "teams"}
    yield "no-deployments-key", {k: v for k, v in base().items() if k != "deployments"}
    for k in ("feed_token", "scanner_token", "ops_token"):
        yield f"no-{k}", {kk: v for kk, v in base().items() if kk != k}
        yield f"{k}-empty", base(**{k: ""})
        yield f"{k}-int", base(**{k: 5})
    yield "extra-top", base(extra=1)
    yield "dup-team-id", base(teams=[{"team_id": "t1", "token": "a"}, {"team_id": "t1", "token": "b"}])
    yield "team-token-empty", base(teams=[{"team_id": "t1", "token": ""}, {"team_id": "t2", "token": T2}])
    yield "dup-team-token", base(teams=[{"team_id": "t1", "token": "a"}, {"team_id": "t2", "token": "a"}])
    yield "team-token-eq-feed", base(teams=[{"team_id": "t1", "token": FEED}, {"team_id": "t2", "token": T2}])
    yield "feed-eq-ops", base(feed_token=OPS)
    yield "scanner-eq-feed", base(scanner_token=FEED)
    yield "team-extra", base(teams=[{"team_id": "t1", "token": T1, "x": 1}, {"team_id": "t2", "token": T2}])
    yield "team-bad-id", base(teams=[{"team_id": "t 1", "token": T1}, {"team_id": "t2", "token": T2}])
    yield "team-no-token", base(teams=[{"team_id": "t1"}, {"team_id": "t2", "token": T2}])
    d = DEFAULT_FLEET["deployments"]
    yield "dup-dep-id", base(deployments=[d[0], {**d[1], "deployment_id": "d1"}])
    yield "dep-unlisted-team", base(deployments=[{**d[0], "team_id": "zzz"}])
    yield "dep-crit-0", base(deployments=[{**d[0], "criticality": 0}])
    yield "dep-crit-6", base(deployments=[{**d[0], "criticality": 6}])
    yield "dep-crit-float", base(deployments=[{**d[0], "criticality": 2.5}])
    yield "dep-crit-bool", base(deployments=[{**d[0], "criticality": True}])
    yield "dep-win-empty", base(deployments=[{**d[0], "windows": []}])
    yield "dep-win-7", base(deployments=[{**d[0], "windows": [7]}])
    yield "dep-win-neg", base(deployments=[{**d[0], "windows": [-1]}])
    yield "dep-win-dup", base(deployments=[{**d[0], "windows": [2, 2]}])
    yield "dep-extra", base(deployments=[{**d[0], "x": 1}])
    yield "dep-no-windows", base(deployments=[{k: v for k, v in d[0].items() if k != "windows"}])
    yield "dep-bad-id", base(deployments=[{**d[0], "deployment_id": "a/b"}])
    yield "not-an-object", []


@pytest.mark.parametrize("name,body", list(_bad_resets()), ids=[n for n, _ in _bad_resets()])
def test_L20_invalid_reset_is_422_and_changes_nothing(seeded, name, body):
    """§4: an invalid reset body is 422 validation_failed and changes nothing."""
    seeded.scan("d1", {"libz": "1.0.0"}, 2).expect(200)
    seeded.call("POST", "/_test/reset", body=body).expect(422, "validation_failed")
    assert seeded.packages("d1") == {"libz": "1.0.0"}
    seeded.get_advisory("A1").expect(200)
    assert seeded.highest_day() == 2


def test_L20_reset_valid_edge_values(fresh):
    body = fleet(deployments=[{"deployment_id": "x" * 64, "team_id": "t1", "criticality": 5,
                               "windows": [6, 0, 3]}])
    fresh.reset(body).expect(204)
    d = fresh.deployment("x" * 64).expect(200)["deployment"]
    assert sorted(d["windows"]) == [0, 3, 6] and d["criticality"] == 5


# ---- L21 / L22 / L23 auth ------------------------------------------------------------------

def _setup_auth(s):
    s.reset().expect(204)
    s.advisory("A1", "authpkg", [rng(None, None)], 10, 10, 0).expect(201)


ENDPOINTS = [
    # name, method, path, ok_body (valid), allowed token names
    ("releases", "POST", "/releases", {"package": "authpkg", "version": "1.0.0", "day": 0}, {"feed"}),
    ("advisories", "POST", "/advisories", {"advisory_id": "A2", "package": "authpkg",
                                          "ranges": [rng(None, None)], "severity": 1,
                                          "likelihood": 1, "day": 0}, {"feed"}),
    ("exploited", "POST", "/advisories/A1/exploited", {"day": 0}, {"feed"}),
    ("scans", "POST", "/deployments/d1/scans", {"day": 0, "packages": []}, {"scanner"}),
    ("changes", "POST", "/deployments/d1/changes", {"day": 0, "criticality": 4}, {"ops"}),
    ("plans", "POST", "/plans", {"day": 0, "slots": 1}, {"ops"}),
    ("get-deployment", "GET", "/deployments/d1", None, {"ops", "t1"}),
    ("get-exposures", "GET", "/exposures", None, {"ops", "t1", "t2"}),
    ("get-summary", "GET", "/summary", None, {"ops"}),
    ("get-advisory", "GET", "/advisories/A1", None, {"ops"}),
    ("tokens", "POST", "/tokens", {"day": 0, "role": "scanner", "token": "scanner-new"}, {"ops"}),
]
TOKS = {"feed": FEED, "scanner": SCAN, "ops": OPS, "t1": T1, "t2": T2}


@pytest.mark.parametrize("ep", ENDPOINTS, ids=[e[0] for e in ENDPOINTS])
def test_L21_L22_auth_matrix(svc, ep):
    """§5: missing/unknown token → 401; known but not allowed → 403 (before path ids and body);
    the role table decides who may call."""
    name, method, path, ok_body, allowed = ep
    _setup_auth(svc)
    garbage = {} if method == "POST" else None
    for tok in (None, "bogus-token", OPS.upper(), OPS + "x", OPS[:-1]):
        svc.call(method, path, tok, garbage, key=None).expect(401, "unauthenticated")
    svc.call(method, path, headers={"Authorization": f"Basic {OPS}"}, body=garbage,
             key=None).expect(401, "unauthenticated")
    svc.call(method, path, headers={"Authorization": "Bearer"}, body=garbage,
             key=None).expect(401, "unauthenticated")
    for tname, tok in TOKS.items():
        if tname in allowed:
            continue
        if name == "get-deployment" and tname == "t2":
            svc.call(method, path, tok, garbage).expect(404, "not_found")      # L23, not 403
            continue
        svc.call(method, path, tok, garbage, key=None).expect(403, "forbidden")
    for tname in sorted(allowed):
        r = svc.call(method, path, TOKS[tname], ok_body)
        assert r.status in (200, 201), f"{name} as {tname}: {r}"


def test_L21_health_and_test_endpoints_need_no_token(svc):
    """§5: every endpoint except /health and /_test/ requires a token."""
    svc.call("GET", "/health").expect(200)
    svc.export().expect(200)
    svc.reset().expect(204)


def test_L21_old_and_new_ops_token_after_reset(svc):
    svc.reset().expect(204)
    svc.call("GET", "/summary", "tok-ops-0").expect(200)


# ---- L23 team isolation --------------------------------------------------------------------

def test_L23_foreign_deployment_is_404_not_403(seeded):
    """§5: another team's deployment is 404 not_found to a team, not 403."""
    seeded.call("GET", "/deployments/d3", T1).expect(404, "not_found")
    seeded.call("GET", "/deployments/d1", T2).expect(404, "not_found")
    seeded.call("GET", "/deployments/d1", T1).expect(200)
    seeded.call("GET", "/deployments/d3", T2).expect(200)
    seeded.call("GET", "/deployments/zzz", T1).expect(404, "not_found")
    # the same 404 the unknown id gives
    a = seeded.call("GET", "/deployments/d3", T1).json
    b = seeded.call("GET", "/deployments/zzz", T1).json
    assert a["error"]["code"] == b["error"]["code"] == "not_found"


def test_L23_team_exposures_only_own_and_filter_404(seeded):
    seeded.scan("d1", {"libz": "1.0.0"}, 0).expect(200)
    seeded.scan("d3", {"libz": "1.1.0"}, 0).expect(200)
    own1 = seeded.all_exposures(T1)
    own2 = seeded.all_exposures(T2)
    allx = seeded.all_exposures(OPS)
    assert [e["deployment_id"] for e in own1] == ["d1"]
    assert [e["deployment_id"] for e in own2] == ["d3"]
    assert [e["deployment_id"] for e in allx] == ["d1", "d3"]
    seeded.exposures(T1, deployment_id="d3").expect(404, "not_found")
    seeded.exposures(T2, deployment_id="d1").expect(404, "not_found")
    seeded.exposures(T1, deployment_id="nope").expect(404, "not_found")
    seeded.exposures(OPS, deployment_id="nope").expect(404, "not_found")
    assert [e["deployment_id"] for e in seeded.exposures(T1, deployment_id="d1").expect(200)["exposures"]] == ["d1"]
    # a team with a deployment with no exposures sees an empty list, not an error
    assert seeded.exposures(T1, deployment_id="d2").expect(200) == {"exposures": [], "has_more": False}
