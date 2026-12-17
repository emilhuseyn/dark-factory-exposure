"""Stage 1 §4 / stage 2: a wrong type anywhere in a body is 422 validation_failed, never a 500.

For every body-carrying endpoint, every field (also nested ones) is replaced in turn by a list,
an object, a number, a string, a boolean and null; the answer must not be a 500 and, where the
original type cannot be a list or object, must be 422.
"""
from __future__ import annotations

import copy

import pytest

from helpers import FEED, OPS, SCAN, T1, rng

BAD_VALUES = [[], [1], ["1.0.0"], {}, {"v": 1}, 1.5, -1, "x", "", True, None]


def endpoints():
    adv = {"advisory_id": "SW1", "ecosystem": "wren", "package": "swp", "ranges": [rng("1.0.0", "2.0.0")],
           "severity": 50, "likelihood": 10, "day": 0}
    return [
        ("releases", "/releases", FEED, {"ecosystem": "wren", "package": "swp", "version": "1.0.0", "day": 0}),
        ("advisories", "/advisories", FEED, adv),
        ("exploited", "/advisories/A1/exploited", FEED, {"day": 0}),
        ("scans", "/deployments/d1/scans", SCAN, {"day": 0, "packages": [
            {"ecosystem": "wren", "package": "swp", "version": "1.0.0"}]}),
        ("changes", "/deployments/d1/changes", OPS, {"day": 0, "criticality": 2, "windows": [1, 2]}),
        ("tokens-role", "/tokens", OPS, {"day": 0, "role": "feed", "token": "sw-feed"}),
        ("tokens-team", "/tokens", OPS, {"day": 0, "team_id": "t1", "token": "sw-team"}),
        ("plans", "/plans", OPS, {"day": 0, "slots": 3}),
        ("yanks", "/yanks", FEED, {"ecosystem": "wren", "package": "swp", "version": "1.0.0", "day": 0}),
        ("freezes", "/freezes", OPS, {"deployment_id": "d1", "from": 1, "until": 2, "day": 0}),
    ]


def paths(node, prefix=()):
    """Every (path, value) in a body, containers included."""
    if isinstance(node, dict):
        for k, v in node.items():
            yield prefix + (k,), v
            yield from paths(v, prefix + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield prefix + (i,), v
            yield from paths(v, prefix + (i,))


def with_value(body, path, value):
    out = copy.deepcopy(body)
    cur = out
    for p in path[:-1]:
        cur = cur[p]
    cur[path[-1]] = value
    return out


def setup(s):
    s.reset().expect(204)
    s.rel("wren", "swp", "1.0.0").expect(201)
    s.rel("wren", "swp", "2.0.0").expect(201)
    s.advisory("A1", "swp", [rng(None, None)], 1, 1, 0).expect(201)


@pytest.mark.parametrize("name,path,token,body", endpoints(), ids=[e[0] for e in endpoints()])
def test_wrong_types_in_every_field_are_422_never_500(fresh, name, path, token, body):
    setup(fresh)
    seen_500 = []
    for field, original in list(paths(body)):
        for bad in BAD_VALUES:
            if bad == original and type(bad) is type(original):
                continue
            mutated = with_value(body, field, bad)
            r = fresh.call("POST", path, token, mutated)
            if r.status >= 500:
                seen_500.append((field, bad, r.status))
                continue
            # the type of the original value can't be an array/object here unless it already was one
            if isinstance(bad, (list, dict)) and not isinstance(original, (list, dict)):
                assert r.status == 422, f"{name}: {field} -> {bad!r}: {r.status} {r.text[:120]}"
    assert not seen_500, f"{name}: server errors for {seen_500[:6]}"
    # nothing leaked into the state: the unmodified request still works the first time
    r = fresh.call("POST", path, token, body)
    assert r.status in (200, 201, 409), r


def test_wrong_types_in_query_and_path_never_500(fresh):
    setup(fresh)
    for q in ({"limit": "[1]"}, {"limit": "{}"}, {"after": "[1]/x"}, {"ecosystem": "[]"}, {"deployment_id": "[]"},
              {"limit": "1", "limit2": "x"}):
        assert fresh.exposures(**q).status < 500, q
    for p in ("/deployments/%5B1%5D", "/advisories/%7B%7D", "/deployments/", "/advisories/", "/nothing"):
        assert fresh.call("GET", p, OPS).status < 500, p
