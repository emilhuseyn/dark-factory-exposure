"""Black-box helpers for the stage-1 acceptance checks.

Everything here talks HTTP to the service at EXPOSURE_URL (default http://127.0.0.1:8080).
Nothing here imports or reads the service's source.
"""
from __future__ import annotations

import copy
import os
import re
import uuid

import httpx

BASE = os.environ.get("EXPOSURE_URL", "http://127.0.0.1:8080").rstrip("/")
AUTO = object()          # "make a fresh Idempotency-Key"

FEED, SCAN, OPS = "tok-feed-0", "tok-scan-0", "tok-ops-0"
T1, T2 = "tok-team-t1", "tok-team-t2"

DEFAULT_FLEET = {
    "teams": [{"team_id": "t1", "token": T1}, {"team_id": "t2", "token": T2}],
    "deployments": [
        {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3]},
        {"deployment_id": "d2", "team_id": "t1", "criticality": 2, "windows": [0, 1, 2, 3, 4, 5, 6]},
        {"deployment_id": "d3", "team_id": "t2", "criticality": 5, "windows": [4]},
        {"deployment_id": "d10", "team_id": "t2", "criticality": 1, "windows": [0, 1, 2, 3, 4, 5, 6]},
    ],
    "feed_token": FEED, "scanner_token": SCAN, "ops_token": OPS,
}


def fleet(**over) -> dict:
    body = copy.deepcopy(DEFAULT_FLEET)
    body.update(over)
    return body


VERSION_RE = re.compile(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})")


def V(text: str) -> tuple[int, int, int]:
    m = VERSION_RE.fullmatch(text)
    assert m, text
    return tuple(int(x) for x in m.groups())


def inside(v: str, ranges: list[dict]) -> bool:
    at = V(v)
    return any((r["introduced"] is None or at >= V(r["introduced"]))
               and (r["fixed"] is None or at < V(r["fixed"])) for r in ranges)


def rng(introduced, fixed) -> dict:
    return {"introduced": introduced, "fixed": fixed}


def fix_by(opened: int, severity: int) -> int:
    for floor, days in ((90, 7), (70, 30), (40, 90), (0, 180)):
        if severity >= floor:
            return opened + days
    raise AssertionError


class R:
    """A response: status, parsed JSON (or None), text, latency."""

    def __init__(self, resp: httpx.Response, elapsed: float):
        self.status = resp.status_code
        self.text = resp.text
        self.headers = resp.headers
        self.elapsed = elapsed
        try:
            self.json = resp.json()
        except ValueError:
            self.json = None

    def __repr__(self) -> str:
        return f"<R {self.status} {self.text[:300]}>"

    @property
    def code(self):
        j = self.json
        if isinstance(j, dict) and isinstance(j.get("error"), dict):
            return j["error"].get("code")
        return None

    def expect(self, status: int, code: str | None = None):
        assert self.status == status, f"expected {status}, got {self.status}: {self.text[:400]}"
        if status >= 400:
            self.envelope()
        if code is not None:
            assert self.code == code, f"expected error code {code}, got {self.text[:400]}"
        return self.json

    def envelope(self) -> None:
        j = self.json
        assert isinstance(j, dict) and set(j) == {"error"} and isinstance(j["error"], dict), \
            f"not an error envelope: {self.text[:300]}"
        assert isinstance(j["error"].get("code"), str) and j["error"]["code"], self.text[:300]
        assert isinstance(j["error"].get("message"), str), self.text[:300]


