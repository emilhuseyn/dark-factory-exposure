"""Ledger 41, 42, 43: idempotency keys, replay semantics, export/import."""
from __future__ import annotations

import copy
import json

import pytest

from helpers import FEED, OPS, SCAN, T1, T2, rng

KEY_ENDPOINTS = [
    ("releases", "/releases", FEED, {"package": "kp", "version": "1.0.0", "day": 0}),
    ("advisories", "/advisories", FEED, {"advisory_id": "KA", "package": "kp",
                                         "ranges": [rng(None, None)], "severity": 5,
                                         "likelihood": 5, "day": 0}),
    ("exploited", "/advisories/A1/exploited", FEED, {"day": 0}),
    ("scans", "/deployments/d1/scans", SCAN, {"day": 0, "packages": []}),
    ("changes", "/deployments/d1/changes", OPS, {"day": 0, "criticality": 2}),
    ("tokens", "/tokens", OPS, {"day": 0, "role": "feed", "token": "kfeed"}),
    ("plans", "/plans", OPS, {"day": 0, "slots": 1}),
]


# ---- L41 ---------------------------------------------------------------------------------

@pytest.mark.parametrize("ep", KEY_ENDPOINTS, ids=[e[0] for e in KEY_ENDPOINTS])
def test_L41_key_required_on_the_seven_posts(seeded, ep):
    """§12: an Idempotency-Key of 1 to 200 characters is required; missing/invalid → 422."""
    _, path, tok, body = ep
    seeded.call("POST", path, tok, body, key=None).expect(422, "validation_failed")
    seeded.call("POST", path, tok, body, key="").expect(422, "validation_failed")
    seeded.call("POST", path, tok, body, key="k" * 201).expect(422, "validation_failed")
    # nothing happened: the same request with a valid key is a first request
    r = seeded.call("POST", path, tok, body, key="k" * 200)
    assert r.status in (200, 201), r


def test_L41_key_of_one_char_ok_and_200_ok(fresh):
    fresh.call("POST", "/releases", FEED, {"package": "a", "version": "1.0.0", "day": 0}, key="x").expect(201)
    fresh.call("POST", "/releases", FEED, {"package": "a", "version": "1.0.1", "day": 0},
               key="y" * 200).expect(201)


def test_L41_missing_key_loses_to_auth_errors(fresh):
    fresh.call("POST", "/releases", None, {"package": "a", "version": "1.0.0", "day": 0}, key=None).expect(401)
    fresh.call("POST", "/releases", SCAN, {"package": "a", "version": "1.0.0", "day": 0}, key=None).expect(403)


# ---- L42 ---------------------------------------------------------------------------------

def test_L42_replay_returns_first_response_each_endpoint(seeded):
    """§12: same key and same body returns the first response again (status and body), no second effect."""
    seeded.scan("d1", {"libz": "1.0.0"}, 1).expect(200)
    cases = [
        ("/releases", FEED, {"package": "kp", "version": "1.0.0", "day": 2}),
        ("/advisories", FEED, {"advisory_id": "KA", "package": "kp", "ranges": [rng(None, None)],
                               "severity": 5, "likelihood": 5, "day": 2}),
        ("/advisories/A1/exploited", FEED, {"day": 3}),
        ("/deployments/d1/scans", SCAN, {"day": 4, "packages": [{"package": "libz", "version": "1.1.0"}]}),
        ("/deployments/d1/changes", OPS, {"day": 5, "criticality": 4}),
        ("/tokens", OPS, {"day": 6, "team_id": "t2", "token": "t2-new"}),
        ("/plans", OPS, {"day": 7, "slots": 3}),
    ]
    firsts = []
    for i, (path, tok, body) in enumerate(cases):
        r = seeded.call("POST", path, tok, body, key=f"rk-{i}")
        assert r.status in (200, 201), (path, r)
        firsts.append(r)
    # change what a repeat would otherwise do: highest day is now 7
    for i, ((path, tok, body), first) in enumerate(zip(cases, firsts)):
        again = seeded.call("POST", path, tok, body, key=f"rk-{i}")
        assert (again.status, again.json) == (first.status, first.json), (path, first, again)
    assert seeded.highest_day() == 7
    assert seeded.packages("d1") == {"libz": "1.1.0"}
    assert seeded.deployment("d1").expect(200)["deployment"]["criticality"] == 4


