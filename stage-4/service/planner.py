"""Daily patch plans (spec §10, rules 3 and 4 of §1, stage 2 "Plans", stage 3 "Plans").

Rule 3: a plan upgrades only deployments in their windows and not frozen that day, only
packages they run, only to released, not yanked versions newer than the running one, one
upgrade per deployment and package, within `slots` slots (one slot per `plain` upgrade; the
upgrades of one other-ecosystem package to the same version share a slot). Once a deployment's
upgrades are carried out together, every requirement of an upgraded package holds, and so does
every requirement on one.

Rule 4: while slots remain, no set of upgrades of one deployment that rule 3 lets join the plan
together would close an open exposure. `Plan.closing_set` finds such a set exactly: starting
from a target of the exposed package, the first requirement left broken is mended by moving the
required package into its range or the requiring package to any newer release, each package at
most once; every set that closes the exposure is among those choices, and slots only grow as a
set does.

Two policies:

* `start` — the stage-3 starting policy.
* `best` — the default. For each deployment and exposed package it finds sets of upgrades that
  close the exposures and keep rule 3 (mending requirements as above), valued by the weight
  they remove over the coming `HORIZON` days minus what they open, scaled up for deployments
  whose next window is far away. Sets of the same upgrades on several deployments share their
  slots. Slots go to the largest value per slot; sets that cost no slot join for free; then
  rule 4 is filled.
"""
from __future__ import annotations

import heapq
import math
import time

from . import rules
from .versions import key

HORIZON = 7
# (days to the deployment's next window) ** 0.25, in thousandths, for 1 to 7 days
WAIT_FACTOR = (1000, 1189, 1316, 1414, 1495, 1565, 1627)
SET_SEARCH_NODES = 40          # sets tried per (deployment, package, target) when valuing
# A plan must come back well within a second. Valuing sets that need mending is bounded by
# work, so a plan is the same on any machine: deployments are valued in the order of what
# their exposures weigh, and once a plan's valuation has tried VALUE_NODES search nodes, a
# set that needs mending is no longer valued. Only as a last resort on a slow machine, the
# greedy choice stops GREEDY_SECONDS after the plan began. Rule 4 then fills the plan
# exactly, however long that takes.
VALUE_NODES = 5000
GREEDY_SECONDS = 0.65
# An advisory not flagged yet may be exploited already (a flag can come late) or soon. The
# planner's estimate: exploitation, when it comes (with the advisory's likelihood, per mille),
# begins on average EXPLOIT_DAYS after publication, and a share LATE_FLAGS of flags arrive up
# to LATE_FLAG_DAYS days after it began.
EXPLOIT_DAYS = 10
LATE_FLAGS = 0.35
LATE_FLAG_DAYS = 7
# A team may fail to carry out upgrades, sometimes all of them for days. A team none of whose
# upgrades planned on the last FAILING_DAYS days shows in a later scan (at least two of them)
# is likely to fail today's too: sets for its deployments are worth FAILING_SHARE as much.
FAILING_DAYS = 2
FAILING_SHARE = 0.25


def plan(state, day: int, slots: int, mode: str) -> list[dict]:
    p = Plan(state, day, slots)
    if mode == "start":
        p.start_policy()
    else:
        Best(p).run()
    return p.upgrades()


def eligible(state, day: int):
    """The deployments a plan for `day` may upgrade, in id order."""
    for deployment_id in sorted(state.deployments):
        dep = state.deployments[deployment_id]
        if rules.in_windows(day, dep.windows) and not dep.frozen(day):
            yield dep


def shares(package: tuple) -> bool:
    """Whether upgrades of `package` to one version share a slot."""
    return package[0] != "plain"


class Running:
    """What one deployment runs, as version keys, and who requires whom among it."""
    __slots__ = ("dep", "versions", "requirers")

    def __init__(self, state, dep):
        self.dep = dep
        self.versions = {p: key(p[0], text) for p, text in dep.packages.items()}
        self.requirers: dict[tuple, list] = {}      # package -> [running package requiring it]
        for p, v in self.versions.items():
            for d, _ in state.needs(p, v):
                self.requirers.setdefault(d, []).append(p)


