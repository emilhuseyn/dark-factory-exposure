"""The service's state and the events that change it.

Every accepted change is an event (a plain JSON object). `State.apply` is the only code that
mutates state; it is used both live and when the journal is replayed after a restart or an
import, so the two cannot drift apart. Events are applied without validation: the API
validates a request fully before it becomes an event.

A package is `(ecosystem, name)`. Events from a stage-1 journal carry no `ecosystem`; their
packages are `plain`.
"""
from __future__ import annotations

import bisect

from . import rules
from .versions import key


def package_of(row: dict) -> tuple[str, str]:
    return row.get("ecosystem", "plain"), row["package"]


class Exposure:
    __slots__ = ("advisory_id", "package", "version", "opened_day", "fix_by")

    def __init__(self, advisory_id, package, version, opened_day, fix_by):
        self.advisory_id, self.package, self.version = advisory_id, package, version
        self.opened_day, self.fix_by = opened_day, fix_by


class Advisory:
    __slots__ = ("advisory_id", "package", "ranges_json", "ranges", "severity", "likelihood",
                 "published_day", "exploited_day")

    def __init__(self, event):
        self.advisory_id, self.package = event["advisory_id"], package_of(event)
        ecosystem = self.package[0]
        self.ranges_json = [{"introduced": r["introduced"], "fixed": r["fixed"]}
                            for r in event["ranges"]]
        self.ranges = [(None if r["introduced"] is None else key(ecosystem, r["introduced"]),
                        None if r["fixed"] is None else key(ecosystem, r["fixed"]))
                       for r in event["ranges"]]
        self.severity, self.likelihood = event["severity"], event["likelihood"]
        self.published_day, self.exploited_day = event["day"], None

    def record(self) -> dict:
        return {"advisory_id": self.advisory_id, "ecosystem": self.package[0],
                "package": self.package[1], "ranges": [dict(r) for r in self.ranges_json],
                "severity": self.severity, "likelihood": self.likelihood,
                "published_day": self.published_day, "exploited_day": self.exploited_day}


class Deployment:
    __slots__ = ("deployment_id", "team_id", "criticality", "windows", "packages",
                 "last_scan_day", "open", "freezes", "open_ecosystems")

    def __init__(self, row):
        self.deployment_id, self.team_id = row["deployment_id"], row["team_id"]
        self.criticality, self.windows = row["criticality"], list(row["windows"])
        self.packages: dict[tuple, str] = {}        # (ecosystem, name) -> running version text
        self.last_scan_day = None
        self.open: dict[str, Exposure] = {}         # advisory id -> open exposure
        self.freezes: list[tuple[int, int]] = []    # (from, until), inclusive
        self.open_ecosystems: dict[str, int] = {}   # ecosystem -> open exposures in it

    def opened(self, e: Exposure) -> None:
        self.open[e.advisory_id] = e
        self.open_ecosystems[e.package[0]] = self.open_ecosystems.get(e.package[0], 0) + 1

    def closed(self, advisory_id: str) -> None:
        ecosystem = self.open.pop(advisory_id).package[0]
        self.open_ecosystems[ecosystem] -= 1

    def frozen(self, day: int) -> bool:
        return any(start <= day <= until for start, until in self.freezes)

    def record(self) -> dict:
        return {"deployment_id": self.deployment_id, "team_id": self.team_id,
                "criticality": self.criticality, "windows": list(self.windows),
                "packages": [{"ecosystem": p[0], "package": p[1], "version": self.packages[p]}
                             for p in sorted(self.packages)],
                "last_scan_day": self.last_scan_day}


def exposure_record(dep: Deployment, e: Exposure, advisory: Advisory, day: int) -> dict:
    return {"deployment_id": dep.deployment_id, "advisory_id": e.advisory_id,
            "ecosystem": e.package[0], "package": e.package[1], "version": e.version,
            "opened_day": e.opened_day, "fix_by": e.fix_by,
            "exploited": advisory.exploited_day is not None, "overdue": day > e.fix_by}