def test_L42_replay_does_not_apply_twice(seeded):
    k = "once"
    body = {"package": "kp", "version": "1.0.0", "day": 0}
    a = seeded.call("POST", "/releases", FEED, body, key=k)
    b = seeded.call("POST", "/releases", FEED, body, key=k)
    c = seeded.call("POST", "/releases", FEED, body, key=k)
    assert (a.status, b.status, c.status) == (201, 201, 201)
    assert a.json == b.json == c.json
    seeded.call("POST", "/releases", FEED, body).expect(409, "already_released")   # new key: a real duplicate
    # advisory created once
    adv = {"advisory_id": "KA", "package": "kp", "ranges": [rng(None, None)], "severity": 5,
           "likelihood": 5, "day": 0}
    assert seeded.call("POST", "/advisories", FEED, adv, key="a1").status == 201
    assert seeded.call("POST", "/advisories", FEED, adv, key="a1").status == 201
    seeded.call("POST", "/advisories", FEED, adv, key="a2").expect(409, "already_exists")
    # exploited once
    assert seeded.call("POST", "/advisories/KA/exploited", FEED, {"day": 1}, key="e1").status == 200
    assert seeded.call("POST", "/advisories/KA/exploited", FEED, {"day": 1}, key="e1").status == 200
    seeded.call("POST", "/advisories/KA/exploited", FEED, {"day": 1}, key="e2").expect(409, "already_exploited")
    # plan once
    assert seeded.call("POST", "/plans", OPS, {"day": 2, "slots": 1}, key="p1").status == 201
    assert seeded.call("POST", "/plans", OPS, {"day": 2, "slots": 1}, key="p1").status == 201
    seeded.call("POST", "/plans", OPS, {"day": 2, "slots": 1}, key="p2").expect(409, "already_planned")


def test_L42_replay_of_a_refusal_returns_the_refusal(seeded):
    """§12: a first response that was a refusal is also returned again, even when the state
    that caused it has since changed."""
    body = {"day": 1, "packages": [{"package": "later", "version": "1.0.0"}]}
    r1 = seeded.call("POST", "/deployments/d1/scans", SCAN, body, key="ref-1")
    r1.expect(409, "unknown_release")
    seeded.release("later", "1.0.0", 1).expect(201)
    r2 = seeded.call("POST", "/deployments/d1/scans", SCAN, body, key="ref-1")
    assert (r2.status, r2.json) == (r1.status, r1.json)
    assert seeded.packages("d1") == {}                           # the replay applied nothing
    seeded.call("POST", "/deployments/d1/scans", SCAN, body, key="ref-2").expect(200)
    # already_released refusal replays too
    d = {"package": "later", "version": "1.0.0", "day": 1}
    f1 = seeded.call("POST", "/releases", FEED, d, key="ref-3")
    f1.expect(409, "already_released")
    f2 = seeded.call("POST", "/releases", FEED, d, key="ref-3")
    assert (f2.status, f2.json) == (f1.status, f1.json)
    # a stale_time refusal replays as such
    seeded.release("later", "2.0.0", 40).expect(201)
    s1 = seeded.call("POST", "/releases", FEED, {"package": "later", "version": "3.0.0", "day": 2}, key="ref-4")
    s1.expect(409, "stale_time")
    s2 = seeded.call("POST", "/releases", FEED, {"package": "later", "version": "3.0.0", "day": 2}, key="ref-4")
    assert (s2.status, s2.json) == (s1.status, s1.json)
    # unknown team in a body replays as 404
    t1 = seeded.call("POST", "/tokens", OPS, {"day": 40, "team_id": "nope", "token": "zz"}, key="ref-5")
    t1.expect(404)
    t2 = seeded.call("POST", "/tokens", OPS, {"day": 40, "team_id": "nope", "token": "zz"}, key="ref-5")
    assert (t2.status, t2.json) == (t1.status, t1.json)


def test_L42_same_key_different_body_or_path_is_reuse(seeded):
    """§12: the same key with a different body or on a different path → 409 idempotency_key_reuse."""
    seeded.call("POST", "/releases", FEED, {"package": "kp", "version": "1.0.0", "day": 0}, key="K").expect(201)
    seeded.call("POST", "/releases", FEED, {"package": "kp", "version": "1.0.1", "day": 0},
                key="K").expect(409, "idempotency_key_reuse")
    seeded.call("POST", "/releases", FEED, {"package": "kp", "version": "1.0.0", "day": 1},
                key="K").expect(409, "idempotency_key_reuse")                  # day is part of the body
    # different path (feed's other endpoint) with the same key
    seeded.call("POST", "/advisories/A1/exploited", FEED, {"day": 0}, key="K").expect(409, "idempotency_key_reuse")
    # same body, different path
    seeded.call("POST", "/deployments/d1/scans", SCAN, {"day": 0, "packages": []}, key="S").expect(200)
    seeded.call("POST", "/deployments/d2/scans", SCAN, {"day": 0, "packages": []},
                key="S").expect(409, "idempotency_key_reuse")
    # the refused reuse changed nothing
    seeded.release("kp", "1.0.1", 0).expect(201)