class Plan:  # pylint: disable=too-many-instance-attributes
    """A plan being built: its upgrades, slots used, and the rule-3 and rule-4 checks."""

    def __init__(self, state, day: int, slots: int):
        self.started = time.monotonic()
        self.state, self.day, self.slots = state, day, slots
        self.deps = list(eligible(state, day))
        self.running = {dep.deployment_id: Running(state, dep) for dep in self.deps}
        self.moved: dict[str, dict] = {dep.deployment_id: {} for dep in self.deps}
        # deployment -> package -> [(moved package, range)]: what the plan's new releases require
        self.moved_needs: dict[str, dict] = {dep.deployment_id: {} for dep in self.deps}
        self.groups: dict[tuple, int] = {}      # (package, version) of shared upgrades -> count
        self.plain = 0
        self.shape = 0          # grows whenever a slot is taken (a plain upgrade, a new group)
        self.grouped: dict[tuple, set] = {}     # package -> versions the plan's groups move to
        self._newer: dict[tuple, list] = {}     # (deployment, package) -> newer versions
        self._released: dict[tuple, list] = {}  # package -> released, not yanked versions
        self.searched = 0                       # nodes `mend_search` has tried
        self._no_set: set = set()               # searches that found nothing, slots aside
        self._closers: dict[tuple, list] = {}   # (deployment, advisory) -> closing versions

    # ---- slots and rule 3 ----

    @property
    def used(self) -> int:
        return self.plain + len(self.groups)

    def cost(self, extra: dict) -> int:
        """Slots that adding `extra` ({package: version} on one deployment) would add."""
        return sum(1 for p, v in extra.items() if not shares(p) or (p, v) not in self.groups)

    def newer(self, deployment_id: str, package: tuple) -> list:
        """Versions rule 3 lets `package` move to on the deployment: released, not yanked,
        newer than what runs; none when it does not run it or the plan already moves it."""
        if package in self.moved[deployment_id]:
            return []
        found = self._newer.get((deployment_id, package))
        if found is None:
            now = self.running[deployment_id].versions.get(package)
            if package not in self._released:
                self._released[package] = self.state.targets(package)
            found = [] if now is None else [v for v in self._released[package] if v > now]
            self._newer[(deployment_id, package)] = found
        return found

    def broken(self, deployment_id: str, extra: dict):
        """The first requirement of or on a moved package that would not hold once the plan's
        upgrades of the deployment and `extra` are carried out: (holder, required, range), or
        None."""
        run, needs = self.running[deployment_id], self.state.needs
        moved, versions = self.moved[deployment_id], run.versions
        # The plan's own upgrades of the deployment already keep rule 3, so only requirements
        # of or on a package of `extra` can be broken (`extra` never holds a moved package).
        for c, cv in extra.items():                       # what the new releases require
            for d, wanted in needs(c, cv):
                there = extra.get(d) or moved.get(d) or versions.get(d)
                if there is None or not rules.inside(there, [wanted]):
                    return c, d, wanted
        for c, cv in extra.items():                       # what requires the moved packages
            for holder in run.requirers.get(c, ()):
                if holder in extra or holder in moved:
                    continue
                for d, wanted in needs(holder, versions[holder]):
                    if d == c and not rules.inside(cv, [wanted]):
                        return holder, d, wanted
            for m, wanted in self.moved_needs[deployment_id].get(c, ()):
                if not rules.inside(cv, [wanted]):
                    return m, c, wanted
        return None

    def allows(self, deployment_id: str, extra: dict) -> bool:
        return self.used + self.cost(extra) <= self.slots and \
            self.broken(deployment_id, extra) is None

    def add(self, deployment_id: str, extra: dict) -> None:
        for p, v in extra.items():
            self.moved[deployment_id][p] = v
            for d, wanted in self.state.needs(p, v):
                self.moved_needs[deployment_id].setdefault(d, []).append((p, wanted))
            if shares(p):
                if (p, v) not in self.groups:
                    self.shape += 1
                self.groups[(p, v)] = self.groups.get((p, v), 0) + 1
                self.grouped.setdefault(p, set()).add(v)
            else:
                self.plain += 1
                self.shape += 1

    def upgrades(self) -> list[dict]:
        out = []
        for deployment_id in sorted(self.moved):
            for p in sorted(self.moved[deployment_id]):
                out.append({"deployment_id": deployment_id, "ecosystem": p[0], "package": p[1],
                            "version": self.state.released(p, self.moved[deployment_id][p])})
        return out

    # ---- sets of upgrades (rule 4) ----

    def mends(self, deployment_id: str, problem, chosen: dict) -> list:
        """The ways to mend a broken requirement: move the required package into its range,
        or the requiring one to a newer release, neither moved yet."""
        holder, required, wanted = problem
        options = [(required, v) for v in self.newer(deployment_id, required)
                   if required not in chosen and rules.inside(v, [wanted])]
        options += [(holder, v) for v in self.newer(deployment_id, holder) if holder not in chosen]
        if not options:
            return []
        asked: dict[tuple, list] = {}       # package -> ranges the set's moves require of it
        for q, qv in chosen.items():
            for d, w in self.state.needs(q, qv):
                asked.setdefault(d, []).append(w)
        return [(p, v) for p, v in options
                if self.viable(deployment_id, chosen, p, v, asked.get(p, ()))]

    def viable(self, deployment_id: str, chosen: dict, package: tuple, v,
               asked) -> bool:
        """Whether moving `package` to `v` could still be part of a set that keeps rule 3:
        not when it breaks a requirement that no later move can mend, between it and a package
        already fixed (moved by the plan or in `chosen`), or on a package the deployment does
        not run; `asked`: the ranges the moves in `chosen` require of `package`. Leaving such
        moves out finds exactly the same sets."""
        run, moved, needs = self.running[deployment_id], self.moved[deployment_id], self.state.needs
        for d, wanted in needs(package, v):            # what the new release requires
            if d in chosen or d in moved or d not in run.versions:
                there = chosen.get(d) or moved.get(d) or run.versions.get(d)
                if there is None or not rules.inside(there, [wanted]):
                    return False
        for _, wanted in self.moved_needs[deployment_id].get(package, ()):
            if not rules.inside(v, [wanted]):          # what the plan's moves require of it
                return False
        for wanted in asked:                           # what the set's moves require of it
            if not rules.inside(v, [wanted]):
                return False
        return True

    def closing_set(self, deployment_id: str, package: tuple, targets, most: int | None = None):
        """A set of upgrades of the deployment that moves `package` to one of `targets` and
        that rule 3 lets join the plan, or None; with `most`, of at most that many upgrades.
        A search that fails without ever running out of slots fails again until the plan
        moves something else on the deployment, so that failure is remembered."""
        plan_now = frozenset(self.moved[deployment_id].items())
        for v in targets:
            memo = (deployment_id, package, v, most, plan_now)
            if memo in self._no_set:
                continue
            found, short = self.mend_search(deployment_id, [{package: v}], most=most, first=True)
            if found:
                return found[0]
            if not short:
                self._no_set.add(memo)
        return None

    def mend_search(self, deployment_id: str, starts: list, most: int | None = None,
                    first: bool = False, nodes: int | None = None, newest_first: bool = False,
                    enough: int | None = None):
        """Depth-first over sets of upgrades of the deployment, from each of `starts`: a set
        that keeps rule 3 within the slots is found; otherwise its first broken requirement is
        mended each way (`mends`), each package moved at most once. Returns (the sets found,
        whether a set was cut for want of slots). `most` caps a set's size, `first` stops at
        the first set, `nodes` caps the sets tried, `enough` stops after that many sets."""
        found, seen, short = [], set(), False
        stack = list(reversed(starts))
        while stack:
            chosen = stack.pop()
            frozen = frozenset(chosen.items())
            if frozen in seen:
                continue
            seen.add(frozen)
            if nodes is not None:
                if nodes <= 0:
                    break
                nodes -= 1
            self.searched += 1
            if self.used + self.cost(chosen) > self.slots:
                short = True
                continue
            problem = self.broken(deployment_id, chosen)
            if problem is None:
                found.append(chosen)
                if first or (enough is not None and len(found) >= enough):
                    break
                continue
            if most is not None and len(chosen) >= most:
                continue
            options = self.mends(deployment_id, problem, chosen)
            if newest_first:
                options.sort(key=lambda m: m[1], reverse=True)
            stack.extend({**chosen, p: v} for p, v in reversed(options))
        return found, short

    def closers(self, deployment_id: str, e) -> list:
        """Versions rule 3 could move the exposed package to that close the exposure."""
        if e.package in self.moved[deployment_id]:
            return []
        found = self._closers.get((deployment_id, e.advisory_id))
        if found is None:
            adv = self.state.advisories[e.advisory_id]
            found = [v for v in self.newer(deployment_id, e.package)
                     if not rules.inside(v, adv.ranges)]
            self._closers[(deployment_id, e.advisory_id)] = found
        return found

    def affordable(self, package, versions) -> list:
        """The `versions` of `package` one more upgrade could take within the slots: all of
        them while a slot is free, else those joining a slot the plan already uses."""
        if self.used < self.slots:
            return versions
        joinable = self.grouped.get(package)
        return [v for v in versions if v in joinable] if joinable else []

    def ranked(self) -> list:
        """Open exposures of the deployments the plan may upgrade that some newer release
        would close, by weight on the plan's day (highest first), then deployment, advisory.
        An exposure accepted on the plan's day is left off (stage 4: rule 4 does not count
        it)."""
        items = []
        for dep in self.deps:
            for advisory_id, e in dep.open.items():
                if dep.accepted and dep.accepted_until(advisory_id, self.day) is not None:
                    continue
                adv = self.state.advisories[advisory_id]
                if any(not rules.inside(v, adv.ranges)
                       for v in self.newer(dep.deployment_id, e.package)):
                    w = rules.weight(dep.criticality, adv.severity, adv.exploited_day, self.day,
                                     self.state.fix_by(e))
                    items.append((-w, dep.deployment_id, advisory_id, e))
        items.sort(key=lambda item: item[:3])
        return [(deployment_id, e) for _, deployment_id, _, e in items]

    def fill(self) -> None:
        """Rule 4: while slots are free, add closing sets until no exposure has one."""
        if self.used >= self.slots:
            return
        items = self.ranked()
        changed = True
        while changed and self.used < self.slots:
            changed = False
            for deployment_id, e in items:
                if self.used >= self.slots:
                    return
                if e.package in self.moved[deployment_id]:
                    continue
                found = self.closing_set(deployment_id, e.package,
                                         self.closers(deployment_id, e))
                if found:
                    self.add(deployment_id, found)
                    changed = True

    # ---- the stage-3 starting policy ----

    def start_policy(self) -> None:
        """Walk the ranked exposures adding the oldest single upgrade rule 3 allows; when a
        walk adds none, add the first exposure's closing set of fewest upgrades, and walk
        again. What an exposure can get depends only on the plan's upgrades of its deployment
        and on the slots taken (`shape`), so one that got nothing is skipped until either
        changes (`stuck`)."""
        items = self.ranked()
        stuck: dict[tuple, tuple] = {}         # (phase, deployment, advisory) -> plan then

        def now(deployment_id):
            return len(self.moved[deployment_id]), self.shape
        while True:
            added = False
            for deployment_id, e in items:
                if e.package in self.moved[deployment_id] or \
                        stuck.get((1, deployment_id, e.advisory_id)) == now(deployment_id):
                    continue
                for v in self.affordable(e.package, self.closers(deployment_id, e)):
                    if self.allows(deployment_id, {e.package: v}):    # the oldest rule 3 allows
                        self.add(deployment_id, {e.package: v})
                        added = True
                        break
                else:
                    stuck[(1, deployment_id, e.advisory_id)] = now(deployment_id)
            if added:
                continue
            for deployment_id, e in items:
                if e.package in self.moved[deployment_id] or \
                        stuck.get((2, deployment_id, e.advisory_id)) == now(deployment_id):
                    continue
                found = self.fewest(deployment_id, e)
                if found:
                    self.add(deployment_id, found)
                    added = True
                    break
                stuck[(2, deployment_id, e.advisory_id)] = now(deployment_id)
            if not added:
                return

    def fewest(self, deployment_id: str, e):
        """A closing set of the fewest upgrades rule 3 allows for exposure `e`, or None."""
        targets = self.closers(deployment_id, e)
        if not self.affordable(e.package, targets) or \
                self.closing_set(deployment_id, e.package, targets) is None:
            return None
        for most in range(1, len(self.running[deployment_id].versions) + 1):
            if self.closing_set(deployment_id, e.package, targets, most):
                found = self.all_closing_sets(deployment_id, e.package, targets, most)
                # ties broken by the sets' sorted (ecosystem, package, version) triples
                return min(found, key=lambda s: sorted((p[0], p[1], v) for p, v in s.items()))
        return None

    def all_closing_sets(self, deployment_id: str, package: tuple, targets, most: int) -> list:
        """Every closing set of at most `most` upgrades rule 3 lets join the plan (each set
        reached by mending broken requirements; all the smallest ones are among them)."""
        return self.mend_search(deployment_id, [{package: v} for v in targets], most=most)[0]


