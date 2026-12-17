"""Stage-3 §12 byte-for-byte replay sweep over every POST type and status.

Every keyed request is sent with a body whose keys are NOT in canonical order, then repeated with its key:
the repeat must return exactly the first status and exactly the first bytes, live, after a kill -9 restart,
after an export / import, and after a restart following that import. A re-export after the import must equal the
original export. Needs docker (it uses the same container helper as test_docker.py).
"""
from __future__ import annotations

import json

import httpx
import pytest

from helpers import FEED, OPS, SCAN, T1, T2
from test_docker import Box, image  # noqa: F401  (fixture and helper)

REQUESTS = []        # filled by build()


def raw_post(url, path, token, body, key):
    """POST with the body's keys in the given order; returns (status, content bytes)."""
    r = httpx.post(url + path, content=json.dumps(body).encode(), timeout=30,
                   headers={"Authorization": f"Bearer {token}", "Idempotency-Key": key,
                            "Content-Type": "application/json"})
    return r.status_code, r.content


def build(url):
    """First requests: all 9 POST types, in non-canonical key order, plus the refusals. Returns the list."""
    reqs = []

    def go(path, token, body, key):
        status, content = raw_post(url, path, token, body, key)
        reqs.append((path, token, body, key, status, content))
        return status

    httpx.post(url + "/_test/reset", json={
        "teams": [{"token": T1, "team_id": "t1"}, {"token": T2, "team_id": "t2"}],
        "deployments": [{"windows": [0, 3], "criticality": 3, "team_id": "t1", "deployment_id": "d1"},
                        {"windows": [0, 1, 2, 3, 4, 5, 6], "criticality": 2, "team_id": "t1", "deployment_id": "d2"},
                        {"windows": [4], "criticality": 5, "team_id": "t2", "deployment_id": "d3"}],
        "ops_token": OPS, "scanner_token": SCAN, "feed_token": FEED}, timeout=10).raise_for_status()
    ok = [
        ("/releases", FEED, {"day": 0, "version": "1.0.0", "package": "libz", "ecosystem": "wren"}, "k-rel-1"),
        ("/releases", FEED, {"requires": [{"range": {"fixed": "2.0.0", "introduced": "1.0.0"}, "package": "libz"}],
                             "day": 0, "version": "1.0.0", "package": "api", "ecosystem": "wren"}, "k-rel-2"),
        ("/releases", FEED, {"day": 0, "version": "1.1.0", "package": "libz", "ecosystem": "wren"}, "k-rel-3"),
        ("/releases", FEED, {"day": 0, "version": "2.0.0", "package": "api", "ecosystem": "wren",
                             "requires": [{"range": {"fixed": None, "introduced": "1.1.0"}, "package": "libz"}]}, "k-rel-4"),
        ("/releases", FEED, {"version": "1.0.0", "package": "plainlib", "day": 0}, "k-rel-5"),
        ("/releases", FEED, {"version": "1.2.0", "package": "plainlib", "day": 0}, "k-rel-6"),
        ("/advisories", FEED, {"likelihood": 120, "severity": 75, "ranges": [{"fixed": "1.1.0", "introduced": "1.0.0"}],
                               "package": "libz", "ecosystem": "wren", "advisory_id": "A1", "day": 1}, "k-adv-1"),
        ("/advisories", FEED, {"day": 1, "advisory_id": "A2", "package": "plainlib", "severity": 95, "likelihood": 5,
                               "ranges": [{"introduced": None, "fixed": "1.2.0"}]}, "k-adv-2"),
        ("/deployments/d1/scans", SCAN, {"packages": [{"version": "1.0.0", "package": "libz", "ecosystem": "wren"},
                                                      {"version": "1.0.0", "package": "api", "ecosystem": "wren"},
                                                      {"package": "plainlib", "version": "1.0.0"}], "day": 2}, "k-scan-1"),
        ("/deployments/d2/scans", SCAN, {"day": 2, "packages": [{"package": "plainlib", "version": "1.0.0"}]}, "k-scan-2"),
        ("/deployments/d1/scans", SCAN, {"day": 3, "packages": [{"ecosystem": "wren", "package": "libz", "version": "1.0.0+b2"},
                                                                {"package": "api", "ecosystem": "wren", "version": "1.0.0"}]}, "k-scan-3"),
        ("/advisories/A1/exploited", FEED, {"day": 4}, "k-exp-1"),
        ("/deployments/d1/changes", OPS, {"windows": [1, 2], "criticality": 4, "day": 4}, "k-chg-1"),
        ("/tokens", OPS, {"token": "t1-new", "team_id": "t1", "day": 5}, "k-tok-1"),
        ("/tokens", OPS, {"role": "scanner", "token": "scan-new", "day": 5}, "k-tok-2"),
        ("/yanks", FEED, {"package": "plainlib", "version": "1.2.0", "day": 6}, "k-yank-1"),
        ("/freezes", OPS, {"until": 12, "from": 10, "deployment_id": "d3", "day": 6}, "k-frz-1"),
        ("/plans", OPS, {"slots": 5, "day": 7}, "k-plan-1"),
    ]
    for path, token, body, key in ok:
        status = go(path, token, body, key)
        assert status in (200, 201), (path, key, status, reqs[-1][5][:200])
    refusals = [
        ("/releases", FEED, {"version": "1.0.0", "package": "libz", "day": 8, "ecosystem": "wren"}, "k-ref-released"),
        ("/deployments/d2/scans", "scan-new", {"day": 8, "packages": [{"package": "ghost", "version": "1.0.0"}]}, "k-ref-unknown"),
        ("/advisories/A1/exploited", FEED, {"day": 8}, "k-ref-exploited"),
        ("/yanks", FEED, {"version": "1.2.0", "package": "plainlib", "day": 8}, "k-ref-yanked"),
        ("/freezes", OPS, {"deployment_id": "nope", "from": 9, "until": 9, "day": 8}, "k-ref-freeze404"),
        ("/tokens", OPS, {"token": T2, "team_id": "t1", "day": 8}, "k-ref-token"),
        ("/tokens", OPS, {"token": "x", "team_id": "nope", "day": 8}, "k-ref-team404"),
        ("/plans", OPS, {"slots": 2, "day": 7}, "k-ref-planned"),
        ("/releases", FEED, {"version": "3.0.0", "package": "libz", "day": 1, "ecosystem": "wren"}, "k-ref-stale"),
        ("/advisories", FEED, {"day": 8, "advisory_id": "A1", "package": "libz", "ecosystem": "wren", "severity": 1,
                               "likelihood": 1, "ranges": [{"introduced": None, "fixed": None}]}, "k-ref-exists"),
    ]
    for path, token, body, key in refusals:
        status = go(path, token, body, key)
        assert status in (404, 409), (path, key, status)
    # ---- stage 4: amendments, withdrawals, late flags, acceptances, late scans -------------------------
    ok4 = [
        ("/advisories", FEED, {"day": 8, "advisory_id": "A3", "package": "plainlib", "severity": 30, "likelihood": 5,
                               "ranges": [{"fixed": "1.2.0", "introduced": None}]}, "k-adv-3"),
        ("/advisories/A1/amendments", FEED, {"severity": 85, "ranges": [{"fixed": "1.1.0", "introduced": "1.0.0"}],
                                             "day": 8}, "k-amend-1"),
        ("/advisories/A2/withdrawal", FEED, {"day": 9}, "k-wd-1"),
        ("/advisories/A3/exploited", FEED, {"since": 8, "day": 10}, "k-late-flag"),
        ("/acceptances", "t1-new", {"until": 30, "advisory_id": "A1", "deployment_id": "d1", "day": 10}, "k-acc-1"),
        ("/acceptances", OPS, {"day": 10, "deployment_id": "d2", "advisory_id": "A3", "until": 25}, "k-acc-2"),
        ("/deployments/d2/scans", "scan-new", {"packages": [{"version": "1.0.0", "package": "plainlib"}], "day": 6},
         "k-late-scan"),
        ("/advisories", FEED, {"day": 10, "advisory_id": "A4", "package": "plainlib", "severity": 10, "likelihood": 5,
                               "ranges": [{"fixed": None, "introduced": "1.2.0"}]}, "k-adv-4"),
        ("/releases", FEED, {"version": "9.0.0", "package": "plainlib", "day": 20}, "k-rel-late"),
    ]
    for path, token, body, key in ok4:
        status = go(path, token, body, key)
        assert status in (200, 201), (path, key, status, reqs[-1][5][:200])
    refusals4 = [
        ("/advisories/A2/amendments", FEED, {"day": 21, "severity": 1}, "k-ref-withdrawn-amend"),
        ("/advisories/A2/withdrawal", FEED, {"day": 21}, "k-ref-withdrawn-again"),
        ("/advisories/A2/exploited", FEED, {"day": 21}, "k-ref-withdrawn-flag"),
        ("/advisories/A3/exploited", FEED, {"day": 21, "since": 9}, "k-ref-flagged"),
        ("/advisories/A4/exploited", FEED, {"day": 21, "since": 5}, "k-ref-before-publication"),
        ("/acceptances", OPS, {"day": 21, "deployment_id": "d1", "advisory_id": "A2", "until": 30}, "k-ref-not-exposed"),
        ("/acceptances", OPS, {"day": 21, "deployment_id": "nope", "advisory_id": "A1", "until": 30}, "k-ref-acc-404"),
        ("/deployments/d1/scans", "scan-new", {"day": 3, "packages": []}, "k-ref-late-stale"),
        ("/advisories/A1/amendments", FEED, {"day": 5, "severity": 1}, "k-ref-amend-stale"),
    ]
    for path, token, body, key in refusals4:
        status = go(path, token, body, key)
        assert status in (404, 409), (path, key, status)
    return reqs