def test_L42_reuse_after_a_refused_first_request(seeded):
    seeded.call("POST", "/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 0},
                key="R").expect(409, "already_released")
    seeded.call("POST", "/releases", FEED, {"package": "libz", "version": "1.0.1", "day": 0},
                key="R").expect(409, "idempotency_key_reuse")


def test_L42_D3_same_body_is_equal_json(seeded):
    """D3: the same body means equal parsed JSON (field order and white space do not matter)."""
    raw1 = b'{"package": "kp", "version": "1.0.0", "day": 0}'
    raw2 = b'{ "day":0,\n "version":"1.0.0", "package":"kp" }'
    a = seeded.call("POST", "/releases", FEED, content=raw1, key="J")
    b = seeded.call("POST", "/releases", FEED, content=raw2, key="J")
    assert a.status == 201 and (b.status, b.json) == (a.status, a.json)


def test_L42_keys_are_scoped_to_the_caller(seeded):
    """§12: keys are scoped to the caller: two callers can use the same key independently."""
    seeded.call("POST", "/releases", FEED, {"package": "kp", "version": "1.0.0", "day": 0}, key="same").expect(201)
    seeded.call("POST", "/plans", OPS, {"day": 0, "slots": 1}, key="same").expect(201)
    seeded.call("POST", "/deployments/d1/scans", SCAN, {"day": 0, "packages": []}, key="same").expect(200)
    # and each caller's own record is intact
    seeded.call("POST", "/releases", FEED, {"package": "kp", "version": "1.0.0", "day": 0}, key="same").expect(201)
    seeded.call("POST", "/plans", OPS, {"day": 0, "slots": 1}, key="same").expect(201)


def test_L42_keys_survive_token_rotation(seeded):
    """§12: a caller keeps its keys when it gets a new token."""
    body = {"package": "kp", "version": "1.0.0", "day": 0}
    first = seeded.call("POST", "/releases", FEED, body, key="rot")
    first.expect(201)
    seeded.tokens(1, role="feed", token="feed-2").expect(200)
    again = seeded.call("POST", "/releases", "feed-2", body, key="rot")
    assert (again.status, again.json) == (first.status, first.json)
    seeded.call("POST", "/releases", "feed-2", {**body, "version": "1.0.1"}, key="rot").expect(409,
                                                                                               "idempotency_key_reuse")
    seeded.call("POST", "/releases", FEED, body, key="rot2").expect(401)
    # a replay with the OLD token is an unknown token, whatever the key
    seeded.call("POST", "/releases", FEED, body, key="rot").expect(401)


def test_L42_team_scanner_keys_survive_rotation(seeded):
    body = {"day": 1, "packages": [{"package": "libz", "version": "1.0.0"}]}
    first = seeded.call("POST", "/deployments/d1/scans", SCAN, body, key="sc")
    first.expect(200)
    seeded.tokens(2, role="scanner", token="scan-2").expect(200)
    again = seeded.call("POST", "/deployments/d1/scans", "scan-2", body, key="sc")
    assert (again.status, again.json) == (first.status, first.json)


def test_L42_replay_of_tokens_request_does_not_rotate_again(seeded):
    body = {"day": 0, "team_id": "t1", "token": "rot-a"}
    a = seeded.call("POST", "/tokens", OPS, body, key="tk")
    a.expect(200)
    b = seeded.call("POST", "/tokens", OPS, body, key="tk")
    assert (b.status, b.json) == (a.status, a.json)         # not 409 token_taken
    assert "rot-a" not in b.text
    seeded.call("GET", "/deployments/d1", "rot-a").expect(200)


def test_L42_repeat_is_recognised_before_stale_time(seeded):
    """§12: a retry of an earlier request still returns its response, even when its day is now stale."""
    body = {"package": "kp", "version": "1.0.0", "day": 5}
    first = seeded.call("POST", "/releases", FEED, body, key="early")
    first.expect(201)
    seeded.release("kq", "1.0.0", 90).expect(201)
    again = seeded.call("POST", "/releases", FEED, body, key="early")
    assert (again.status, again.json) == (first.status, first.json)
    assert seeded.highest_day() == 90
    # but a NEW request with that day is stale
    seeded.release("kp", "1.0.1", 5).expect(409, "stale_time")


