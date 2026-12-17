"""The service's state and the events that change it.

Every accepted change is an event (a plain JSON object). `State.apply` is the only code that
mutates state; it is used both live and when the journal is replayed after a restart or an
import, so the two cannot drift apart. Events are applied without validation: the API
validates a request fully before it becomes an event.

A package is `(ecosystem, name)`. Events from a stage-1 journal carry no `ecosystem`; their
packages are `plain`. Releases from a stage-1 or stage-2 journal carry no `requires`; they
require nothing.

The past (stage 3, "Reading the past"): every exposure ever opened is kept with the days it
was open and how its `version` and `via` changed; every deployment keeps its scans and its
changes by day. A read as of day `d` picks what stood at the end of that day. Days only grow,
so the end of a day before the highest accepted one never changes again.
"""
from __future__ import annotations

import bisect

from . import rules
from .versions import key


def package_of(row: dict) -> tuple[str, str]:
    return row.get("ecosystem", "plain"), row["package"]


def at(history: list, day: int):
    """The value of `history`, [(day, value)] in day order, at the end of `day` (None before)."""
    i = bisect.bisect_right(history, day, key=lambda h: h[0])
    return history[i - 1][1] if i else None


def record_change(history: list, day: int, value) -> None:
    """Note that from `day` on the value is `value` (a later change on the same day wins)."""
    if history and history[-1][0] == day:
        history[-1] = (day, value)
    elif not history or history[-1][1] != value:
        history.append((day, value))


class Exposure:
    """One exposure, from the day it opened to the day it closed (None while open)."""
    __slots__ = ("advisory_id", "package", "version", "opened_day", "fix_by", "closed_day",
                 "shown")

    def __init__(self, advisory_id, package, version, opened_day, fix_by):
        self.advisory_id, self.package, self.version = advisory_id, package, version
        self.opened_day, self.fix_by = opened_day, fix_by
        self.closed_day = None
        self.shown: list = []          # [(day, (version, via))]: as it was shown on each day

    def open_at(self, day: int) -> bool:
        return self.opened_day <= day and (self.closed_day is None or self.closed_day > day)


class Advisory:
    __slots__ = ("advisory_id", "package", "ranges_json", "ranges", "severity", "likelihood",
                 "published_day", "exploited_day")

    def __init__(self, event):
        self.advisory_id, self.package = event["advisory_id"], package_of(event)
        ecosystem = self.package[0]
        self.ranges_json = [{"introduced": r["introduced"], "fixed": r["fixed"]}
                            for r in event["ranges"]]
        self.ranges = [parse_range(ecosystem, r) for r in event["ranges"]]
        self.severity, self.likelihood = event["severity"], event["likelihood"]
        self.published_day, self.exploited_day = event["day"], None

    def exploited_at(self, day: int) -> bool:
        return self.exploited_day is not None and self.exploited_day <= day

    def record(self) -> dict:
        return {"advisory_id": self.advisory_id, "ecosystem": self.package[0],
                "package": self.package[1], "ranges": [dict(r) for r in self.ranges_json],
                "severity": self.severity, "likelihood": self.likelihood,
                "published_day": self.published_day, "exploited_day": self.exploited_day}


def parse_range(ecosystem: str, r: dict) -> tuple:
    return (None if r["introduced"] is None else key(ecosystem, r["introduced"]),
            None if r["fixed"] is None else key(ecosystem, r["fixed"]))


