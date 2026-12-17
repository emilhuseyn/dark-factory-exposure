"""The service's state and the events that change it.

Every accepted change is an event (a plain JSON object). `State.apply` is the only code that
mutates state; it is used both live and when the journal is replayed after a restart or an
import, so the two cannot drift apart. Events are applied without validation: the API
validates a request fully before it becomes an event.

A package is `(ecosystem, name)`. Events from a stage-1 journal carry no `ecosystem`; their
packages are `plain`. Releases from a stage-1 or stage-2 journal carry no `requires`; they
require nothing.

Moments (stage 4, "Exposures over time"). Every accepted event gets the next sequence number
`seq`; a moment is `(day, seq)`, so requests order by day and then by acceptance. Publications,
amendments and withdrawals of advisories are moments of the advisory (its `revisions`); scans
are moments of a deployment. A deployment's exposures are worked out moment by moment:
`_run` (a scan moment) and `_advise` (an advisory moment) are the only code that opens or
closes one. A scan dated before the highest accepted day is a late scan: the deployment is
wound back to the end of the day before it (`_rewrite`) and its moments from that day on are
applied again, in order, with each advisory's ranges as they were at each moment.

The past (stage 3, "Reading the past"): every exposure is kept with the days it was open and
how its `version` and `via` changed. A read as of day `d` picks the exposures open at the end
of that day.

What was known ("Reading what was known"): an exposure record is never changed for a day once
a later day has begun, except by a late scan, and a late scan replaces the records it changes
instead of editing them. Each record carries the `seq` that made it (`known_from`) and the
`seq` that replaced it (`known_until`). The cut of day `k` (`cut`) is the `seq` of the first
accepted event with a day after `k`; the service as it knew things at the end of day `k` holds
exactly the records made before that cut and not replaced before it. Late exploit flags carry their `seq`
too; every other change is dated at least the highest day when it is accepted, so it cannot
touch a day already cut.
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
        history.pop()
    if not history or history[-1][1] != value:
        history.append((day, value))


class Exposure:
    """One exposure, from the day it opened to the day it closed (None while open), and the
    sequence numbers between which this record is what the service knows of it."""
    __slots__ = ("advisory_id", "package", "version", "opened_day", "closed_day", "shown",
                 "known_from", "known_until")

    def __init__(self, advisory_id, package, version, opened_day, seq):
        self.advisory_id, self.package, self.version = advisory_id, package, version
        self.opened_day = opened_day
        self.closed_day = None
        self.shown: list = []          # [(day, (version, via))]: as it was shown on each day
        self.known_from, self.known_until = seq, None

    def open_at(self, day: int) -> bool:
        return self.opened_day <= day and (self.closed_day is None or self.closed_day > day)

    def known_at(self, cut: int) -> bool:
        return self.known_from < cut and (self.known_until is None or self.known_until >= cut)

    def until_end_of(self, day: int, seq: int) -> Exposure:
        """A new record of this exposure as it stood at the end of `day`, still open."""
        copy = Exposure(self.advisory_id, self.package, None, self.opened_day, seq)
        copy.shown = [h for h in self.shown if h[0] <= day]
        copy.version = copy.shown[-1][1][0]
        return copy

    def same(self, other: Exposure) -> bool:
        return self.closed_day == other.closed_day and self.shown == other.shown


class Advisory:  # pylint: disable=too-many-instance-attributes
    __slots__ = ("advisory_id", "package", "ranges_json", "ranges", "severity", "likelihood",
                 "published_day", "exploited_day", "exploited_seq", "amended_day",
                 "withdrawn_day", "revisions", "gone")

    def __init__(self, event, seq):
        self.advisory_id, self.package = event["advisory_id"], package_of(event)
        self.ranges_json = [{"introduced": r["introduced"], "fixed": r["fixed"]}
                            for r in event["ranges"]]
        self.ranges = [parse_range(self.package[0], r) for r in event["ranges"]]
        self.severity, self.likelihood = event["severity"], event["likelihood"]
        self.published_day = event["day"]
        self.exploited_day = self.exploited_seq = None
        self.amended_day = self.withdrawn_day = None
        self.revisions = [(event["day"], seq, self.ranges, self.severity)]
        self.gone = None               # the moment of its withdrawal

    def ranges_at(self, moment: tuple | None):
        """The ranges the advisory has at `moment` (None: now); nothing (an empty list or
        None) before its publication or once withdrawn."""
        if moment is None:
            return self.ranges
        if self.gone is not None and self.gone <= moment:
            return None
        found = None
        for revision in self.revisions:
            if revision[:2] > moment:
                break
            found = revision[2]
        return found

    def severity_on(self, day: int) -> int:
        """The severity at the end of `day` (as published, for a day before it)."""
        revisions = self.revisions
        if day >= revisions[-1][0]:
            return revisions[-1][3]
        i = bisect.bisect_right(revisions, day, key=lambda r: r[0])
        return revisions[max(i - 1, 0)][3]

    def exploited_at(self, day: int, cut: int | None = None) -> bool:
        """Whether exploited on `day` (as known before `cut`, when given)."""
        return self.exploited_day is not None and self.exploited_day <= day and (
            cut is None or self.exploited_seq < cut)

    def record(self, stage: int = 4) -> dict:
        """The advisory record; `stage` 3 renders it as the stage-3 service did (an imported
        stage-3 response, repeated byte for byte)."""
        found = {"advisory_id": self.advisory_id, "ecosystem": self.package[0],
                 "package": self.package[1], "ranges": [dict(r) for r in self.ranges_json],
                 "severity": self.severity, "likelihood": self.likelihood,
                 "published_day": self.published_day, "exploited_day": self.exploited_day}
        if stage >= 4:
            found.update(amended_day=self.amended_day, withdrawn_day=self.withdrawn_day)
        return found


def parse_range(ecosystem: str, r: dict) -> tuple:
    return (None if r["introduced"] is None else key(ecosystem, r["introduced"]),
            None if r["fixed"] is None else key(ecosystem, r["fixed"]))


class Deployment:  # pylint: disable=too-many-instance-attributes
    __slots__ = ("deployment_id", "team_id", "criticality", "windows", "packages",
                 "last_scan_day", "open", "freezes", "open_ecosystems", "via", "exposures",
                 "superseded", "settings", "scans", "told", "parsed", "accepted")

    def __init__(self, row):
        self.deployment_id, self.team_id = row["deployment_id"], row["team_id"]
        self.criticality, self.windows = row["criticality"], list(row["windows"])
        self.packages: dict[tuple, str] = {}        # (ecosystem, name) -> running version text
        self.last_scan_day = None
        self.open: dict[str, Exposure] = {}         # advisory id -> open exposure
        self.freezes: list[tuple[int, int]] = []    # (from, until), inclusive
        self.open_ecosystems: dict[str, int] = {}   # ecosystem -> open exposures in it
        self.via: dict[tuple, list] = {}            # package -> top-level packages reaching it
        self.exposures: list[Exposure] = []         # the records known now
        self.superseded: list[Exposure] = []        # records a late scan replaced
        self.settings = [(0, (self.criticality, tuple(self.windows)))]   # [(day, (c, w))]
        self.scans: list = []                       # [(day, seq, packages)] in moment order
        self.told: dict[tuple, str] = {}            # the packages of the last scan accepted
        self.parsed: dict[tuple, tuple] = {}        # package -> (version text, version key)
        self.accepted: dict[str, list] = {}         # advisory id -> [(from, until)]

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

    def accepted_until(self, advisory_id: str, day: int) -> int | None:
        """The highest `until` of the acceptances of this exposure covering `day`, or None."""
        best = None
        for start, until in self.accepted.get(advisory_id, ()):
            if start <= day <= until and (best is None or until > best):
                best = until
        return best

    def open_then(self, day: int, cut: int | None = None) -> dict[str, Exposure]:
        """The exposures open at the end of `day`, by advisory id, as known now or, with
        `cut`, as known before that sequence number."""
        if cut is None:
            return {e.advisory_id: e for e in self.exposures if e.open_at(day)}
        return {e.advisory_id: e for records in (self.exposures, self.superseded)
                for e in records if e.open_at(day) and e.known_at(cut)}

    def record(self) -> dict:
        return self._record(self.criticality, self.windows, self.packages, self.last_scan_day)

    def record_at(self, day: int) -> dict:
        criticality, windows = at(self.settings, day)
        scan = bisect.bisect_right(self.scans, day, key=lambda s: s[0])
        packages, last = (self.scans[scan - 1][2], self.scans[scan - 1][0]) if scan else ({}, None)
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
        self.revised: list[tuple] = []          # (day, seq, advisory id) of every revision
        self.stamps: dict[tuple, int] = {}      # package -> revisions of its advisories so far
        self.running: dict[tuple, set[str]] = {}         # package -> deployments running it
        self.plans: dict[int, dict] = {}
        self.day = 0                            # highest accepted day
        self.seq = 0                            # accepted events so far
        self.raised: list[tuple] = []           # (day, seq) of each event that raised `day`
        self.as_of_floor = 0          # reads of the past start here (after a stage-1/2 import)
        self.settled = 0              # no late scan or `known` before this (after any import)
        self.keys: dict[str, dict[str, tuple]] = {}      # caller -> key -> recorded response
        self.summaries: dict[tuple, dict] = {}  # (day, cut) -> summary of a past day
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

    def fix_by(self, e: Exposure, day: int | None = None) -> int:
        """Rule 5 of stage 4: the fix-by day by the advisory's severity on `day` (now)."""
        adv = self.advisories[e.advisory_id]
        return rules.fix_by(e.opened_day,
                            adv.severity if day is None else adv.severity_on(day))

    def row(self, dep: Deployment, e: Exposure, day: int | None = None,
            cut: int | None = None) -> dict:
        """An exposure record as of now (`day` None), the end of `day`, or the end of `day` as
        known before `cut`."""
        adv = self.advisories[e.advisory_id]
        if day is None:
            day, version, via = self.day, e.version, dep.via.get(e.package, ())
        else:
            version, via = at(e.shown, day)
        due = rules.fix_by(e.opened_day, adv.severity_on(day))
        until = dep.accepted_until(e.advisory_id, day)
        return {"deployment_id": dep.deployment_id, "advisory_id": e.advisory_id,
                "ecosystem": e.package[0], "package": e.package[1], "version": version,
                "via": list(via), "opened_day": e.opened_day, "fix_by": due,
                "exploited": adv.exploited_at(day, cut), "overdue": day > due and until is None,
                "accepted_until": until}

    def summary(self, day: int | None = None, cut: int | None = None) -> dict:
        """The fleet now, as of the end of an earlier `day`, or that day as known before
        `cut`. Past days are kept until a late scan or a late exploit flag changes them."""
        if day is None:
            return self._summary(self.day, None, ((dep, dep.open.values(), dep.criticality)
                                                  for dep in self.deployments.values()))
        found = self.summaries.get((day, cut))
        if found is None:
            found = self._summary(day, cut, ((dep, dep.open_then(day, cut).values(),
                                              dep.criticality_at(day))
                                             for dep in self.deployments.values()))
            self.summaries[(day, cut)] = found
        return dict(found)

    def _summary(self, day: int, cut: int | None, fleet) -> dict:
        count, overdue, exploited, risk = 0, 0, 0, 0
        for dep, exposures, criticality in fleet:
            for e in exposures:
                adv = self.advisories[e.advisory_id]
                count += 1
                hit = adv.exploited_at(day, cut)
                exploited += hit
                if dep.accepted and dep.accepted_until(e.advisory_id, day) is not None:
                    continue                    # accepted: never overdue, weighs nothing
                severity = adv.severity_on(day)
                due = rules.fix_by(e.opened_day, severity)
                overdue += day > due
                risk += rules.weight(criticality, severity, day if hit else None, day, due)
        return {"day": day, "open_exposures": count, "overdue": overdue,
                "exploited_open": exploited, "risk": risk}

    def cut(self, known: int) -> int | None:
        """The `seq` of the first accepted event dated after day `known`, or None when there
        is none yet (everything known now was known at the end of that day)."""
        i = bisect.bisect_right(self.raised, known, key=lambda r: r[0])
        return self.raised[i][1] if i < len(self.raised) else None

    def forget_from(self, day: int) -> None:
        """Past summaries from `day` on are no longer what is known now."""
        for found in [k for k in self.summaries if k[1] is None and k[0] >= day]:
            del self.summaries[found]

    # ---- changing ----------------------------------------------------------------------

    def apply(self, event: dict) -> dict | None:
        """Apply one event; returns the body of the response that accepted it."""
        kind = event["t"]
        if kind == "reset":
            self._reset(event["body"])
            return None
        if kind in ("floor", "settled"):        # an import's marker, not a request
            return getattr(self, "_" + kind)(event)
        self.seq += 1
        day = event["day"]
        if day > self.day:
            self.raised.append((day, self.seq))
            self.day = day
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

    def _floor(self, event):
        """After a stage-1 or stage-2 import: neither the past nor late scans before `day`."""
        self.as_of_floor = event["day"]
        self.settled = max(self.settled, event["day"])

    def _settled(self, event):
        """After a stage-3 import: no late scan or `known` before `day` (the past is kept)."""
        self.settled = max(self.settled, event["day"])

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

    # ---- advisories: publication, amendments, withdrawal, flags ----

    def _revised(self, adv: Advisory, day: int) -> None:
        """An advisory moment now: every deployment running its package is checked again."""
        self.revised.append((day, self.seq, adv.advisory_id))
        self.stamps[adv.package] = self.stamps.get(adv.package, 0) + 1
        for dep_id in sorted(self.running.get(adv.package, ())):
            self._advise(self.deployments[dep_id], adv, day, adv.ranges)

    def _advisory(self, event):
        adv = Advisory(event, self.seq)
        self.advisories[adv.advisory_id] = adv
        self.by_package.setdefault(adv.package, []).append(adv.advisory_id)
        self._revised(adv, event["day"])
        return {"advisory": adv.record(event.get("stage", 4))}

    def _amend(self, event):
        adv, day = self.advisories[event["advisory_id"]], event["day"]
        if "ranges" in event:
            adv.ranges_json = [{"introduced": r["introduced"], "fixed": r["fixed"]}
                               for r in event["ranges"]]
            adv.ranges = [parse_range(adv.package[0], r) for r in event["ranges"]]
        if "severity" in event:
            adv.severity = event["severity"]
        adv.amended_day = day
        adv.revisions.append((day, self.seq, adv.ranges, adv.severity))
        self._revised(adv, day)
        return {"advisory": adv.record()}

    def _withdraw(self, event):
        adv, day = self.advisories[event["advisory_id"]], event["day"]
        adv.gone, adv.withdrawn_day, adv.ranges = (day, self.seq), day, []
        self._revised(adv, day)
        return {"advisory": adv.record()}

    def _exploited(self, event):
        adv = self.advisories[event["advisory_id"]]
        adv.exploited_day = event.get("since", event["day"])
        adv.exploited_seq = self.seq
        self.forget_from(adv.exploited_day)
        return {"advisory": adv.record(event.get("stage", 4))}

    # ---- deployments: scans, moment by moment ----

    def _scan(self, event):
        """A scan: what the deployment runs from its moment on, until a later scan. The event
        holds the whole list (stage-1 and stage-2 journals) or what changed since the scan of
        the deployment accepted before it."""
        dep, day = self.deployments[event["deployment_id"]], event["day"]
        if "packages" in event:
            new = {package_of(row): row["version"] for row in event["packages"]}
        else:
            new = dict(dep.told)
            for ecosystem, name in event["drop"]:
                del new[(ecosystem, name)]
            for ecosystem, name, text in event["set"]:
                new[(ecosystem, name)] = text
        dep.told = new
        place = bisect.bisect_right(dep.scans, day, key=lambda s: s[0])
        dep.scans.insert(place, (day, self.seq, new))
        if day < self.day:
            self._rewrite(dep, day)
        else:
            self._run(dep, day, new)
        dep.last_scan_day = dep.scans[-1][0]
        return Answer(dep, dep.criticality, tuple(dep.windows), dep.packages, dep.last_scan_day)

    def _run(self, dep: Deployment, day: int, new: dict, moment: tuple | None = None) -> None:
        """A scan moment: `dep` runs `new` from now on. Only the packages it changes (added,
        dropped, or at another version or spelling) can open or close exposures; `via` is
        worked out again only when the requirements between running packages change.
        `moment` is None for a scan of the highest day; advisories are taken as they are now."""
        old = dep.packages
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
        if structural:
            dep.via = self.tops({p: kv[1] for p, kv in parsed.items()})
        touched = set(changed) | set(dropped)
        holding = {a: p for p in changed for a in self.containing(p, parsed[p][1], moment)}
        for advisory_id in [a for a, e in dep.open.items()
                            if e.package in touched and a not in holding]:
            dep.closed(advisory_id, day)
        for advisory_id, package in holding.items():
            text = new[package]
            e = dep.open.get(advisory_id)
            if e is None:
                e = Exposure(advisory_id, package, text, day, self.seq)
                dep.opened(e)
            else:
                e.version = text          # the same exposure, perhaps written another way
            record_change(e.shown, day, (text, tuple(dep.via.get(package, ()))))
        if structural:                     # `via` may have moved for the other exposures too
            for advisory_id, e in dep.open.items():
                if advisory_id not in holding:
                    record_change(e.shown, day, (e.version, tuple(dep.via.get(e.package, ()))))

    def _advise(self, dep: Deployment, adv: Advisory, day: int, ranges) -> None:
        """An advisory moment for one deployment: with `ranges` (None or empty: it covers
        nothing), the exposure to it holds or not from now on."""
        found = dep.parsed.get(adv.package)
        e = dep.open.get(adv.advisory_id)
        if found is not None and ranges and rules.inside(found[1], ranges):
            if e is None:
                e = Exposure(adv.advisory_id, adv.package, found[0], day, self.seq)
                dep.opened(e)
                record_change(e.shown, day, (found[0], tuple(dep.via.get(adv.package, ()))))
        elif e is not None:
            dep.closed(adv.advisory_id, day)

    def _rewrite(self, dep: Deployment, day: int) -> None:
        """A late scan dated `day` (already in `dep.scans`): wind the deployment back to the
        end of the day before and apply its moments from `day` on again, in order: its scans,
        and the revisions of the advisories of what it runs, each with the ranges it had then.
        Records that come out the same are kept; the others are replaced (see the module)."""
        seq = self.seq
        first = bisect.bisect_left(dep.scans, day, key=lambda s: s[0])
        kept, redo, carried = [], [], {}
        for e in dep.exposures:
            if e.closed_day is not None and e.closed_day < day:
                kept.append(e)
            else:
                redo.append(e)
                if e.opened_day < day:
                    carried[e.advisory_id] = e.until_end_of(day - 1, seq)
        self._place(dep, dep.scans[first - 1][2] if first else {})
        dep.open = dict(carried)
        dep.exposures = kept + list(carried.values())
        dep.open_ecosystems = {}
        for e in carried.values():
            dep.open_ecosystems[e.package[0]] = dep.open_ecosystems.get(e.package[0], 0) + 1
        revised = self.revised[bisect.bisect_left(self.revised, day, key=lambda r: r[0]):]
        moments = sorted([(d, s, packages, None) for d, s, packages in dep.scans[first:]] +
                         [(d, s, None, a) for d, s, a in revised], key=lambda m: m[:2])
        for d, s, packages, advisory_id in moments:
            if packages is not None:
                self._run(dep, d, packages, (d, s))
            else:
                adv = self.advisories[advisory_id]
                if adv.package in dep.parsed:
                    self._advise(dep, adv, d, adv.ranges_at((d, s)))
        before: dict[tuple, list] = {}
        for e in redo:
            before.setdefault((e.advisory_id, e.opened_day), []).append(e)
        now = []
        for e in dep.exposures[len(kept):]:
            same = next((o for o in before.get((e.advisory_id, e.opened_day), ()) if o.same(e)),
                        None)
            if same is None:
                now.append(e)
                continue
            before[(e.advisory_id, e.opened_day)].remove(same)
            same.version = e.version
            if dep.open.get(e.advisory_id) is e:
                dep.open[e.advisory_id] = same
            now.append(same)
        for olds in before.values():
            for o in olds:
                o.known_until = seq
                dep.superseded.append(o)
        dep.exposures = kept + now
        self.forget_from(day)

    def _place(self, dep: Deployment, packages: dict) -> None:
        """Make `dep` run `packages` without any moment (the start of a rewrite)."""
        for p in dep.packages:
            if p not in packages:
                self.running[p].discard(dep.deployment_id)
        for p in packages:
            if p not in dep.packages:
                self.running.setdefault(p, set()).add(dep.deployment_id)
        dep.parsed = {p: (text, key(p[0], text)) for p, text in packages.items()}
        dep.packages = packages
        dep.via = self.tops({p: kv[1] for p, kv in dep.parsed.items()})

    def required(self, package: tuple, v) -> frozenset:
        """The packages the release of `package` at version key `v` requires (names only)."""
        return frozenset(d for d, _ in self.needs(package, v))

    def containing(self, package: tuple, v, moment: tuple | None = None) -> tuple:
        """The advisories of `package` whose ranges hold version key `v` now (remembered until
        an advisory of the package is revised) or at `moment`."""
        ids = self.by_package.get(package)
        if not ids:
            return ()
        if moment is not None:
            return tuple(a for a in ids
                         if (r := self.advisories[a].ranges_at(moment)) and rules.inside(v, r))
        stamp = self.stamps.get(package, 0)
        found = self._containing.get((package, v))
        if found is None or found[0] != stamp:
            found = (stamp, tuple(a for a in ids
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

    # ---- deployments: settings, freezes, acceptances; plans ----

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

    def _accept(self, event):
        dep = self.deployments[event["deployment_id"]]
        dep.accepted.setdefault(event["advisory_id"], []).append((event["day"], event["until"]))
        return {"acceptance": {"deployment_id": dep.deployment_id,
                               "advisory_id": event["advisory_id"], "from": event["day"],
                               "until": event["until"]}}

    def _plan(self, event):
        # Answers are built in a fixed key order: a replayed event (journalled with sorted
        # keys) must render the same bytes as the live one.
        plan = {"day": event["day"], "slots": event["slots"],
                "upgrades": [{k: u[k] for k in ("deployment_id", "ecosystem", "package", "version")
                              if k in u} for u in event["upgrades"]]}
        self.plans[event["day"]] = plan
        return {"plan": plan}