# ---- the default planner --------------------------------------------------------------

def next_window(day: int, windows) -> int:
    for gap in range(1, 8):
        if (day + gap) % 7 in windows:
            return gap
    return 7


def exploit_chances(adv, day: int) -> list:
    """For each day of the `HORIZON` from `day` on, the chance that the advisory is exploited
    on it, as far as the service can tell on `day` (1 once it is flagged)."""
    if adv.exploited_day is not None:
        return [1.0] * HORIZON
    likely = adv.likelihood / 1000
    if likely <= 0:
        return [0.0] * HORIZON

    def begun(t):             # the chance exploitation (if it comes) has begun by day t
        if t <= adv.published_day:
            return 0.0
        return 1 - math.exp((adv.published_day - t) / EXPLOIT_DAYS)
    hidden = sum((begun(t) - begun(t - 1)) * LATE_FLAGS * (LATE_FLAG_DAYS - (day - t))
                 / LATE_FLAG_DAYS for t in range(day - LATE_FLAG_DAYS + 1, day + 1))
    unflagged = (1 - likely) + likely * (1 - begun(day) + hidden)
    return [likely * (hidden + begun(t) - begun(day)) / unflagged
            for t in range(day, day + HORIZON)]


def exposure_cost(criticality: int, adv, day: int, due: int | None, chances,
                  accepted=()) -> float:
    """The weight an exposure is expected to carry over `HORIZON` days from `day` on, with
    the advisory's `chances` of being exploited on each, but for the days in `accepted` (it
    weighs nothing then); `due` None for an exposure that would open on `day`."""
    if due is None:
        due = rules.fix_by(day, adv.severity)
    total = 0.0
    for i, t in enumerate(range(day, day + HORIZON)):
        if t not in accepted:
            total += criticality * adv.severity * (
                1 + (rules.EXPLOITED_FACTOR - 1) * chances[i]) * (
                rules.OVERDUE_FACTOR if t > due else 1)
    return total