class Svc:
    def __init__(self, base: str = BASE, timeout: float = 15.0):
        self.base = base
        self.c = httpx.Client(base_url=base, timeout=timeout)

    def close(self) -> None:
        self.c.close()

    def call(self, method: str, path: str, token=None, body=None, key=AUTO, params=None,
             headers=None, content: bytes | None = None) -> R:
        h = {}
        if token is not None:
            h["Authorization"] = f"Bearer {token}"
        if method == "POST" and key is not None and not path.startswith("/_test/"):
            h["Idempotency-Key"] = uuid.uuid4().hex if key is AUTO else key
        if content is not None:
            h["Content-Type"] = "application/json"
        h.update(headers or {})
        import time
        t = time.monotonic()
        if content is not None:
            resp = self.c.request(method, path, headers=h, content=content, params=params)
        elif body is not None or method == "POST":
            resp = self.c.request(method, path, headers=h, json=body, params=params)
        else:
            resp = self.c.request(method, path, headers=h, params=params)
        return R(resp, time.monotonic() - t)

    # ---- raw endpoints -------------------------------------------------------------------
    def reset(self, body=None) -> R:
        return self.call("POST", "/_test/reset", body=fleet() if body is None else body)

    def export(self) -> R:
        return self.call("GET", "/_test/export")

    def import_(self, doc) -> R:
        return self.call("POST", "/_test/import", body=doc)

    def release(self, package, version, day=0, token=FEED, key=AUTO, **extra) -> R:
        return self.call("POST", "/releases", token, {"package": package, "version": version,
                                                      "day": day, **extra}, key=key)

    def advisory(self, advisory_id, package, ranges, severity=50, likelihood=10, day=0,
                 token=FEED, key=AUTO, **extra) -> R:
        return self.call("POST", "/advisories", token, {
            "advisory_id": advisory_id, "package": package, "ranges": ranges,
            "severity": severity, "likelihood": likelihood, "day": day, **extra}, key=key)

    def exploit(self, advisory_id, day, token=FEED, key=AUTO, **extra) -> R:
        return self.call("POST", f"/advisories/{advisory_id}/exploited", token,
                         {"day": day, **extra}, key=key)

    def scan(self, dep, packages, day=0, token=SCAN, key=AUTO, **extra) -> R:
        if isinstance(packages, dict):
            packages = [{"package": k, "version": v} for k, v in packages.items()]
        return self.call("POST", f"/deployments/{dep}/scans", token,
                         {"day": day, "packages": packages, **extra}, key=key)

    def change(self, dep, day, token=OPS, key=AUTO, **fields) -> R:
        return self.call("POST", f"/deployments/{dep}/changes", token, {"day": day, **fields},
                         key=key)

    def plan(self, day, slots, token=OPS, key=AUTO, **extra) -> R:
        return self.call("POST", "/plans", token, {"day": day, "slots": slots, **extra}, key=key)

    def tokens(self, day, caller=OPS, key=AUTO, **fields) -> R:
        """`token` in fields is the NEW token; `caller` is who asks (ops)."""
        return self.call("POST", "/tokens", caller, {"day": day, **fields}, key=key)

    def exposures(self, token=OPS, **params) -> R:
        return self.call("GET", "/exposures", token, params=params or None)

    def all_exposures(self, token=OPS, **params) -> list[dict]:
        out, after = [], None
        while True:
            q = {"limit": 500, **params}
            if after:
                q["after"] = after
            j = self.exposures(token, **q).expect(200)
            out += j["exposures"]
            if not j["has_more"]:
                return out
            last = j["exposures"][-1]
            after = f"{last['deployment_id']}/{last['advisory_id']}"

    def deployment(self, dep, token=OPS) -> R:
        return self.call("GET", f"/deployments/{dep}", token)

    def summary(self, token=OPS) -> R:
        return self.call("GET", "/summary", token)

    def get_advisory(self, advisory_id, token=OPS) -> R:
        return self.call("GET", f"/advisories/{advisory_id}", token)

    # ---- conveniences --------------------------------------------------------------------
    def packages(self, dep) -> dict:
        d = self.deployment(dep).expect(200)["deployment"]
        return {p["package"]: p["version"] for p in d["packages"]}

    def highest_day(self) -> int:
        return self.summary().expect(200)["day"]

    def exposure_map(self, **params) -> dict:
        return {(e["deployment_id"], e["advisory_id"]): e for e in self.all_exposures(**params)}


def exp(dep, adv, pkg, version, opened, due, exploited=False, overdue=False) -> dict:
    return {"deployment_id": dep, "advisory_id": adv, "package": pkg, "version": version,
            "opened_day": opened, "fix_by": due, "exploited": exploited, "overdue": overdue}


def subset(got: dict, want: dict) -> None:
    """Every field of `want` is in `got` with the same value (types matter: 1 != True)."""
    for k, v in want.items():
        assert k in got, f"missing field {k!r} in {got}"
        assert got[k] == v and type(got[k]) is type(v), f"{k}: got {got[k]!r} want {v!r} in {got}"


def check_rules(plan: dict, day: int, slots: int, windows: dict, running: dict, releases: dict,
                exposures: list) -> None:
    """Rules 3 and 4 of spec §1, from my own account of the world.
    windows: dep -> list; running: dep -> {pkg: ver}; releases: pkg -> set of versions;
    exposures: [(dep, pkg, running_version, ranges)]."""
    ups = plan["upgrades"]
    assert isinstance(ups, list)
    assert plan["day"] == day and plan["slots"] == slots
    assert len(ups) <= slots, f"{len(ups)} upgrades for {slots} slots"
    seen = set()
    for u in ups:
        d, p, v = u["deployment_id"], u["package"], u["version"]
        assert d in windows, f"unknown deployment {d}"
        assert day % 7 in windows[d], f"{d} windows {windows[d]} exclude day {day}"
        assert p in running[d], f"{d} does not run {p}"
        assert v in releases.get(p, ()), f"{p} {v} not released"
        assert V(v) > V(running[d][p]), f"{p} {v} not newer than {running[d][p]}"
        assert (d, p) not in seen, f"{d} {p} twice"
        seen.add((d, p))
    if len(ups) < slots:
        for d, p, ver, ranges in exposures:
            if day % 7 in windows[d] and (d, p) not in seen:
                closers = [v for v in releases.get(p, ()) if V(v) > V(ver) and not inside(v, ranges)]
                assert not closers, (f"{len(ups)} < {slots} upgrades yet {d} {p} {ver} could "
                                     f"move to {closers}")