def test_L42_401_403_422_404_are_not_recorded_as_keys(seeded):
    """D2: refusals that precede the key check (401/403/422/path 404) leave the key unused."""
    k = "unused"
    seeded.call("POST", "/releases", "nope", {"package": "kp", "version": "1.0.0", "day": 0}, key=k).expect(401)
    seeded.call("POST", "/releases", SCAN, {"package": "kp", "version": "1.0.0", "day": 0}, key=k).expect(403)
    seeded.call("POST", "/releases", FEED, {"package": "kp", "version": "bad", "day": 0}, key=k).expect(422)
    seeded.call("POST", "/releases", FEED, {"package": "kp", "version": "1.0.0", "day": 0}, key=k).expect(201)


# ---- L43 export / import ------------------------------------------------------------------

def _populate(s):
    s.reset().expect(204)
    for v in ("1.0.0", "1.1.0", "1.2.0"):
        s.release("libz", v, 1).expect(201)
    s.release("other", "2.0.0", 1).expect(201)
    s.advisory("A1", "libz", [rng("1.0.0", "1.2.0")], 75, 120, 1).expect(201)
    s.advisory("A2", "other", [rng(None, None)], 95, 10, 2).expect(201)
    s.scan("d1", {"libz": "1.0.0", "other": "2.0.0"}, 3).expect(200)
    s.scan("d2", {"libz": "1.1.0"}, 3).expect(200)
    s.change("d1", 4, criticality=5, windows=[2, 5]).expect(200)
    s.exploit("A1", 5).expect(200)
    s.tokens(5, team_id="t1", token="t1-rotated").expect(200)
    s.tokens(5, role="scanner", token="scan-rotated").expect(200)
    s.call("POST", "/releases", FEED, {"package": "keyed", "version": "1.0.0", "day": 6}, key="kept").expect(201)
    s.plan(7, 2).expect(201)
    s.call("POST", "/plans", OPS, {"day": 8, "slots": 1}, key="plankey").expect(201)
    s.scan("d1", {"libz": "1.2.0"}, 9, token="scan-rotated").expect(200)


def _observe(s) -> dict:
    out = {}
    for d in ("d1", "d2", "d3", "d10"):
        out[f"dep-{d}"] = s.deployment(d).json
    out["exposures"] = s.all_exposures()
    out["summary"] = s.summary().json
    for a in ("A1", "A2"):
        out[f"adv-{a}"] = s.get_advisory(a).json
    out["probe"] = [
        s.plan(7, 2).json, s.plan(8, 1).json, s.release("libz", "1.0.0", 9).json,
        s.release("libz", "1.0.0", 1).json,
        s.call("GET", "/deployments/d1", "t1-rotated").status,
        s.call("GET", "/deployments/d1", T1).status,
        s.scan("d1", {"libz": "1.2.0"}, 9, token=SCAN).status,
        s.tokens(9, team_id="t2", token="t1-rotated").json,
        s.tokens(9, team_id="t2", token=T1).json,
        s.tokens(9, team_id="t2", token=SCAN).json,
        s.exploit("A1", 9).json,
    ]
    return out


def test_L43_export_import_roundtrip_same_service(svc):
    """§13: import restores the service: the exporting one's state, tokens, keys, plans, highest day."""
    _populate(svc)
    doc = svc.export().expect(200)
    assert isinstance(doc, (dict, list))
    before = _observe(svc)
    # now change the state in other ways, then import the old document
    svc.reset({"teams": [{"team_id": "z", "token": "ztok"}], "deployments": [], "feed_token": "zf",
               "scanner_token": "zs", "ops_token": "zo"}).expect(204)
    svc.import_(doc).expect(204)
    after = _observe(svc)
    assert after == before


def test_L43_import_restores_idempotent_responses_and_day(svc):
    _populate(svc)
    first = svc.call("POST", "/releases", FEED, {"package": "keyed", "version": "1.0.0", "day": 6}, key="kept")
    assert first.status == 201
    pl = svc.call("POST", "/plans", OPS, {"day": 8, "slots": 1}, key="plankey")
    assert pl.status == 201
    doc = svc.export().expect(200)
    svc.reset().expect(204)
    svc.import_(doc).expect(204)
    again = svc.call("POST", "/releases", FEED, {"package": "keyed", "version": "1.0.0", "day": 6}, key="kept")
    assert (again.status, again.json) == (first.status, first.json)
    pl2 = svc.call("POST", "/plans", OPS, {"day": 8, "slots": 1}, key="plankey")
    assert (pl2.status, pl2.json) == (pl.status, pl.json)
    svc.call("POST", "/releases", FEED, {"package": "keyed", "version": "1.0.1", "day": 6},
             key="kept").expect(409, "idempotency_key_reuse")
    assert svc.highest_day() == 9
    svc.release("keyed", "1.0.2", 8).expect(409, "stale_time")
    svc.plan(9, 1).expect(201)