class Deployment:
    __slots__ = ("deployment_id", "team_id", "criticality", "windows", "packages",
                 "last_scan_day", "open", "freezes", "open_ecosystems", "via", "exposures",
                 "settings", "scans", "parsed")

    def __init__(self, row):
        self.deployment_id, self.team_id = row["deployment_id"], row["team_id"]
        self.criticality, self.windows = row["criticality"], list(row["windows"])
        self.packages: dict[tuple, str] = {}        # (ecosystem, name) -> running version text
        self.last_scan_day = None
        self.open: dict[str, Exposure] = {}         # advisory id -> open exposure
        self.freezes: list[tuple[int, int]] = []    # (from, until), inclusive
        self.open_ecosystems: dict[str, int] = {}   # ecosystem -> open exposures in it
        self.via: dict[tuple, list] = {}            # package -> top-level packages reaching it
        self.exposures: list[Exposure] = []         # every exposure it ever had, oldest first
        self.settings = [(0, (self.criticality, tuple(self.windows)))]   # [(day, (c, w))]
        self.scans: list = []                       # [(day, packages)]
        self.parsed: dict[tuple, tuple] = {}        # package -> (version text, version key)

    def frozen(self, day: int) -> bool:
        return any(start <= day <= until for start, until in self.freezes)

    def opened(self, e: Exposure) -> None:
        self.open[e.advisory_id] = e
        self.exposures.append(e)
        self.open_ecosystems[e.package[0]] = self.open_ecosystems.get(e.package[0], 0) + 1

    def closed(self, advisory_id: str, day: int) -> None:
        e = self.open.pop(advisory_id)
        e.closed_day = day
        self.open_ecosystems[e.package[0]] -= 1

    def criticality_at(self, day: int) -> int:
        return at(self.settings, day)[0]

    def record(self) -> dict:
        return self._record(self.criticality, self.windows, self.packages, self.last_scan_day)

    def record_at(self, day: int) -> dict:
        criticality, windows = at(self.settings, day)
        scan = bisect.bisect_right(self.scans, day, key=lambda s: s[0])
        packages, last = (self.scans[scan - 1][1], self.scans[scan - 1][0]) if scan else ({}, None)
        return self._record(criticality, list(windows), packages, last)

    def _record(self, criticality, windows, packages, last_scan_day) -> dict:
        return {"deployment_id": self.deployment_id, "team_id": self.team_id,
                "criticality": criticality, "windows": list(windows),
                "packages": [{"ecosystem": p[0], "package": p[1], "version": packages[p]}
                             for p in sorted(packages)],
                "last_scan_day": last_scan_day}


class Answer:
    """A scan's answer, the deployment as the scan left it, made into a body only when it is
    sent or asked for again (a journal replay makes thousands that are never asked for)."""
    __slots__ = ("dep", "criticality", "windows", "packages", "last_scan_day")

    def __init__(self, dep, criticality, windows, packages, last_scan_day):
        self.dep, self.criticality, self.windows = dep, criticality, windows
        self.packages, self.last_scan_day = packages, last_scan_day

    def build(self) -> dict:
        return {"deployment": self.dep._record(  # pylint: disable=protected-access
            self.criticality, self.windows, self.packages, self.last_scan_day)}


def exposure_row(dep: Deployment, e: Exposure, adv: Advisory, version: str, via: list,
                 day: int) -> dict:
    return {"deployment_id": dep.deployment_id, "advisory_id": e.advisory_id,
            "ecosystem": e.package[0], "package": e.package[1], "version": version,
            "via": list(via), "opened_day": e.opened_day, "fix_by": e.fix_by,
            "exploited": adv.exploited_at(day), "overdue": day > e.fix_by}


