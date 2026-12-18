"""Stage 4 ledger X8 (and K2 durability): the own export carries amendments, withdrawals, late flags, late scans with
their acceptance order, acceptances and the `known` cut points, so its import keeps every read."""
from __future__ import annotations

import pytest

from helpers import FEED, OPS, SCAN, T1, T2, Svc, rng
from test_docker import box, image  # noqa: F401  (fixtures)
from test_moments import history_for_known


def timeline(s):
    """history_for_known plus a withdrawal, an acceptance, a late flag, a late scan after the cut and more days."""
    s.reset().expect(204)
    history_for_known(s)                                          # highest day 14
    s.advisory("A2", "libz", [rng(None, None)], 30, 100, 14).expect(201)
    s.release("libz", "1.3.0", 14).expect(201)
    s.scan("d2", {"libz": "1.0.0"}, 15).expect(200)
    s.accept("d2", "A2", 40, 16, token=T1).expect(201)
    s.withdraw("A2", 18).expect(200)
    s.scan("d3", {"libz": "1.1.0"}, 10).expect(200)               # a late scan, accepted on day 18
    s.scan("d1", {"libz": "1.3.0"}, 20).expect(200)
    s.release("tick", "1.0.2", 21).expect(201)
    return 21


def battery(s, top):
    out = {}
    for as_of in range(0, top + 1):
        for known in [None] + sorted({as_of, min(top, as_of + 3), 12, 14, top}):
            if known is not None and known < as_of:
                continue
            out[("ex", as_of, known)] = s.exposures_at(as_of, known)
            out[("sum", as_of, known)] = s.summary_at(as_of, known).json
        for dep in ("d1", "d2", "d3"):
            out[("dep", dep, as_of)] = s.call("GET", f"/deployments/{dep}", OPS, params={"as_of": as_of}).json
    out["team"] = s.exposures_at(14, 14, token=T1)
    out["advisories"] = [s.get_advisory(a).json for a in ("A1", "A2")]
    out["now"] = (s.all_exposures(), s.summary().json, [s.deployment(d).json for d in ("d1", "d2", "d3")])
    return out


def test_X8_export_import_keeps_every_read_including_known(svc):
    top = timeline(svc)
    before = battery(svc, top)
    doc = svc.export().expect(200)
    svc.reset().expect(204)
    svc.import_(doc).expect(204)
    assert battery(svc, top) == before
    doc2 = svc.export().expect(200)
    svc.reset().expect(204)
    svc.import_(doc2).expect(204)
    assert battery(svc, top) == before                           # an import of an import


def test_X8_the_cut_points_and_acceptance_order_come_back_with_new_history_on_top(svc):
    top = timeline(svc)
    doc = svc.export().expect(200)
    svc.reset().expect(204)
    svc.import_(doc).expect(204)
    # new requests after the import behave as they would have on the exporting service
    svc.scan("d1", {"libz": "1.0.0"}, 22).expect(200)
    svc.release("tick", "1.0.3", 25).expect(201)
    svc.scan("d10", {"libz": "1.0.0"}, 12).expect(200)             # a late scan accepted after the day-25 request
    # known=24 does not know it (the day-25 request came first); known=25 does, and it rewrites day 12
    assert "d10" not in {e["deployment_id"] for e in svc.exposures_at(12, 24)}
    assert "d10" in {e["deployment_id"] for e in svc.exposures_at(12, 25)}
    assert [e["opened_day"] for e in svc.exposures_at(12, 25) if e["deployment_id"] == "d10"] == [12]


def test_X8_K2_known_reads_survive_kill9_and_export_import_in_a_restarted_container(box):
    s = Svc(box.url, timeout=30)
    top = timeline(s)
    before = battery(s, top)
    doc = s.export().expect(200)
    s.close()
    box.kill9()
    box.start()
    s = Svc(box.url, timeout=30)
    assert battery(s, top) == before
    s.reset().expect(204)
    s.import_(doc).expect(204)
    s.close()
    box.kill9()
    box.start()
    s = Svc(box.url, timeout=30)
    assert battery(s, top) == before
    s.close()


def test_X8_known_reads_are_byte_stable_across_a_restart(box):
    import httpx
    s = Svc(box.url, timeout=30)
    top = timeline(s)
    urls = [("/exposures", {"as_of": a, "known": k, "limit": 500}) for a, k in ((5, 5), (5, 10), (6, 12), (13, 13), (12, 14))]
    urls += [("/summary", {"as_of": a, "known": k}) for a, k in ((5, 10), (6, 12), (13, 12), (13, 13))]
    h = {"Authorization": f"Bearer {OPS}"}
    first = [httpx.get(box.url + p, params=q, headers=h, timeout=10).content for p, q in urls]
    s.close()
    box.kill9()
    box.start()
    again = [httpx.get(box.url + p, params=q, headers=h, timeout=10).content for p, q in urls]
    assert again == first