# ---- stage 2 ----------------------------------------------------------------------------------

def _yank(self, package, version, day, ecosystem=None, token=FEED, key=AUTO, **extra) -> R:
    body = {"package": package, "version": version, "day": day, **extra}
    if ecosystem is not None:
        body["ecosystem"] = ecosystem
    return self.call("POST", "/yanks", token, body, key=key)


def _freeze(self, deployment_id, start, until, day, token=OPS, key=AUTO, **extra) -> R:
    return self.call("POST", "/freezes", token, {"deployment_id": deployment_id, "from": start,
                                                   "until": until, "day": day, **extra}, key=key)


def _scan_items(self, dep, items, day=0, token=SCAN, key=AUTO, **extra) -> R:
    """items: (ecosystem, package, version); ecosystem None leaves the field out."""
    pk = []
    for eco, pkg, ver in items:
        e = {"package": pkg, "version": ver}
        if eco is not None:
            e["ecosystem"] = eco
        pk.append(e)
    return self.call("POST", f"/deployments/{dep}/scans", token, {"day": day, "packages": pk, **extra}, key=key)


def _pkg_list(self, dep, token=OPS) -> list:
    d = self.deployment(dep, token).expect(200)["deployment"]
    return [(p["ecosystem"], p["package"], p["version"]) for p in d["packages"]]


def _rel(self, eco, package, version, day=0, **kw) -> R:
    return self.release(package, version, day, ecosystem=eco, **kw)


def _adv(self, advisory_id, eco, package, ranges, severity=50, likelihood=10, day=0, **kw) -> R:
    return self.advisory(advisory_id, package, ranges, severity, likelihood, day, ecosystem=eco, **kw)


Svc.yank = _yank
Svc.freeze = _freeze
Svc.scan_items = _scan_items
Svc.pkg_list = _pkg_list
Svc.rel = _rel
Svc.adv = _adv


def check_rules2(plan: dict, day: int, slots: int, windows: dict, running: dict, releases: dict,
                 exposures: list, frozen: dict | None = None, yanked: set | None = None) -> int:
    """Rules 3 and 4 of stage 2, from my own account of the world; returns the slots used.
    windows: dep -> list; running: dep -> {(eco, pkg): ver}; releases: (eco, pkg) -> [versions];
    exposures: [(dep, (eco, pkg), running_version, ranges)];
    frozen: dep -> [(from, until)]; yanked: {(eco, pkg, key)}."""
    import vers
    frozen = frozen or {}
    yanked = yanked or set()
    ups = plan["upgrades"]
    assert plan["day"] == day and plan["slots"] == slots
    seen, groups, plain_slots = set(), set(), 0
    for u in ups:
        d, eco, p, v = u["deployment_id"], u["ecosystem"], u["package"], u["version"]
        assert d in windows, f"unknown deployment {d}"
        assert day % 7 in windows[d], f"{d} windows {windows[d]} exclude day {day}"
        assert not any(a <= day <= b for a, b in frozen.get(d, ())), f"{d} is frozen on {day}"
        assert (eco, p) in running[d], f"{d} does not run {eco} {p}"
        rel = [r for r in releases.get((eco, p), ()) if vers.same(eco, r, v)]
        assert rel, f"{eco} {p} {v} not released"
        assert (eco, p, vers.key(eco, v)) not in yanked, f"{eco} {p} {v} is yanked"
        assert vers.older(eco, running[d][(eco, p)], v), f"{eco} {p} {v} not newer than {running[d][(eco, p)]}"
        assert (d, eco, p) not in seen, f"{d} {eco} {p} twice"
        seen.add((d, eco, p))
        if eco == "plain":
            plain_slots += 1
        else:
            groups.add((eco, p, vers.key(eco, v)))
    used = plain_slots + len(groups)
    assert used <= slots, f"{used} slots used of {slots}"
    if used < slots:
        for d, (eco, p), ver, ranges in exposures:
            if day % 7 in windows[d] and not any(a <= day <= b for a, b in frozen.get(d, ())) \
                    and (d, eco, p) not in seen:
                closers = [r for r in releases.get((eco, p), ())
                           if vers.older(eco, ver, r) and not vers.inside(eco, r, ranges)
                           and (eco, p, vers.key(eco, r)) not in yanked]
                assert not closers, f"{used} < {slots} slots used yet {d} {eco} {p} {ver} could move to {closers}"
    return used