class State:  # pylint: disable=too-many-instance-attributes
    def __init__(self):
        self.callers: dict[str, str] = {}       # token -> caller ("ops", "feed", "scanner", "team:<id>")
        self.held: set[str] = set()             # every token any caller holds or has held
        self.teams: set[str] = set()
        self.deployments: dict[str, Deployment] = {}
        self.releases: dict[tuple, list] = {}   # package -> sorted version keys
        self.release_text: dict[tuple, dict] = {}    # package -> version key -> text as released
        self.yanked: dict[tuple, set] = {}      # package -> yanked version keys
        self.advisories: dict[str, Advisory] = {}
        self.by_package: dict[tuple, list[str]] = {}     # package -> advisory ids
        self.running: dict[tuple, set[str]] = {}         # package -> deployments running it
        self.plans: dict[int, dict] = {}
        self.day = 0                                     # highest accepted day
        self.keys: dict[str, dict[str, tuple]] = {}      # caller -> key -> recorded response

    # ---- reading -----------------------------------------------------------------------

    def released(self, package: tuple, version_key) -> str | None:
        """The text a version was released as, or None when it has not been released."""
        return self.release_text.get(package, {}).get(version_key)

    def targets(self, package: tuple) -> list:
        """The released, not yanked version keys of `package`, oldest first."""
        gone = self.yanked.get(package)
        found = self.releases.get(package, [])
        return [v for v in found if v not in gone] if gone else found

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
        package, text = package_of(event), event["version"]
        v = key(package[0], text)
        bisect.insort(self.releases.setdefault(package, []), v)
        self.release_text.setdefault(package, {})[v] = text
        return {"release": {"ecosystem": package[0], "package": package[1], "version": text,
                            "day": event["day"]}}

    def _yank(self, event):
        package, text = package_of(event), event["version"]
        self.yanked.setdefault(package, set()).add(key(package[0], text))
        return {"yank": {"ecosystem": package[0], "package": package[1], "version": text,
                         "day": event["day"]}}

    def _advisory(self, event):
        adv = Advisory(event)
        self.advisories[adv.advisory_id] = adv
        self.by_package.setdefault(adv.package, []).append(adv.advisory_id)
        for dep_id in sorted(self.running.get(adv.package, ())):
            dep = self.deployments[dep_id]
            running = dep.packages[adv.package]
            if rules.inside(key(adv.package[0], running), adv.ranges):
                dep.opened(Exposure(adv.advisory_id, adv.package, running, event["day"],
                                    rules.fix_by(event["day"], adv.severity)))
        return {"advisory": adv.record()}

    def _exploited(self, event):
        adv = self.advisories[event["advisory_id"]]
        adv.exploited_day = event["day"]
        return {"advisory": adv.record()}

    def _scan(self, event):
        dep, day = self.deployments[event["deployment_id"]], event["day"]
        for package in dep.packages:
            self.running[package].discard(dep.deployment_id)
        dep.packages = {package_of(row): row["version"] for row in event["packages"]}
        dep.last_scan_day = day
        holding = {}
        for package, text in dep.packages.items():
            self.running.setdefault(package, set()).add(dep.deployment_id)
            v = key(package[0], text)
            for advisory_id in self.by_package.get(package, ()):
                if rules.inside(v, self.advisories[advisory_id].ranges):
                    holding[advisory_id] = (package, text)
        for advisory_id in [a for a in dep.open if a not in holding]:
            dep.closed(advisory_id)
        for advisory_id, (package, text) in holding.items():
            e = dep.open.get(advisory_id)
            if e is None:
                dep.opened(Exposure(advisory_id, package, text, day,
                                    rules.fix_by(day, self.advisories[advisory_id].severity)))
            else:
                e.version = text          # the same exposure, perhaps written another way
        return {"deployment": dep.record()}

    def _change(self, event):
        dep = self.deployments[event["deployment_id"]]
        if "criticality" in event:
            dep.criticality = event["criticality"]
        if "windows" in event:
            dep.windows = list(event["windows"])
        return {"deployment": dep.record()}

    def _freeze(self, event):
        dep = self.deployments[event["deployment_id"]]
        dep.freezes.append((event["from"], event["until"]))
        return {"freeze": {"deployment_id": dep.deployment_id, "from": event["from"],
                           "until": event["until"], "day": event["day"]}}

    def _plan(self, event):
        plan = {"day": event["day"], "slots": event["slots"],
                "upgrades": [dict(u) for u in event["upgrades"]]}
        self.plans[event["day"]] = plan
        return {"plan": plan}