def test_L43_export_is_pure_read(svc):
    _populate(svc)
    a = svc.export().expect(200)
    b = svc.export().expect(200)
    assert a == b
    assert svc.highest_day() == 9


def test_L43_import_into_empty_state_after_other_reset(svc):
    _populate(svc)
    doc = svc.export().expect(200)
    svc.reset().expect(204)
    assert svc.all_exposures() == []
    svc.import_(doc).expect(204)
    assert len(svc.all_exposures()) >= 1
    svc.call("GET", "/summary", OPS).expect(200)
    svc.call("GET", "/deployments/d1", "t1-rotated").expect(200)


@pytest.mark.parametrize("doc", [{}, [], "x", 5, None, {"teams": []}, {"a": 1}, [1, 2, 3]],
                         ids=["empty-object", "empty-list", "string", "int", "null", "teams-only",
                              "foreign-object", "list-of-ints"])
def test_L43_foreign_document_is_422_and_changes_nothing(svc, doc):
    """§13: an import of a document the service did not produce is 422 and changes nothing."""
    _populate(svc)
    before = _observe_light(svc)
    svc.import_(doc).expect(422, "validation_failed")
    assert _observe_light(svc) == before


def _observe_light(s):
    return (s.summary().json, s.all_exposures(), s.deployment("d1").json,
            s.call("GET", "/deployments/d1", "t1-rotated").status)


def test_L43_garbage_bytes_are_422(svc):
    _populate(svc)
    svc.call("POST", "/_test/import", content=b"{not json").expect(422, "validation_failed")
    svc.call("POST", "/_test/import", content=b"").expect(422, "validation_failed")
    assert svc.highest_day() == 9


def _leaves(node, path=()):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _leaves(v, path + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _leaves(v, path + (i,))
    else:
        yield path, node


def _set(doc, path, value):
    cur = doc
    for p in path[:-1]:
        cur = cur[p]
    cur[path[-1]] = value


def test_L43_D6_tampered_documents_are_422(svc):
    """D6: a document that does not check (any value altered, key dropped, entry added) → 422,
    nothing changes."""
    _populate(svc)
    doc = svc.export().expect(200)
    leaves = list(_leaves(doc))
    assert leaves
    before = _observe_light(svc)
    picks = leaves[:: max(1, len(leaves) // 12)][:12]
    for path, value in picks:
        bad = copy.deepcopy(doc)
        if isinstance(value, bool):
            new = not value
        elif isinstance(value, int):
            new = value + 1
        elif isinstance(value, str):
            new = value + "x"
        else:
            new = "tampered"
        _set(bad, path, new)
        r = svc.import_(bad)
        assert r.status == 422, f"altered {path}: {value!r} -> {new!r} still imported ({r.status})"
        assert _observe_light(svc) == before
    if isinstance(doc, dict):
        for k in list(doc)[:5]:
            bad = {kk: v for kk, v in doc.items() if kk != k}
            svc.import_(bad).expect(422)
        svc.import_({**doc, "extra": 1}).expect(422)
    assert _observe_light(svc) == before


def test_L43_export_import_after_second_round(svc):
    """An imported service exports a document that imports again."""
    _populate(svc)
    d1 = svc.export().expect(200)
    svc.reset().expect(204)
    svc.import_(d1).expect(204)
    d2 = svc.export().expect(200)
    svc.reset().expect(204)
    svc.import_(d2).expect(204)
    assert svc.highest_day() == 9


def test_L43_import_is_a_full_replacement(svc):
    _populate(svc)
    doc = svc.export().expect(200)
    svc.release("extra-after-export", "1.0.0", 20).expect(201)
    svc.advisory("ZZ", "extra-after-export", [rng(None, None)], 1, 1, 20).expect(201)
    svc.import_(doc).expect(204)
    svc.get_advisory("ZZ").expect(404)
    assert svc.highest_day() == 9
    svc.scan("d3", {"extra-after-export": "1.0.0"}, 9, token="scan-rotated").expect(409, "unknown_release")
