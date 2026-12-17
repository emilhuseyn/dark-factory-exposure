"""The service's state and the events that change it.

Every accepted change is an event (a plain JSON object). `State.apply` is the only code that
mutates state; it is used both live and when the journal is replayed after a restart or an
import, so the two cannot drift apart. Events are applied without validation: the API
validates a request fully before it becomes an event.
"""
from __future__ import annotations

import bisect

from . import rules


class Exposure:
    __slots__ = ("advisory_id", "package", "version", "opened_day", "fix_by")

    def __init__(self, advisory_id, package, version, opened_day, fix_by):
        self.advisory_id, self.package, self.version = advisory_id, package, version
        self.opened_day, self.fix_by = opened_day, fix_by


class Advisory:
    __slots__ = ("advisory_id", "package", "ranges_json", "ranges", "severity", "likelihood",
                 "published_day", "exploited_day")

    def __init__(self, event):
        self.advisory_id, self.package = event["advisory_id"], event["package"]
        self.ranges_json = [{"introduced": r["introduced"], "fixed": r["fixed"]}
                            for r in event["ranges"]]
        self.ranges = [(None if r["introduced"] is None else rules.parse_version(r["introduced"]),
                        None if r["fixed"] is None else rules.parse_version(r["fixed"]))
                       for r in event["ranges"]]
        self.severity, self.likelihood = event["severity"], event["likelihood"]
        self.published_day, self.exploited_day = event["day"], None

    def record(self) -> dict:
        return {"advisory_id": self.advisory_id, "package": self.package,
                "ranges": [dict(r) for r in self.ranges_json], "severity": self.severity,
                "likelihood": self.likelihood, "published_day": self.published_day,
                "exploited_day": self.exploited_day}


class Deployment:
    __slots__ = ("deployment_id", "team_id", "criticality", "windows", "packages",
                 "last_scan_day", "open")

    def __init__(self, row):
        self.deployment_id, self.team_id = row["deployment_id"], row["team_id"]
        self.criticality, self.windows = row["criticality"], list(row["windows"])
        self.packages: dict[str, str] = {}          # package -> running version text
        self.last_scan_day = None
        self.open: dict[str, Exposure] = {}         # advisory id -> open exposure

    def record(self) -> dict:
        return {"deployment_id": self.deployment_id, "team_id": self.team_id,
                "criticality": self.criticality, "windows": list(self.windows),
                "packages": [{"package": p, "version": self.packages[p]}
                             for p in sorted(self.packages)],
                "last_scan_day": self.last_scan_day}


def exposure_record(dep: Deployment, e: Exposure, advisory: Advisory, day: int) -> dict:
    return {"deployment_id": dep.deployment_id, "advisory_id": e.advisory_id,
            "package": e.package, "version": e.version, "opened_day": e.opened_day,
            "fix_by": e.fix_by, "exploited": advisory.exploited_day is not None,
            "overdue": day > e.fix_by}