def accepted_days(dep, advisory_id: str, day: int) -> set:
    """The days of the coming `HORIZON` on which the exposure is accepted."""
    if advisory_id not in dep.accepted:
        return set()
    return {t for t in range(day, day + HORIZON)
            if dep.accepted_until(advisory_id, t) is not None}


def failing_teams(state, day: int) -> set:
    """The teams whose upgrades planned on the `FAILING_DAYS` days before `day` all failed to
    show in a later scan of their deployment, at least two of them (see FAILING_SHARE)."""
    counts: dict[str, list] = {}               # team -> [failed, carried out]
    for planned in range(day - FAILING_DAYS, day):
        plan = state.plans.get(planned)
        for u in plan["upgrades"] if plan else ():
            dep = state.deployments[u["deployment_id"]]
            package = (u.get("ecosystem", "plain"), u["package"])
            wanted = key(package[0], u["version"])
            shown = False
            for scan_day, _, packages in reversed(dep.scans):
                if scan_day <= planned:
                    break
                if package in packages and key(package[0], packages[package]) >= wanted:
                    shown = True
                    break
            counts.setdefault(dep.team_id, [0, 0])[shown] += 1
    return {team for team, (failed, carried) in counts.items() if failed >= 2 and not carried}


class Best:  # pylint: disable=too-many-instance-attributes
    """Greedy over closing sets, by value per slot, sharing slots between deployments."""

    def __init__(self, p: Plan):
        self.p, self.state = p, p.state
        self.candidates: dict[tuple, list] = {}      # signature -> [(deployment id, value)]
        self.by_group: dict[tuple, set] = {}         # (package, version) -> signatures with it
        self._effects: dict = {}
        self._new_cost: dict = {}
        self._chances: dict = {}
        self._fit: dict = {}
        self.info: dict[tuple, tuple] = {}   # signature -> (number, set, plain upgrades, groups)
        self.failing = failing_teams(self.state, p.day)
        self.nodes_left = VALUE_NODES
        stakes = [(self._stake(dep), dep) for dep in p.deps]
        stakes.sort(key=lambda s: (-sum(s[0].values()), s[1].deployment_id))
        for cost, dep in stakes:
            self._consider(dep, cost)

    # ---- candidates ----

    def chances(self, adv) -> list:
        found = self._chances.get(adv.advisory_id)
        if found is None:
            found = self._chances[adv.advisory_id] = exploit_chances(adv, self.p.day)
        return found

    def _effect(self, package, old, new) -> tuple:
        """(advisories open at `old` that `new` closes, advisories `new` would open)."""
        found = self._effects.get((package, old, new))
        if found is None:
            advisories = [self.state.advisories[a] for a in self.state.by_package.get(package, ())]
            found = ([a.advisory_id for a in advisories
                      if rules.inside(old, a.ranges) and not rules.inside(new, a.ranges)],
                     [a for a in advisories
                      if rules.inside(new, a.ranges) and not rules.inside(old, a.ranges)])
            self._effects[(package, old, new)] = found
        return found

    def _value(self, dep, run, chosen: dict, cost: dict, wait: int) -> int:
        total = 0
        for p, v in chosen.items():
            closed, opened = self._effect(p, run.versions[p], v)
            total += sum(cost[a] for a in closed if a in cost)
            for adv in opened:
                k = (dep.criticality, adv.advisory_id)
                if k not in self._new_cost:
                    self._new_cost[k] = exposure_cost(dep.criticality, adv, self.p.day, None,
                                                      self.chances(adv))
                total -= self._new_cost[k]
        return total * wait

    def _sets(self, deployment_id: str, package, target) -> list:
        """Sets of upgrades that move `package` to `target` and keep rule 3 on their own,
        found by mending broken requirements (newest choices first), a bounded number; none
        that needs mending once the plan's VALUE_NODES are spent."""
        start = {package: target}
        if self.p.slots and self.p.broken(deployment_id, start) is None:
            return [start]                 # nothing to mend: the search would find only this
        if self.nodes_left <= 0:
            return []
        before = self.p.searched
        found, _ = self.p.mend_search(deployment_id, [start],
                                      nodes=min(SET_SEARCH_NODES, self.nodes_left),
                                      newest_first=True, enough=4)
        self.nodes_left -= self.p.searched - before
        return found

    def _stake(self, dep) -> dict:
        """What each open exposure of `dep` is expected to weigh over the horizon."""
        advisories, day = self.state.advisories, self.p.day
        return {a: exposure_cost(dep.criticality, advisories[a], day, self.state.fix_by(e),
                                 self.chances(advisories[a]), accepted_days(dep, a, day))
                for a, e in dep.open.items()}

    def _consider(self, dep, cost: dict) -> None:
        p, deployment_id = self.p, dep.deployment_id
        run = p.running[deployment_id]
        wait = WAIT_FACTOR[next_window(p.day, dep.windows) - 1]
        if dep.team_id in self.failing:
            wait *= FAILING_SHARE
        exposed: dict[tuple, list] = {}
        for e in dep.open.values():
            exposed.setdefault(e.package, []).append(e)
        for package in sorted(exposed):
            for target in self._targets(deployment_id, exposed[package]):
                for chosen in self._sets(deployment_id, package, target):
                    value = self._value(dep, run, chosen, cost, wait)
                    if value <= 0:
                        continue
                    sig = tuple(sorted(chosen.items()))
                    if sig not in self.info:
                        self.info[sig] = (len(self.info), dict(sig),
                                          sum(1 for q in sig if not shares(q[0])),
                                          [(q, v) for q, v in sig if shares(q)])
                    self.candidates.setdefault(sig, []).append((deployment_id, value))
                    for q, v in chosen.items():
                        if shares(q):
                            self.by_group.setdefault((q, v), set()).add(sig)

    # ---- choosing ----

    def _targets(self, deployment_id: str, exposures: list) -> list:
        """The versions worth valuing for an exposed package (`exposures`: its open
        exposures): the oldest and the newest that close one of them, and the newest that
        closes them all."""
        p = self.p
        each = [c for c in (p.closers(deployment_id, e) for e in exposures) if c]
        if not each:
            return []
        every = set.intersection(*(set(c) for c in each))
        found = {min(c[0] for c in each), max(c[-1] for c in each)}
        if every:
            found.add(max(every))
        return sorted(found)

    def _fits(self, deployment_id: str, chosen: dict, sig) -> bool:
        """Whether the set can join the deployment's upgrades: no package moved twice, and
        rule 3 holds for all of them together (remembered while its upgrades stay the same)."""
        moved = self.p.moved[deployment_id]
        memo = (deployment_id, self.info[sig][0], len(moved))
        found = self._fit.get(memo)
        if found is None:
            found = not any(q in moved for q in chosen) and \
                self.p.broken(deployment_id, chosen) is None
            self._fit[memo] = found
        return found

    def _gain(self, sig) -> tuple[int, int, list]:
        """(value, slots, deployments) of applying `sig` wherever it fits now."""
        _, chosen, plain, groups = self.info[sig]
        members = [(d, value) for d, value in self.candidates[sig] if self._fits(d, chosen, sig)]
        self.candidates[sig] = members      # a deployment the set no longer fits is dropped
        if not members:
            return 0, 0, []
        shared = sum(1 for g in groups if g not in self.p.groups)
        if plain:                       # plain upgrades cost a slot on every deployment: one
            d, value = max(members, key=lambda m: (m[1], m[0]))
            return value, shared + plain, [d]
        return sum(value for _, value in members), shared, [d for d, _ in members]

    def _entry(self, sig):
        value, slots, members = self._gain(sig)
        if value <= 0:
            return None
        return (-value / max(slots, 1), -value, sig), slots, members

    def run(self) -> None:
        p = self.p
        heap = []
        for sig in self.candidates:
            entry = self._entry(sig)
            if entry:
                heap.append(entry[0])
        heapq.heapify(heap)
        while heap and time.monotonic() - p.started <= GREEDY_SECONDS:
            score, _, sig = heapq.heappop(heap)
            entry = self._entry(sig)
            if entry is None:
                continue
            if entry[0][0] != score:            # stale: put it back with what it is worth now
                heapq.heappush(heap, entry[0])
                continue
            (_, _, _), slots, members = entry
            if p.used + slots > p.slots:
                continue
            chosen = dict(sig)
            opened = [(q, v) for q, v in chosen.items() if shares(q) and (q, v) not in p.groups]
            for deployment_id in members:
                if self._fits(deployment_id, chosen, sig):
                    p.add(deployment_id, chosen)
            again = self._entry(sig)              # deployments still left for this set
            if again:
                heapq.heappush(heap, again[0])
            for group in opened:                 # sets sharing a new group now cost less
                for other in self.by_group.get(group, ()):
                    if other != sig:
                        again = self._entry(other)
                        if again:
                            heapq.heappush(heap, again[0])
        p.fill()