def check(url, reqs, label):
    for path, token, body, key, status, content in reqs:
        for variant in (body, dict(reversed(list(body.items())))):           # also with the keys the other way round
            s2, c2 = raw_post(url, path, token if token != T1 or "t1-new" not in label else token, variant, key)
            if s2 == 401:                                                     # a rotated token: use the new one
                tok = {T1: "t1-new", SCAN: "scan-new"}.get(token, token)
                s2, c2 = raw_post(url, path, tok, variant, key)
            assert (s2, c2) == (status, content), f"{label}: {path} {key}: {s2} {c2[:160]!r} != {status} {content[:160]!r}"


def test_replay_is_byte_for_byte_live_after_restart_after_import_and_after_both(image):  # noqa: F811
    box = Box(image, port=18437)
    try:
        box.wait()
        reqs = build(box.url)
        assert len(reqs) == 46
        check(box.url, reqs, "live")
        doc1 = httpx.get(box.url + "/_test/export", timeout=30).content
        box.kill9()
        box.start()
        check(box.url, reqs, "after kill -9")
        assert httpx.get(box.url + "/_test/export", timeout=30).content == doc1, "export changed by the restart"
        httpx.post(box.url + "/_test/reset", json={"teams": [], "deployments": [], "feed_token": "a", "scanner_token": "b",
                                                    "ops_token": "c"}, timeout=10).raise_for_status()
        r = httpx.post(box.url + "/_test/import", content=doc1, headers={"Content-Type": "application/json"}, timeout=30)
        assert r.status_code == 204
        check(box.url, reqs, "after import")
        assert httpx.get(box.url + "/_test/export", timeout=30).content == doc1, "re-export after import differs"
        box.kill9()
        box.start()
        check(box.url, reqs, "after import and restart")
    finally:
        box.stop()