class State:  # pylint: disable=too-many-instance-attributes,too-many-public-methods
    def __init__(self):
        self.callers: dict[str, str] = {}       # token -> "ops", "feed", "scanner", "team:<id>"
        self.held: set[str] = set()             # every token any caller holds or has held
        self.teams: set[str] = set()
        self.deployments: dict[str, Deployment] = {}
        self.releases: dict[tuple, list] = {}   # package -> sorted version keys
        self.release_text: dict[tuple, dict] = {}    # package -> version key -> text as released
        self.requires: dict[tuple, dict] = {}   # package -> version key -> [(package, range keys)]
        self.requires_json: dict[tuple, dict] = {}   # package -> version key -> requires as given
        self.yanked: dict[tuple, set] = {}      # package -> yanked version keys
        self.advisories: dict[str, Advisory] = {}
        self.by_package: dict[tuple, list[str]] = {}     # package -> advisory ids
        self.running: dict[tuple, set[str]] = {}         # package -> deployments running it
        self.plans: dict[int, dict] = {}
        self.day = 0                                     # highest accepted day
        self.as_of_floor = 0          # reads of the past start here (after an older import)
        self.keys: dict[str, dict[str, tuple]] = {}      # caller -> key -> recorded response
        self.summaries: dict[int, dict] = {}             # day -> summary as of its end (final)
        self._containing: dict[tuple, tuple] = {}        # see `containing`

    # ---- reading -----------------------------------------------------------------------

    def released(self, package: tuple, version_key) -> str | None:
        """The text a version was released as, or None when it has not been released."""
        return self.release_text.get(package, {}).get(version_key)

    def targets(self, package: tuple) -> list:
        """The released, not yanked version keys of `package`, oldest first."""
        gone = self.yanked.get(package)
        found = self.releases.get(package, [])
        return [v for v in found if v not in gone] if gone else found

    def needs(self, package: tuple, version_key) -> list:
        """What the release of `package` at `version_key` requires: [(package, range keys)]."""
        return self.requires.get(package, {}).get(version_key, ())

    def exposure_now(self, dep: Deployment, e: Exposure) -> dict:
        return exposure_row(dep, e, self.advisories[e.advisory_id], e.version,
                            dep.via.get(e.package, ()), self.day)

    def exposure_then(self, dep: Deployment, e: Exposure, day: int) -> dict:
        version, via = at(e.shown, day)
        return exposure_row(dep, e, self.advisories[e.advisory_id], version, via, day)

    def open_then(self, dep: Deployment, day: int) -> dict[str, Exposure]:
        """The exposures `dep` had open at the end of `day`, by advisory id."""
        return {e.advisory_id: e for e in dep.exposures if e.open_at(day)}

    def summary(self, day: int | None = None) -> dict:
        """The fleet as of the highest accepted day, or as of the end of an earlier `day`."""
        if day is None or day >= self.day:
            return self._summary(self.day, ((dep, dep.open.values(), dep.criticality)
                                            for dep in self.deployments.values()))
        found = self.summaries.get(day)
        if found is None:
            found = self._summary(day, ((dep, self.open_then(dep, day).values(),
                                         dep.criticality_at(day))
                                        for dep in self.deployments.values()))
            self.summaries[day] = found
        return dict(found)

    def _summary(self, day: int, fleet) -> dict:
        count, overdue, exploited, risk = 0, 0, 0, 0
        for _, exposures, criticality in fleet:
            for e in exposures:
                adv = self.advisories[e.advisory_id]
                count += 1
                overdue += day > e.fix_by
                exploited += adv.exploited_at(day)
                risk += rules.weight(criticality, adv.severity, adv.exploited_day, day, e.fix_by)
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
        requires = event.get("requires", [])
        self.requires_json.setdefault(package, {})[v] = requires
        self.requires.setdefault(package, {})[v] = [
            ((package[0], r["package"]), parse_range(package[0], r["range"])) for r in requires]
        return {"release": {"ecosystem": package[0], "package": package[1], "version": text,
                            "day": event["day"],
                            "requires": [{"package": r["package"],
                                          "range": {"introduced": r["range"]["introduced"],
                                                    "fixed": r["range"]["fixed"]}}
                                         for r in requires]}}

    def _yank(self, event):
        package, text = package_of(event), event["version"]
        self.yanked.setdefault(package, set()).add(key(package[0], text))
        return {"yank": {"ecosystem": package[0], "package": package[1], "version": text,
                         "day": event["day"]}}

    def _advisory(self, event):
        adv = Advisory(event)
        day = event["day"]
        self.advisories[adv.advisory_id] = adv
        self.by_package.setdefault(adv.package, []).append(adv.advisory_id)
        for dep_id in sorted(self.running.get(adv.package, ())):
            dep = self.deployments[dep_id]
            running = dep.packages[adv.package]
            if rules.inside(key(adv.package[0], running), adv.ranges):
                e = Exposure(adv.advisory_id, adv.package, running, day,
                             rules.fix_by(day, adv.severity))
                record_change(e.shown, day, (running, tuple(dep.via.get(adv.package, ()))))
                dep.opened(e)
        return {"advisory": adv.record()}

    def _exploited(self, event):
        adv = self.advisories[event["advisory_id"]]
        adv.exploited_day = event["day"]
        return {"advisory": adv.record()}

    def _scan(self, event):
        """A scan replaces what the deployment runs. Only the packages it changes (added,
        dropped, or at another version or spelling) can open or close exposures; `via` is
        worked out again only when the requirements between running packages change."""
        dep, day = self.deployments[event["deployment_id"]], event["day"]
        old = dep.packages
        if "packages" in event:            # the whole list (stage-1 and stage-2 journals)
            new = {package_of(row): row["version"] for row in event["packages"]}
        else:                              # what changed since the previous scan
            new = dict(old)
            for ecosystem, name in event["drop"]:
                del new[(ecosystem, name)]
            for ecosystem, name, text in event["set"]:
                new[(ecosystem, name)] = text
        dropped = [p for p in old if p not in new]
        changed = [p for p, text in new.items() if old.get(p) != text]
        parsed = dep.parsed
        structural = bool(dropped) or not old
        for p in dropped:
            self.running[p].discard(dep.deployment_id)
            del parsed[p]
        for p in changed:
            v = key(p[0], new[p])
            if p in parsed:
                structural = structural or self.required(p, parsed[p][1]) != self.required(p, v)
            else:
                structural = True
                self.running.setdefault(p, set()).add(dep.deployment_id)
            parsed[p] = (new[p], v)
        dep.packages = new
        dep.last_scan_day = day
        if dep.scans and dep.scans[-1][0] == day:      # the day's latest scan is what stood
            dep.scans[-1] = (day, new)
        else:
            dep.scans.append((day, new))
        if structural:
            dep.via = self.tops({p: kv[1] for p, kv in parsed.items()})
        touched = set(changed) | set(dropped)
        holding = {a: p for p in changed for a in self.containing(p, parsed[p][1])}
        for advisory_id in [a for a, e in dep.open.items()
                            if e.package in touched and a not in holding]:
            dep.closed(advisory_id, day)
        for advisory_id, package in holding.items():
            text = new[package]
            e = dep.open.get(advisory_id)
            if e is None:
                e = Exposure(advisory_id, package, text, day,
                             rules.fix_by(day, self.advisories[advisory_id].severity))
                dep.opened(e)
            else:
                e.version = text          # the same exposure, perhaps written another way
            record_change(e.shown, day, (text, tuple(dep.via.get(package, ()))))
        if structural:                     # `via` may have moved for the other exposures too
            for advisory_id, e in dep.open.items():
                if advisory_id not in holding:
                    record_change(e.shown, day, (e.version, tuple(dep.via.get(e.package, ()))))
        return Answer(dep, dep.criticality, tuple(dep.windows), new, day)

    def required(self, package: tuple, v) -> frozenset:
        """The packages the release of `package` at version key `v` requires (names only)."""
        return frozenset(d for d, _ in self.needs(package, v))

    def containing(self, package: tuple, v) -> tuple:
        """The advisories of `package` whose ranges hold version key `v` (remembered until the
        package gets another advisory; ranges never change)."""
        ids = self.by_package.get(package)
        if not ids:
            return ()
        found = self._containing.get((package, v))
        if found is None or found[0] != len(ids):
            found = (len(ids), tuple(a for a in ids
                                     if rules.inside(v, self.advisories[a].ranges)))
            self._containing[(package, v)] = found
        return found[1]

    def tops(self, running: dict) -> dict:
        """For each package `running` ({package: version key}) holds, the top-level packages
        that reach it by following requirements between running packages (stage 3), as sorted
        names. A package no top-level package reaches (a cycle) gets none."""
        edges = {}
        for p, v in running.items():
            found = [d for d, _ in self.needs(p, v) if d in running]
            if found:
                edges[p] = found
        required = {d for found in edges.values() for d in found}
        via: dict[tuple, set] = {p: set() for p in running}
        for top in running:
            if top in required:
                continue
            if top not in edges:               # requires nothing that runs: reaches itself
                via[top].add(top[1])
                continue
            seen, stack = set(), [top]
            while stack:
                p = stack.pop()
                if p not in seen:
                    seen.add(p)
                    via[p].add(top[1])
                    stack.extend(edges.get(p, ()))
        return {p: sorted(names) for p, names in via.items()}

    def _change(self, event):
        dep = self.deployments[event["deployment_id"]]
        if "criticality" in event:
            dep.criticality = event["criticality"]
        if "windows" in event:
            dep.windows = list(event["windows"])
        record_change(dep.settings, event["day"], (dep.criticality, tuple(dep.windows)))
        return {"deployment": dep.record()}

    def _freeze(self, event):
        dep = self.deployments[event["deployment_id"]]
        dep.freezes.append((event["from"], event["until"]))
        return {"freeze": {"deployment_id": dep.deployment_id, "from": event["from"],
                           "until": event["until"], "day": event["day"]}}

    def _floor(self, event):
        self.as_of_floor = event["day"]

    def _plan(self, event):
        # Answers are built in a fixed key order: a replayed event (journalled with sorted
        # keys) must render the same bytes as the live one.
        plan = {"day": event["day"], "slots": event["slots"],
                "upgrades": [{k: u[k] for k in ("deployment_id", "ecosystem", "package", "version")
                              if k in u} for u in event["upgrades"]]}
        self.plans[event["day"]] = plan
        return {"plan": plan}