class State:  # pylint: disable=too-many-instance-attributes
    def __init__(self):
        self.reset_body: dict | None = None
        self.callers: dict[str, str] = {}       # token -> caller ("ops", "feed", "scanner", "team:<id>")
        self.held: set[str] = set()             # every token any caller holds or has held
        self.teams: set[str] = set()
        self.deployments: dict[str, Deployment] = {}
        self.releases: dict[str, list] = {}     # package -> sorted parsed versions
        self.released: set[tuple[str, str]] = set()
        self.advisories: dict[str, Advisory] = {}
        self.by_package: dict[str, list[str]] = {}       # package -> advisory ids
        self.running: dict[str, set[str]] = {}           # package -> deployments running it
        self.plans: dict[int, dict] = {}
        self.day = 0                                     # highest accepted day
        self.keys: dict[str, dict[str, tuple]] = {}      # caller -> key -> recorded response
        self.revision = 0                                # bumps on every exposure change
        self._sorted: tuple[int, list] = (-1, [])

    # ---- reading -----------------------------------------------------------------------

    def sorted_exposures(self) -> list[tuple[str, str]]:
        """Every open exposure as (deployment_id, advisory_id), in spec §9 order."""
        if self._sorted[0] != self.revision:
            rows = [(d, a) for d, dep in self.deployments.items() for a in dep.open]
            rows.sort()
            self._sorted = (self.revision, rows)
        return self._sorted[1]

    def exposure_weight(self, dep: Deployment, e: Exposure, day: int) -> int:
        adv = self.advisories[e.advisory_id]
        return rules.weight(dep.criticality, adv.severity, adv.exploited_day, day, e.fix_by)

    def summary(self) -> dict:
        day, count, overdue, exploited, risk = self.day, 0, 0, 0, 0
        for dep in self.deployments.values():
            for e in dep.open.values():
                adv = self.advisories[e.advisory_id]
                count += 1
                overdue += day > e.fix_by
                exploited += adv.exploited_day is not None
                risk += rules.weight(dep.criticality, adv.severity, adv.exploited_day, day,
                                     e.fix_by)
        return {"day": day, "open_exposures": count, "overdue": overdue,
                "exploited_open": exploited, "risk": risk}

    # ---- changing ----------------------------------------------------------------------

    def apply(self, event: dict) -> dict | None:
        """Apply one event; returns the body of the response that accepted it."""
        kind = event["t"]
        if kind == "reset":
            self._reset(event["body"])
            return None
        self.day = max(self.day, event["day"])
        return getattr(self, "_" + kind)(event)

    def _reset(self, body):
        self.__init__()
        self.reset_body = body
        for team in body["teams"]:
            self.teams.add(team["team_id"])
            self.callers[team["token"]] = "team:" + team["team_id"]
        for role in ("feed", "scanner", "ops"):
            self.callers[body[role + "_token"]] = role
        self.held = set(self.callers)
        for row in body["deployments"]:
            self.deployments[row["deployment_id"]] = Deployment(row)

    def _token(self, event):
        caller = event["caller"]
        for token, who in list(self.callers.items()):
            if who == caller:
                del self.callers[token]
        self.callers[event["token"]] = caller
        self.held.add(event["token"])
        if caller.startswith("team:"):
            return {"token": {"team_id": caller[5:], "day": event["day"]}}
        return {"token": {"role": caller, "day": event["day"]}}

    def _release(self, event):
        package, text = event["package"], event["version"]
        bisect.insort(self.releases.setdefault(package, []), rules.parse_version(text))
        self.released.add((package, text))
        return {"release": {"package": package, "version": text, "day": event["day"]}}

    def _advisory(self, event):
        adv = Advisory(event)
        self.advisories[adv.advisory_id] = adv
        self.by_package.setdefault(adv.package, []).append(adv.advisory_id)
        for dep_id in sorted(self.running.get(adv.package, ())):
            dep = self.deployments[dep_id]
            running = dep.packages[adv.package]
            if rules.inside(rules.parse_version(running), adv.ranges):
                dep.open[adv.advisory_id] = Exposure(
                    adv.advisory_id, adv.package, running, event["day"],
                    rules.fix_by(event["day"], adv.severity))
                self.revision += 1
        return {"advisory": adv.record()}

    def _exploited(self, event):
        adv = self.advisories[event["advisory_id"]]
        adv.exploited_day = event["day"]
        return {"advisory": adv.record()}

    def _scan(self, event):
        dep, day = self.deployments[event["deployment_id"]], event["day"]
        for package in dep.packages:
            self.running[package].discard(dep.deployment_id)
        dep.packages = {row["package"]: row["version"] for row in event["packages"]}
        dep.last_scan_day = day
        holding = {}
        for package, text in dep.packages.items():
            self.running.setdefault(package, set()).add(dep.deployment_id)
            v = rules.parse_version(text)
            for advisory_id in self.by_package.get(package, ()):
                if rules.inside(v, self.advisories[advisory_id].ranges):
                    holding[advisory_id] = (package, text)
        for advisory_id in [a for a in dep.open if a not in holding]:
            del dep.open[advisory_id]
        for advisory_id, (package, text) in holding.items():
            e = dep.open.get(advisory_id)
            if e is None:
                dep.open[advisory_id] = Exposure(
                    advisory_id, package, text, day,
                    rules.fix_by(day, self.advisories[advisory_id].severity))
            else:
                e.version = text
        self.revision += 1
        return {"deployment": dep.record()}

    def _change(self, event):
        dep = self.deployments[event["deployment_id"]]
        if "criticality" in event:
            dep.criticality = event["criticality"]
        if "windows" in event:
            dep.windows = list(event["windows"])
        return {"deployment": dep.record()}

    def _plan(self, event):
        plan = {"day": event["day"], "slots": event["slots"],
                "upgrades": [dict(u) for u in event["upgrades"]]}
        self.plans[event["day"]] = plan
        return {"plan": plan}
